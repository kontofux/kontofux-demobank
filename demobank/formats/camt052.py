"""camt.052.001.08 account report as FinTS delivers it in HICAZ.

Sources:

* [Messages] C.2.3.1.1.1 (HKCAZ/HICAZ): booked entries as camt.052/053
  documents in the versions the BPD list.
* DFÜ-Abkommen Anlage 3 V26.11, chapter 7: camt.052.001.08 is the 2019
  version the DK offers (introduction of chapter 7); UTF-8 (7, "Character
  Set"); one account per message (7, "General Stipulations"). Element rules
  are those of camt.053 (7.1) with the camt.052 deviations of 7.2:

  - 7.1.4/7.1.5: creation times carry the local UTC offset (Germany +01:00
    or +02:00); ``FrToDt`` runs from 00:00:00 to 23:59:59 local time;
    pagination is always present (page 1, last page when not split);
    ``ElctrncSeqNb`` is the statement number.
  - 7.1.5.1/7.1.5.2: account by IBAN, servicer with its BIC (mandatory).
  - 7.1.5 balances: OPBD (opening booked) and CLBD (closing booked);
    7.2.5 allows both in camt.052.
  - 7.1.6/7.2.6: ``Sts`` is BOOK, or PDNG for entries not yet final (7.2.6
    allows PDNG in camt.052, with expected booking and value dates);
    ``AcctSvcrRef`` is mandatory; ``NtryDtls`` occurs once with one
    ``TxDtls`` per single entry, whose ``Amt`` equals the entry amount.
  - 7.1.8.5: ``BkTxCd`` with ``Domn`` (ISO BTC, mapped from the GVC by
    Anlage 3 Annex 1 "GVC ► ISO BTC") and ``Prtry`` with the DK composite
    code ``<SWIFT code>+<GVC>`` (7.1.8.5.2, prima nota and text key omitted)
    and issuer ``DK``.
  - 7.1.7.1/7.1.7.4/7.1.7.5/7.1.7.6: ``Refs/EndToEndId``, debtor and creditor
    with their accounts and agents, ``RmtInf/Ustrd`` (Max140Text each).
  - 7.1.6 ``AddtlNtryInf`` and 7.1.7 ``AddtlTxInf``: the GVC posting text.

Gaps in the model: 7.1.5.2 also makes ``Svcr/FinInstnId/Othr`` with the
bank's VAT id (issuer "UmsStId") mandatory and 7.1.5.1 recommends the
account type (``Tp/Cd`` CACC); the model carries neither, so both are
omitted (both are optional in the ISO schema).
"""

from __future__ import annotations

import datetime as dt
import xml.etree.ElementTree as ET
from decimal import Decimal
from zoneinfo import ZoneInfo

from demobank.formats.model import AccountRef, Booking, Party, Statement
from demobank.formats.mt940 import posting_key, posting_text

NAMESPACE = "urn:iso:std:iso:20022:tech:xsd:camt.052.001.08"
BANK_TIME_ZONE = ZoneInfo("Europe/Berlin")

_MAX35 = 35
_MAX140 = 140

# Anlage 3 Annex 1, sheet "GVC ► ISO BTC": (GVC, D/C) → (domain, family,
# sub-family), the first listed alternative where the table has several.
_ISO_BTC: dict[tuple[str, str], tuple[str, str, str]] = {
    ("082", "C"): ("PMNT", "CNTR", "CDPT"),
    ("083", "D"): ("PMNT", "CNTR", "CWDL"),
    ("104", "D"): ("PMNT", "RDDT", "BBDD"),
    ("105", "D"): ("PMNT", "RDDT", "ESDD"),
    ("106", "D"): ("PMNT", "CCRD", "CWDL"),
    ("116", "D"): ("PMNT", "ICDT", "ESCT"),
    ("117", "D"): ("PMNT", "ICDT", "STDO"),
    ("118", "D"): ("PMNT", "IRCT", "ESCT"),
    ("119", "D"): ("PMNT", "ICDT", "ESCT"),
    ("152", "C"): ("PMNT", "RCDT", "STDO"),
    ("153", "C"): ("PMNT", "RCDT", "SALA"),
    ("157", "C"): ("PMNT", "RRCT", "SALA"),
    ("159", "C"): ("PMNT", "ICDT", "RRTN"),
    ("159", "D"): ("PMNT", "RCDT", "RRTN"),
    ("160", "C"): ("PMNT", "IRCT", "RRTN"),
    ("160", "D"): ("PMNT", "RRCT", "RRTN"),
    ("166", "C"): ("PMNT", "RCDT", "ESCT"),
    ("167", "C"): ("PMNT", "RCDT", "ESCT"),
    ("168", "C"): ("PMNT", "RRCT", "ESCT"),
    ("169", "C"): ("PMNT", "RCDT", "ESCT"),
    ("171", "C"): ("PMNT", "IDDT", "ESDD"),
    ("177", "D"): ("PMNT", "ICDT", "ESCT"),
    ("805", "C"): ("ACMT", "OPCL", "ACCC"),
    ("805", "D"): ("ACMT", "OPCL", "ACCC"),
    ("807", "C"): ("ACMT", "MCOP", "CHRG"),
    ("807", "D"): ("ACMT", "MDOP", "CHRG"),
    ("808", "C"): ("ACMT", "MCOP", "CHRG"),
    ("808", "D"): ("ACMT", "MDOP", "CHRG"),
    ("814", "C"): ("ACMT", "MCOP", "INTR"),
    ("814", "D"): ("ACMT", "MDOP", "INTR"),
    ("820", "C"): ("PMNT", "RCDT", "BOOK"),
    ("820", "D"): ("PMNT", "ICDT", "BOOK"),
}
# Annex 1 maps GVC 835 "other non-defined transaction types" to this triple;
# it is used for every GVC the table above doesn't know.
_UNDEFINED_BTC = ("XTND", "NTAV", "NTAV")


def render(statement: Statement) -> bytes:
    """The camt.052.001.08 document (UTF-8) for ``statement``."""
    document = ET.Element("Document", xmlns=NAMESPACE)
    report_message = _sub(document, "BkToCstmrAcctRpt")
    header = _sub(report_message, "GrpHdr")
    _sub(header, "MsgId", _text(statement.message_id, _MAX35, "message id"))
    _sub(header, "CreDtTm", iso_date_time(statement.created))
    _append_report(_sub(report_message, "Rpt"), statement)
    data: bytes = ET.tostring(document, encoding="UTF-8", xml_declaration=True)
    return data


def _append_report(report: ET.Element, statement: Statement) -> None:
    _sub(report, "Id", _text(statement.message_id, _MAX35, "report id"))
    pagination = _sub(report, "RptPgntn")
    _sub(pagination, "PgNb", "1")
    _sub(pagination, "LastPgInd", "true")
    _sub(report, "ElctrncSeqNb", str(statement.sequence))
    _sub(report, "CreDtTm", iso_date_time(statement.created))
    period = _sub(report, "FrToDt")
    _sub(period, "FrDtTm", iso_date_time(dt.datetime.combine(statement.from_date, dt.time(0, 0, 0))))
    _sub(period, "ToDtTm", iso_date_time(dt.datetime.combine(statement.to_date, dt.time(23, 59, 59))))
    _append_account(_sub(report, "Acct"), statement.account)
    currency = statement.account.currency
    _append_balance(report, "OPBD", statement.opening_balance, currency, statement.opening_date)
    _append_balance(report, "CLBD", statement.closing_balance, currency, statement.closing_date)
    for booking in statement.bookings:
        _append_entry(_sub(report, "Ntry"), booking, statement.account)


def _append_account(account_element: ET.Element, account: AccountRef) -> None:
    _sub(_sub(account_element, "Id"), "IBAN", account.iban)
    _sub(account_element, "Ccy", account.currency)
    _sub(_sub(account_element, "Ownr"), "Nm", _text(account.owner_name, _MAX140, "owner name"))
    _append_agent(account_element, "Svcr", account.bic)


def _append_balance(report: ET.Element, code: str, amount: Decimal, currency: str, date: dt.date) -> None:
    balance = _sub(report, "Bal")
    _sub(_sub(_sub(balance, "Tp"), "CdOrPrtry"), "Cd", code)
    _sub(balance, "Amt", _amount(amount), Ccy=currency)
    _sub(balance, "CdtDbtInd", _credit_debit(amount))
    _sub(_sub(balance, "Dt"), "Dt", date.isoformat())


def _append_entry(entry: ET.Element, booking: Booking, account: AccountRef) -> None:
    _sub(entry, "Amt", _amount(booking.amount), Ccy=booking.currency)
    _sub(entry, "CdtDbtInd", _credit_debit(booking.amount))
    _sub(_sub(entry, "Sts"), "Cd", "BOOK" if booking.booked else "PDNG")
    _sub(_sub(entry, "BookgDt"), "Dt", booking.booking_date.isoformat())
    _sub(_sub(entry, "ValDt"), "Dt", booking.value_date.isoformat())
    _sub(entry, "AcctSvcrRef", _text(booking.entry_ref, _MAX35, "entry reference"))
    _append_bank_transaction_code(entry, booking)
    _append_transaction_details(_sub(_sub(entry, "NtryDtls"), "TxDtls"), booking, account)
    text = posting_text(booking.transaction_code)
    if text:
        _sub(entry, "AddtlNtryInf", text)


def _append_transaction_details(details: ET.Element, booking: Booking, account: AccountRef) -> None:
    if booking.end_to_end_id:
        _sub(_sub(details, "Refs"), "EndToEndId", _text(booking.end_to_end_id, _MAX35, "end-to-end id"))
    _sub(details, "Amt", _amount(booking.amount), Ccy=booking.currency)
    _sub(details, "CdtDbtInd", _credit_debit(booking.amount))
    _append_bank_transaction_code(details, booking)
    if booking.counterparty is not None:
        _append_parties(details, booking, account, booking.counterparty)
    if booking.purpose:
        remittance = _sub(details, "RmtInf")
        for start in range(0, len(booking.purpose), _MAX140):
            _sub(remittance, "Ustrd", booking.purpose[start : start + _MAX140])
    text = posting_text(booking.transaction_code)
    if text:
        _sub(details, "AddtlTxInf", text)


def _append_parties(details: ET.Element, booking: Booking, account: AccountRef, counterparty: Party) -> None:
    """Debtor and creditor side (7.1.7.4) and their agents (7.1.7.5): for a
    debit the account owner pays the counterparty, for a credit vice versa."""
    own = Party(name=account.owner_name, iban=account.iban, bic=account.bic)
    debtor, creditor = (own, counterparty) if booking.amount < 0 else (counterparty, own)
    parties = _sub(details, "RltdPties")
    _append_party(parties, "Dbtr", "DbtrAcct", debtor)
    _append_party(parties, "Cdtr", "CdtrAcct", creditor)
    if debtor.bic or creditor.bic:
        agents = _sub(details, "RltdAgts")
        if debtor.bic:
            _append_agent(agents, "DbtrAgt", debtor.bic)
        if creditor.bic:
            _append_agent(agents, "CdtrAgt", creditor.bic)


def _append_party(parent: ET.Element, party_tag: str, account_tag: str, party: Party) -> None:
    _sub(_sub(_sub(parent, party_tag), "Pty"), "Nm", _text(party.name, _MAX140, "party name"))
    _sub(_sub(_sub(parent, account_tag), "Id"), "IBAN", party.iban)


def _append_agent(parent: ET.Element, tag: str, bic: str) -> None:
    _sub(_sub(_sub(parent, tag), "FinInstnId"), "BICFI", bic)


def _append_bank_transaction_code(parent: ET.Element, booking: Booking) -> None:
    """7.1.8.5: ISO BTC in ``Domn`` and the DK composite code in ``Prtry``."""
    gvc = booking.transaction_code
    domain, family, sub_family = _ISO_BTC.get((gvc, _mt_mark(booking.amount)), _UNDEFINED_BTC)
    code = _sub(parent, "BkTxCd")
    domain_element = _sub(code, "Domn")
    _sub(domain_element, "Cd", domain)
    family_element = _sub(domain_element, "Fmly")
    _sub(family_element, "Cd", family)
    _sub(family_element, "SubFmlyCd", sub_family)
    proprietary = _sub(code, "Prtry")
    _sub(proprietary, "Cd", f"N{posting_key(gvc)}+{gvc}")
    _sub(proprietary, "Issr", "DK")


def _sub(parent: ET.Element, tag: str, text: str | None = None, **attributes: str) -> ET.Element:
    element = ET.SubElement(parent, tag, attributes)
    element.text = text
    return element


def _text(value: str, max_length: int, what: str) -> str:
    """``value`` checked against an ISO MaxNText type (1..N characters)."""
    if not 1 <= len(value) <= max_length:
        raise ValueError(f"{what} must have 1 to {max_length} characters, got {value!r}")
    return value


def iso_date_time(moment: dt.datetime) -> str:
    """ISO date-time in the bank's local time with its UTC offset (7.1.4);
    naive values are taken as the bank's local time."""
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=BANK_TIME_ZONE)
    return moment.astimezone(BANK_TIME_ZONE).isoformat(timespec="seconds")


def _amount(amount: Decimal) -> str:
    if amount != amount.quantize(Decimal("0.01")):
        raise ValueError(f"amount {amount} has more than 2 decimal places")
    return f"{abs(amount):.2f}"


def _credit_debit(amount: Decimal) -> str:
    return "DBIT" if amount < 0 else "CRDT"


def _mt_mark(amount: Decimal) -> str:
    return "D" if amount < 0 else "C"
