"""MT940 customer statement as FinTS delivers it in HIKAZ "Gebuchte Umsätze".

Sources:

* [Messages] C.2.1.1.1 (HIKAZ 6/7): S.W.I.F.T. MT940 "SRG 2001" with the
  SEPA assignments of [Datenformate]; fields :20: to :60: and :62: are
  mandatory even without bookings. C.2.1.1: the S.W.I.F.T. character set
  (not the HBCI one) applies.
* DFÜ-Abkommen Anlage 3: the MT940 chapter was removed in V26.11 (chapter 8
  only points to the archive), so the rules come from V3.8, chapter 8:
  8.1 general syntax (record starts with CR LF, ends with CR LF ``-``;
  lines separated by CR LF; no line may start with ``:`` or ``-``;
  S.W.I.F.T. character set), 8.2.2 field guidelines, 8.2.3 posting keys,
  8.2.4 structured field :86:, 8.2.5 example, 8.2.6 GVC list.

Choices where the annex leaves room:

* Encoding: ISO 8859-1. The S.W.I.F.T. character set of 8.1 is a subset of
  ISO 8859 (ASCII plus the upper half of Latin-1, e.g. umlauts), and FinTS
  carries the statement as binary data without a charset of its own.
  Characters outside the set are transliterated or replaced by ``.``;
  ``{``/``}`` are not allowed in message text and ``?`` is the :86:
  subfield separator, so both are replaced too.
* Every physical line, tag included, is at most 65 characters (SWIFT line
  length). Field :86: is not cut to 6 lines: 8.2.4 footnote 50 notes that a
  fully used structured :86: needs up to 568 characters.
* :20: is derived from the statement's message id, :21:, :64:, :65: and the
  closing :86: are optional and omitted. One ``Statement`` is one complete
  message, so the balances are always :60F:/:62F: (:60M:/:62M: are for a
  statement split over several messages, which the model doesn't express).
* :61: customer reference is ``NONREF`` (8.2.2: there is no customer
  reference; the end-to-end reference goes to :86: ``EREF+``), the bank
  reference is the entry reference. Reversal marks RC/RD are not used.
* :86: subfields ?10 (prima nota) and ?34 (text key addition, only for
  R-transactions and direct debits 104/105) are optional and have no source
  in the model, so they are omitted. ?00 carries a short posting text for
  the GVCs the demo bank books, see :func:`posting_text`.
"""

from __future__ import annotations

import datetime as dt
import re
import unicodedata
from decimal import Decimal

from demobank.formats.model import Booking, Party, Statement

ENCODING = "iso-8859-1"
LINE_LENGTH = 65
_CRLF = "\r\n"

# 8.2.4: ?20-?29 and their continuation ?60-?63, 27 characters each.
_REMITTANCE_SUBFIELDS = (*range(20, 30), *range(60, 64))
_SUBFIELD_LENGTH = 27
_NAME_SUBFIELDS = (32, 33)
_GVC = re.compile(r"[0-9]{3}")
_MAX_AMOUNT_LENGTH = 15  # 8.2.2: amount format d ..15, comma included
_MAX_REFERENCE_LENGTH = 16  # 8.2.2: :20: and :61: references are x ..16

# 8.2.3 posting keys (field 61), chosen per GVC from 8.2.6; the annex's own
# composite-code examples (camt 7.1.8.5.2) use NTRF+116, NDDT+106, NRTI+109.
_POSTING_KEYS: dict[str, str] = {
    **dict.fromkeys(("101", "102", "103", "170", "185"), "CHK"),
    **dict.fromkeys(("104", "105", "106", "107", "171", "174"), "DDT"),
    **dict.fromkeys(("192", "195", "196", "197"), "DDT"),
    **dict.fromkeys(("108", "109", "110", "111", "159", "160"), "RTI"),
    **dict.fromkeys(("181", "183", "184"), "RTI"),
    **dict.fromkeys(("117", "152"), "STO"),
    **dict.fromkeys(("805", "806", "807", "808", "810", "811"), "CHG"),
    "809": "COM",
    **dict.fromkeys(("812", "813", "814"), "INT"),
}
_TRANSFER_GVCS = frozenset(
    ("116", "118", "119", "153", "154", "155", "156", "157", "161", "162", "163")
    + ("164", "165", "166", "167", "168", "169", "177", "188", "189", "191", "194")
)

# Posting texts (:86: ?00, ..27) for the GVCs of the demo ledger; 8.2.4
# leaves the wording to the bank. Unknown GVCs get no ?00.
_POSTING_TEXTS: dict[str, str] = {
    "082": "EINZAHLUNG",
    "083": "AUSZAHLUNG",
    "104": "SEPA-FIRMEN-LASTSCHRIFT",
    "105": "SEPA-BASIS-LASTSCHRIFT",
    "106": "KARTENZAHLUNG",
    **dict.fromkeys(("116", "119", "166", "167", "169", "177"), "SEPA-UEBERWEISUNG"),
    **dict.fromkeys(("118", "161", "162", "163", "164", "165", "168"), "SEPA-ECHTZEIT-UEBERWEISUNG"),
    **dict.fromkeys(("117", "152"), "SEPA-DAUERAUFTRAG"),
    **dict.fromkeys(("153", "157"), "LOHN, GEHALT, RENTE"),
    "171": "SEPA-LASTSCHRIFTEINZUG",
    "805": "ABSCHLUSS",
    **dict.fromkeys(("807", "808"), "ENTGELT"),
    "814": "ZINSEN",
}  # fmt: skip


def posting_key(gvc: str) -> str:
    """S.W.I.F.T. posting key (8.2.3) for a GVC: ``TRF``, ``DDT``, … ``MSC``."""
    _check_gvc(gvc)
    if gvc in _TRANSFER_GVCS:
        return "TRF"
    return _POSTING_KEYS.get(gvc, "MSC")


def posting_text(gvc: str) -> str | None:
    """Short posting text the demo bank shows for a GVC, if it has one."""
    _check_gvc(gvc)
    return _POSTING_TEXTS.get(gvc)


def render(statement: Statement) -> bytes:
    """One complete MT940 message for ``statement``; pending bookings are left
    out (MT940 holds booked entries only, [Messages] C.2.1.1.1)."""
    currency = statement.account.currency
    fields = [
        _field("20", _reference(statement.message_id) or "NONREF"),
        _field("25", f"{statement.account.bank_code}/{statement.account.account_number}"),
        _field("28C", _statement_number(statement.sequence)),
        _field("60F", _balance(statement.opening_balance, statement.opening_date, currency)),
    ]
    for booking in statement.bookings:
        if booking.booked:
            fields.append(_field("61", _transaction(booking)))
            fields.append(_field("86", _remittance_field(booking)))
    fields.append(_field("62F", _balance(statement.closing_balance, statement.closing_date, currency)))
    return ("".join(_CRLF + field for field in fields) + _CRLF + "-").encode(ENCODING)


def _field(tag: str, content: str) -> str:
    """``:tag:content`` broken into CR LF separated lines of LINE_LENGTH."""
    return _CRLF.join(_wrap(f":{tag}:{content}"))


def _wrap(text: str) -> list[str]:
    """Split ``text`` into lines of at most LINE_LENGTH characters, none of
    which (after the first) starts with ``:`` or ``-`` (8.1 rule 7)."""
    lines: list[str] = []
    while len(text) > LINE_LENGTH:
        cut = LINE_LENGTH
        while text[cut] in ":-" and cut > 1:
            cut -= 1
        lines.append(text[:cut])
        text = text[cut:]
    lines.append(text)
    return lines


def _statement_number(sequence: int) -> str:
    if not 0 <= sequence <= 99999:
        raise ValueError(f"statement number {sequence} does not fit :28C: n..5")
    return str(sequence)


def _balance(amount: Decimal, date: dt.date, currency: str) -> str:
    return f"{_mark(amount)}{_yymmdd(date)}{currency}{_amount(amount)}"


def _transaction(booking: Booking) -> str:
    """:61: value date, posting date, D/C mark, amount, ``N`` + posting key,
    customer reference and ``//`` bank reference (8.2.2)."""
    head = (
        f"{_yymmdd(booking.value_date)}{booking.booking_date:%m%d}"
        f"{_mark(booking.amount)}{_amount(booking.amount)}N{posting_key(booking.transaction_code)}NONREF"
    )
    room = LINE_LENGTH - len(":61:") - len(head) - len("//")
    bank_reference = _reference(booking.entry_ref)[: max(room, 0)]
    return f"{head}//{bank_reference}" if bank_reference else head


def _remittance_field(booking: Booking) -> str:
    """Structured :86: (8.2.4): GVC, then ``?nn`` subfields in ascending order."""
    subfields: list[tuple[int, str]] = []
    text = posting_text(booking.transaction_code)
    if text:
        subfields.append((0, text))
    remittance = _remittance_chunks(booking)
    subfields += zip(_REMITTANCE_SUBFIELDS[:10], remittance[:10], strict=False)
    if booking.counterparty is not None:
        subfields += _counterparty_subfields(booking.counterparty)
    subfields += zip(_REMITTANCE_SUBFIELDS[10:], remittance[10:], strict=False)
    return booking.transaction_code + "".join(f"?{code:02d}{value}" for code, value in subfields)


def _remittance_chunks(booking: Booking) -> list[str]:
    """``EREF+`` and ``SVWZ+`` texts cut into 27-character subfields; each
    keyword starts a new subfield and continuations don't repeat it."""
    parts: list[str] = []
    if booking.end_to_end_id and booking.end_to_end_id != "NOTPROVIDED":
        parts.append("EREF+" + _subfield_text(booking.end_to_end_id))
    if booking.purpose:
        parts.append("SVWZ+" + _subfield_text(booking.purpose))
    return [part[i : i + _SUBFIELD_LENGTH] for part in parts for i in range(0, len(part), _SUBFIELD_LENGTH)]


def _counterparty_subfields(party: Party) -> list[tuple[int, str]]:
    """?30 BIC, ?31 IBAN, ?32/?33 name (cut after 54 characters, 8.2.4)."""
    subfields: list[tuple[int, str]] = []
    if party.bic:
        subfields.append((30, _subfield_text(party.bic)[:12]))
    subfields.append((31, _subfield_text(party.iban)[:34]))
    name = _subfield_text(party.name)
    for index, code in enumerate(_NAME_SUBFIELDS):
        chunk = name[index * _SUBFIELD_LENGTH : (index + 1) * _SUBFIELD_LENGTH]
        if chunk:
            subfields.append((code, chunk))
    return subfields


def _subfield_text(value: str) -> str:
    """Free text for :86: in the S.W.I.F.T. character set, without ``?``."""
    return _swift_text(value).replace("?", ".")


def _swift_text(value: str) -> str:
    return "".join(_swift_char(char) for char in value)


def _swift_char(char: str) -> str:
    if _is_swift_char(char):
        return char
    if char in "\r\n\t":
        return " "
    base = unicodedata.normalize("NFKD", char).encode("ascii", "ignore").decode("ascii")
    return base if base and all(_is_swift_char(c) for c in base) else "."


def _is_swift_char(char: str) -> bool:
    """8.1 character set: printable ASCII and the printable upper half of
    ISO 8859-1, without the braces (not allowed in message text)."""
    code = ord(char)
    return (0x20 <= code <= 0x7E and char not in "{}") or (0xA1 <= code <= 0xFF and code != 0xAD)


def _reference(value: str) -> str:
    """A reference of at most 16 characters (8.2.2 format x) that doesn't
    begin or end with ``/`` and contains no ``//``."""
    kept = "".join(char for char in value if char.isascii() and (char.isalnum() or char in "-.+"))
    return kept[:_MAX_REFERENCE_LENGTH]


def _mark(amount: Decimal) -> str:
    return "D" if amount < 0 else "C"


def _amount(amount: Decimal) -> str:
    """S.W.I.F.T. decimal: no sign, comma as decimal separator (8.2.2)."""
    if amount != amount.quantize(Decimal("0.01")):
        raise ValueError(f"amount {amount} has more than 2 decimal places")
    text = f"{abs(amount):.2f}".replace(".", ",")
    if len(text) > _MAX_AMOUNT_LENGTH:
        raise ValueError(f"amount {amount} exceeds the MT940 amount length of 15")
    return text


def _yymmdd(date: dt.date) -> str:
    """6-digit date; 8.1 rule 10 maps YY to the years 1980-2079 only."""
    if not 1980 <= date.year <= 2079:
        raise ValueError(f"date {date} is outside the MT940 range 1980-2079")
    return f"{date:%y%m%d}"


def _check_gvc(gvc: str) -> None:
    if not _GVC.fullmatch(gvc):
        raise ValueError(f"GVC must be 3 digits, got {gvc!r}")
