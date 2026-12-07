"""Reader for SEPA credit transfer orders in pain.001.001.09 (FinTS HKCCS etc.).

The document is untrusted customer input. Before parsing it is bounded in
size and refused if it declares a DTD or entities, so the XML parser never
expands entities or loads anything. The structure is then checked in code
against the DK Technical Validation Subset ``pain.001.001.09_GBIC_5`` (TVS:
element order, cardinality, code lists, patterns) and the rules of
DFÜ-Abkommen Anlage 3 V26.11 (A3) chapter 2.1 and 2.2.1 (SCT) / 2.2.4
(SCT Inst). Elements the bank does not use (addresses, identifications,
ultimate parties, purpose and category purpose codes) are only checked for
their position and namespace.

FinTS-specific rules ([Messages] C.10.2, C.10.2.1, C.10.2.9):

* "Nichts desto trotz darf in FinTS der Payment-Information-Block nur einmal
  vorkommen": exactly one ``PmtInf``; HKCCS additionally allows one
  transaction only, which the handler checks (the reader also serves batch
  orders).
* ``ReqdExctnDt`` 1999-01-01 marks an order that is not scheduled; it is
  returned as ``requested_execution_date=None``.

SCT Inst is marked by ``PmtTpInf/LclInstrm/Cd`` = ``INST`` (A3 2.2.4.1,
difference 1), recommended on payment information level, otherwise on every
transaction; for SCT the element must not be used (A3 2.2.1.5).

Every violation raises :class:`DocumentError` naming the XML path, the rule
and its source.
"""

from __future__ import annotations

import datetime as dt
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from decimal import Decimal

from demobank.formats import iban
from demobank.formats.model import CreditTransfer, CreditTransferOrder, DocumentError, Party

NAMESPACE = "urn:iso:std:iso:20022:tech:xsd:pain.001.001.09"
MAX_DOCUMENT_SIZE = 1024 * 1024
NOT_SCHEDULED = dt.date(1999, 1, 1)
INSTANT = "INST"

_NS = "{" + NAMESPACE + "}"
_TVS = "TVS pain.001.001.09_GBIC_5"
_A3_GENERAL = "A3 2.1"
_A3_HEADER = "A3 2.2.1.3"
_A3_PAYMENT = "A3 2.2.1.5"
_A3_TRANSACTION = "A3 2.2.1.6"
_A3_REMITTANCE = "A3 2.2.1.7"
_A3_INSTANT = "A3 2.2.4.1"
_FINTS_SEPA = "[Messages] C.10.2"

# A3 2.1 character set for identifiers (the TVS pattern without its "|").
_IDENTIFIER = re.compile(r"[A-Za-z0-9+?/\-:().,' ]{1,35}")
_BIC = re.compile(r"[A-Z0-9]{4}[A-Z]{2}[A-Z0-9]{2}([A-Z0-9]{3})?")
_NUMERIC_TEXT = re.compile(r"[0-9]{1,15}")
_DECIMAL = re.compile(r"[0-9]+(\.[0-9]+)?")
_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_DATE_TIME = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(\.[0-9]+)?(Z|[+-][0-9]{2}:[0-9]{2})?"
)
_XML_DECLARED_ENCODING = re.compile(rb"""\A<\?xml[^>]*?encoding\s*=\s*["']([^"']+)["']""")
_BOOLEANS = {"true": True, "1": True, "false": False, "0": False}
_MIN_AMOUNT = Decimal("0.01")
_MAX_AMOUNT = Decimal("999999999.99")
_MAX_TOTAL_DIGITS = 18
_MAX_NAME_LENGTH = 70  # A3 2.1 "Names for involved parties"
_MAX_REMITTANCE_LENGTH = 140

# Child sequences of the TVS types: (local name, min occurs, max occurs or None).
_Sequence = tuple[tuple[str, int, int | None], ...]
_DOCUMENT: _Sequence = (("CstmrCdtTrfInitn", 1, 1),)
_INITIATION: _Sequence = (("GrpHdr", 1, 1), ("PmtInf", 1, None))
_GROUP_HEADER: _Sequence = (
    ("MsgId", 1, 1), ("CreDtTm", 1, 1), ("NbOfTxs", 1, 1), ("CtrlSum", 1, 1), ("InitgPty", 1, 1),
)  # fmt: skip
_INITIATING_PARTY: _Sequence = (("Nm", 0, 1), ("Id", 0, 1))
_PAYMENT_INFORMATION: _Sequence = (
    ("PmtInfId", 1, 1), ("PmtMtd", 1, 1), ("BtchBookg", 0, 1), ("NbOfTxs", 1, 1), ("CtrlSum", 1, 1),
    ("PmtTpInf", 0, 1), ("ReqdExctnDt", 1, 1), ("Dbtr", 1, 1), ("DbtrAcct", 1, 1), ("DbtrAgt", 1, 1),
    ("UltmtDbtr", 0, 1), ("ChrgBr", 0, 1), ("CdtTrfTxInf", 1, None),
)  # fmt: skip
_PAYMENT_TYPE: _Sequence = (("InstrPrty", 0, 1), ("SvcLvl", 1, 1), ("LclInstrm", 0, 1), ("CtgyPurp", 0, 1))
_TRANSACTION_PAYMENT_TYPE: _Sequence = (("SvcLvl", 1, 1), ("LclInstrm", 0, 1), ("CtgyPurp", 0, 1))
_CODE: _Sequence = (("Cd", 1, 1),)
_DATE_CHOICE: _Sequence = (("Dt", 0, 1), ("DtTm", 0, 1))
_PARTY: _Sequence = (("Nm", 1, 1), ("PstlAdr", 0, 1), ("Id", 0, 1))
_DEBTOR_ACCOUNT: _Sequence = (("Id", 1, 1), ("Ccy", 0, 1), ("Prxy", 0, 1))
_CREDITOR_ACCOUNT: _Sequence = (("Id", 1, 1), ("Prxy", 0, 1))
_ACCOUNT_ID: _Sequence = (("IBAN", 1, 1),)
_AGENT: _Sequence = (("FinInstnId", 1, 1),)
_DEBTOR_INSTITUTION: _Sequence = (("BICFI", 0, 1), ("Othr", 0, 1))
_CREDITOR_INSTITUTION: _Sequence = (("BICFI", 1, 1),)
_OTHER_ID: _Sequence = (("Id", 1, 1),)
_TRANSACTION: _Sequence = (
    ("PmtId", 1, 1), ("PmtTpInf", 0, 1), ("Amt", 1, 1), ("ChrgBr", 0, 1), ("UltmtDbtr", 0, 1),
    ("CdtrAgt", 0, 1), ("Cdtr", 1, 1), ("CdtrAcct", 1, 1), ("UltmtCdtr", 0, 1), ("Purp", 0, 1), ("RmtInf", 0, 1),
)  # fmt: skip
_PAYMENT_ID: _Sequence = (("InstrId", 0, 1), ("EndToEndId", 1, 1))
_AMOUNT: _Sequence = (("InstdAmt", 1, 1),)
_REMITTANCE: _Sequence = (("Ustrd", 0, 1), ("Strd", 0, 1))
_STRUCTURED: _Sequence = (("CdtrRefInf", 0, 1),)
_CREDITOR_REFERENCE: _Sequence = (("Tp", 1, 1), ("Ref", 1, 1))

_Children = dict[str, list[ET.Element]]


@dataclass(frozen=True)
class _Totals:
    """NbOfTxs and CtrlSum as declared in a header block."""

    path: str
    count: int
    control_sum: Decimal


def read(data: bytes) -> CreditTransferOrder:
    """Parse and check a pain.001.001.09 document; see the module docstring."""
    root = _parse(data)
    path = "/Document/CstmrCdtTrfInitn"
    initiation = _children(_one(_children(root, "/Document", _DOCUMENT), "CstmrCdtTrfInitn"), path, _INITIATION)
    message_id, group_totals = _read_group_header(_one(initiation, "GrpHdr"), path + "/GrpHdr")
    payment_blocks = initiation["PmtInf"]
    if len(payment_blocks) != 1:
        count = len(payment_blocks)
        raise _error(f"{path}/PmtInf", f"{count} payment information blocks, FinTS allows one", _FINTS_SEPA)
    order = _read_payment_information(payment_blocks[0], path + "/PmtInf", message_id)
    _check_totals(group_totals, order.transfers, _A3_HEADER)
    return order


def _parse(data: bytes) -> ET.Element:
    """Size, encoding and DTD checks, then parsing and the namespace check."""
    if len(data) > MAX_DOCUMENT_SIZE:
        raise _error("/", f"{len(data)} bytes exceed the limit of {MAX_DOCUMENT_SIZE} bytes", _A3_GENERAL)
    if data.startswith(b"\xef\xbb\xbf"):
        raise _error("/", "byte order mark not permitted", _A3_GENERAL)
    if b"\x00" in data:
        raise _error("/", "NUL bytes are not permitted (UTF-8 only)", _A3_GENERAL)
    if b"<!DOCTYPE" in data or b"<!ENTITY" in data:
        raise _error("/", "document type declarations and entities are not permitted", _TVS)
    declared = _XML_DECLARED_ENCODING.match(data)
    if declared and declared.group(1).decode("ascii", "replace").upper() != "UTF-8":
        raise _error("/", "encoding must be UTF-8", _A3_GENERAL)
    try:
        data.decode("utf-8")
        root = ET.fromstring(data)
    except UnicodeDecodeError as error:
        raise _error("/", f"not valid UTF-8 at byte {error.start}", _A3_GENERAL) from None
    except ET.ParseError as error:
        line, column = error.position
        raise _error("/", f"not well-formed XML (line {line}, column {column})", "XML 1.0") from None
    if root.tag != _NS + "Document":
        raise _error("/", f"root element must be Document in namespace {NAMESPACE}, got {root.tag}", _TVS)
    for element in root.iter():
        if not str(element.tag).startswith(_NS):
            raise _error(f"//{element.tag}", f"element outside the namespace {NAMESPACE}", _TVS)
    return root


def _read_group_header(header: ET.Element, path: str) -> tuple[str, _Totals]:
    children = _children(header, path, _GROUP_HEADER)
    message_id = _identifier(_one(children, "MsgId"), path + "/MsgId", _A3_HEADER)
    _date_time(_one(children, "CreDtTm"), path + "/CreDtTm")
    _children(_one(children, "InitgPty"), path + "/InitgPty", _INITIATING_PARTY)
    return message_id, _totals(children, path)


def _read_payment_information(block: ET.Element, path: str, message_id: str) -> CreditTransferOrder:
    children = _children(block, path, _PAYMENT_INFORMATION)
    payment_info_id = _identifier(_one(children, "PmtInfId"), path + "/PmtInfId", _A3_PAYMENT)
    if _leaf(_one(children, "PmtMtd"), path + "/PmtMtd") != "TRF":
        raise _error(path + "/PmtMtd", "must be TRF", _A3_PAYMENT)
    batch_booking = _optional_boolean(_opt(children, "BtchBookg"), path + "/BtchBookg")
    payment_type = _opt(children, "PmtTpInf")
    block_instant = None
    if payment_type is not None:
        block_instant = _payment_type(payment_type, path + "/PmtTpInf", _PAYMENT_TYPE)
    debtor = Party(
        name=_name(_one(_children(_one(children, "Dbtr"), path + "/Dbtr", _PARTY), "Nm"), path + "/Dbtr/Nm"),
        iban=_account_iban(_one(children, "DbtrAcct"), path + "/DbtrAcct", _DEBTOR_ACCOUNT),
        bic=_debtor_bic(_one(children, "DbtrAgt"), path + "/DbtrAgt"),
    )
    _charge_bearer(_opt(children, "ChrgBr"), path + "/ChrgBr", _A3_PAYMENT)
    transfers, instant = _read_transfers(children, path, block_instant)
    requested_date = _execution_date(_one(children, "ReqdExctnDt"), path + "/ReqdExctnDt", instant)
    _check_totals(_totals(children, path), transfers, _A3_PAYMENT)
    return CreditTransferOrder(
        message_id=message_id,
        debtor=debtor,
        instant=instant,
        requested_execution_date=requested_date,
        batch_booking=batch_booking,
        transfers=transfers,
        payment_info_id=payment_info_id,
    )


def _read_transfers(
    block: _Children, path: str, block_instant: bool | None
) -> tuple[tuple[CreditTransfer, ...], bool]:
    """All CdtTrfTxInf and whether the order is SCT Inst; payment type,
    charge bearer and ultimate debtor may not be given on both levels."""
    transfers: list[CreditTransfer] = []
    instants: set[bool] = set() if block_instant is None else {block_instant}
    for index, element in enumerate(block["CdtTrfTxInf"], start=1):
        tx_path = f"{path}/CdtTrfTxInf[{index}]"
        children = _children(element, tx_path, _TRANSACTION)
        for name, rule in (("PmtTpInf", _A3_TRANSACTION), ("ChrgBr", _A3_TRANSACTION), ("UltmtDbtr", _A3_PAYMENT)):
            if block[name] and children[name]:
                raise _error(f"{tx_path}/{name}", "not permitted on both payment and transaction level", rule)
        payment_type = _opt(children, "PmtTpInf")
        if payment_type is not None:
            instants.add(_payment_type(payment_type, tx_path + "/PmtTpInf", _TRANSACTION_PAYMENT_TYPE))
        elif block_instant is None:
            instants.add(False)
        _charge_bearer(_opt(children, "ChrgBr"), tx_path + "/ChrgBr", _A3_TRANSACTION)
        transfers.append(_read_transfer(children, tx_path))
    if len(instants) > 1:
        raise _error(path + "/CdtTrfTxInf", "SCT and SCT Inst transactions mixed in one order", _A3_INSTANT)
    return tuple(transfers), instants.pop()


def _read_transfer(children: _Children, path: str) -> CreditTransfer:
    payment_id = _children(_one(children, "PmtId"), path + "/PmtId", _PAYMENT_ID)
    instruction_id = _opt(payment_id, "InstrId")
    if instruction_id is not None:
        _identifier(instruction_id, path + "/PmtId/InstrId", _A3_TRANSACTION)
    end_to_end_id = _identifier(_one(payment_id, "EndToEndId"), path + "/PmtId/EndToEndId", _A3_TRANSACTION)
    amount_path = path + "/Amt/InstdAmt"
    instructed = _one(_children(_one(children, "Amt"), path + "/Amt", _AMOUNT), "InstdAmt")
    currency = instructed.get("Ccy", "")
    if currency != "EUR":
        raise _error(amount_path + "/@Ccy", f"currency must be EUR, got {currency!r}", _TVS)
    amount = _decimal(instructed, amount_path, _A3_TRANSACTION)
    if not _MIN_AMOUNT <= amount <= _MAX_AMOUNT:
        raise _error(amount_path, f"amount {amount} outside {_MIN_AMOUNT} to {_MAX_AMOUNT}", _TVS)
    creditor_agent = _opt(children, "CdtrAgt")
    creditor = Party(
        name=_name(_one(_children(_one(children, "Cdtr"), path + "/Cdtr", _PARTY), "Nm"), path + "/Cdtr/Nm"),
        iban=_account_iban(_one(children, "CdtrAcct"), path + "/CdtrAcct", _CREDITOR_ACCOUNT),
        bic=None if creditor_agent is None else _creditor_bic(creditor_agent, path + "/CdtrAgt"),
    )
    remittance = _opt(children, "RmtInf")
    purpose = "" if remittance is None else _remittance(remittance, path + "/RmtInf")
    return CreditTransfer(end_to_end_id, amount, currency, creditor, purpose)


def _payment_type(element: ET.Element, path: str, sequence: _Sequence) -> bool:
    """Checks PmtTpInf and returns whether it marks SCT Inst."""
    children = _children(element, path, sequence)
    priority = _opt(children, "InstrPrty") if "InstrPrty" in children else None  # payment level only
    if priority is not None and _leaf(priority, path + "/InstrPrty") not in ("HIGH", "NORM"):
        raise _error(path + "/InstrPrty", "must be HIGH or NORM", _A3_PAYMENT)
    if _code(_one(children, "SvcLvl"), path + "/SvcLvl") != "SEPA":
        raise _error(path + "/SvcLvl/Cd", "must be SEPA", _A3_PAYMENT)
    local_instrument = _opt(children, "LclInstrm")
    if local_instrument is None:
        return False
    if _code(local_instrument, path + "/LclInstrm") != INSTANT:
        raise _error(path + "/LclInstrm/Cd", "only INST is permitted (SCT Inst); SCT must not use it", _A3_INSTANT)
    return True


def _execution_date(element: ET.Element, path: str, instant: bool) -> dt.date | None:
    name, choice = _choice(_children(element, path, _DATE_CHOICE), path, _TVS)
    if name == "DtTm":
        if not instant:
            raise _error(path + "/DtTm", "DtTm is not permitted for SCT", _A3_PAYMENT)
        return _date_time(choice, path + "/DtTm").date()
    value = _date(choice, path + "/Dt")
    return None if value == NOT_SCHEDULED else value


def _debtor_bic(agent: ET.Element, path: str) -> str | None:
    """DbtrAgt: a BIC, or Othr/Id NOTPROVIDED (A3 2.2.1.5)."""
    institution_path = path + "/FinInstnId"
    institution = _children(_institution(agent, path), institution_path, _DEBTOR_INSTITUTION)
    name, choice = _choice(institution, institution_path, _A3_PAYMENT)
    if name == "BICFI":
        return _bic(choice, institution_path + "/BICFI")
    other_path = institution_path + "/Othr/Id"
    if _leaf(_one(_children(choice, institution_path + "/Othr", _OTHER_ID), "Id"), other_path) != "NOTPROVIDED":
        raise _error(other_path, "must be NOTPROVIDED", _A3_PAYMENT)
    return None


def _creditor_bic(agent: ET.Element, path: str) -> str:
    institution = _children(_institution(agent, path), path + "/FinInstnId", _CREDITOR_INSTITUTION)
    return _bic(_one(institution, "BICFI"), path + "/FinInstnId/BICFI")


def _institution(agent: ET.Element, path: str) -> ET.Element:
    return _one(_children(agent, path, _AGENT), "FinInstnId")


def _account_iban(account: ET.Element, path: str, sequence: _Sequence) -> str:
    identification = _one(_children(account, path, sequence), "Id")
    element = _one(_children(identification, path + "/Id", _ACCOUNT_ID), "IBAN")
    value = _leaf(element, path + "/Id/IBAN")
    if not iban.is_valid(value):
        raise _error(path + "/Id/IBAN", f"{value!r} is not a valid IBAN (ISO 13616 check digits)", _A3_PAYMENT)
    return value


def _remittance(element: ET.Element, path: str) -> str:
    """RmtInf: either Ustrd or Strd (A3 2.2.1.6); Strd yields its reference."""
    name, choice = _choice(_children(element, path, _REMITTANCE), path, _A3_TRANSACTION)
    if name == "Ustrd":
        return _text(choice, path + "/Ustrd", _MAX_REMITTANCE_LENGTH, _A3_REMITTANCE)
    reference = _opt(_children(choice, path + "/Strd", _STRUCTURED), "CdtrRefInf")
    if reference is None:
        return ""
    reference_children = _children(reference, path + "/Strd/CdtrRefInf", _CREDITOR_REFERENCE)
    return _text(_one(reference_children, "Ref"), path + "/Strd/CdtrRefInf/Ref", 35, _A3_REMITTANCE)


def _charge_bearer(element: ET.Element | None, path: str, rule: str) -> None:
    if element is not None and _leaf(element, path) != "SLEV":
        raise _error(path, "must be SLEV", rule)


def _totals(children: _Children, path: str) -> _Totals:
    count_text = _leaf(_one(children, "NbOfTxs"), path + "/NbOfTxs")
    if not _NUMERIC_TEXT.fullmatch(count_text):
        raise _error(path + "/NbOfTxs", "must be 1 to 15 digits", _TVS)
    return _Totals(path, int(count_text), _decimal(_one(children, "CtrlSum"), path + "/CtrlSum", _A3_HEADER))


def _check_totals(totals: _Totals, transfers: tuple[CreditTransfer, ...], rule: str) -> None:
    if totals.count != len(transfers):
        found = len(transfers)
        raise _error(totals.path + "/NbOfTxs", f"declares {totals.count} transactions, found {found}", rule)
    actual = sum((transfer.amount for transfer in transfers), Decimal(0))
    if totals.control_sum != actual:
        raise _error(totals.path + "/CtrlSum", f"declares {totals.control_sum}, amounts add up to {actual}", rule)


def _children(element: ET.Element, path: str, sequence: _Sequence) -> _Children:
    """Child elements of ``element`` checked against a TVS sequence: only the
    listed names, in that order, each within its occurrence bounds."""
    names = [name for name, _, _ in sequence]
    found: _Children = {name: [] for name in names}
    _check_no_text(element.text, path)
    position = 0
    for child in element:
        name = str(child.tag).removeprefix(_NS)
        if name not in found:
            raise _error(f"{path}/{name}", f"element not permitted here (expected {', '.join(names)})", _TVS)
        if names.index(name) < position:
            raise _error(f"{path}/{name}", f"element out of order (expected {', '.join(names)})", _TVS)
        position = names.index(name)
        found[name].append(child)
        _check_no_text(child.tail, path)
    for name, minimum, maximum in sequence:
        occurrences = len(found[name])
        if occurrences < minimum:
            raise _error(f"{path}/{name}", "mandatory element missing", _TVS)
        if maximum is not None and occurrences > maximum:
            raise _error(f"{path}/{name}", f"occurs {occurrences} times, at most {maximum} permitted", _TVS)
    return found


def _check_no_text(text: str | None, path: str) -> None:
    if text and text.strip():
        raise _error(path, "text content not permitted between elements", _TVS)


def _choice(children: _Children, path: str, rule: str) -> tuple[str, ET.Element]:
    """The one element present of a choice whose alternatives were declared
    optional in the sequence."""
    present = [(name, elements[0]) for name, elements in children.items() if elements]
    if len(present) != 1:
        raise _error(path, f"exactly one of {' and '.join(children)} is required", rule)
    return present[0]


def _one(children: _Children, name: str) -> ET.Element:
    return children[name][0]


def _opt(children: _Children, name: str) -> ET.Element | None:
    return children[name][0] if children[name] else None


def _leaf(element: ET.Element, path: str) -> str:
    if len(element):
        raise _error(path, "element must not have child elements", _TVS)
    return element.text or ""


def _code(element: ET.Element, path: str) -> str:
    return _leaf(_one(_children(element, path, _CODE), "Cd"), path + "/Cd")


def _identifier(element: ET.Element, path: str, rule: str) -> str:
    """Reference/identifier: A3 2.1 character set, 1-35 characters, no
    leading or trailing ``/`` and no ``//``."""
    value = _leaf(element, path)
    if not _IDENTIFIER.fullmatch(value):
        raise _error(path, "must be 1 to 35 characters of the SEPA character set", f"{rule}, {_A3_GENERAL}")
    if value.startswith("/") or value.endswith("/") or "//" in value:
        raise _error(path, "must not start or end with '/' or contain '//'", _A3_GENERAL)
    return value


def _name(element: ET.Element, path: str) -> str:
    return _text(element, path, _MAX_NAME_LENGTH, _A3_GENERAL)


def _text(element: ET.Element, path: str, max_length: int, rule: str) -> str:
    value = _leaf(element, path)
    if not value.strip():
        raise _error(path, "text must not be empty or blanks only", _A3_GENERAL)
    if len(value) > max_length:
        raise _error(path, f"{len(value)} characters, at most {max_length} permitted", rule)
    return value


def _bic(element: ET.Element, path: str) -> str:
    value = _leaf(element, path)
    if not _BIC.fullmatch(value):
        raise _error(path, f"{value!r} is not a valid BIC (8 or 11 characters)", _TVS)
    return value


def _decimal(element: ET.Element, path: str, rule: str) -> Decimal:
    """Amounts and control sums: decimal point, at most 2 decimal places
    (A3 2.2.1.3/2.2.1.6), at most 18 digits (TVS)."""
    value = _leaf(element, path).strip()
    if not _DECIMAL.fullmatch(value):
        raise _error(path, f"{value!r} is not a decimal number (digits, '.' as decimal point)", rule)
    integer, _, fraction = value.partition(".")
    if len(fraction) > 2:
        raise _error(path, f"{value} has more than 2 decimal places", rule)
    if len(integer.lstrip("0")) + len(fraction) > _MAX_TOTAL_DIGITS:
        raise _error(path, f"{value} has more than {_MAX_TOTAL_DIGITS} digits", _TVS)
    return Decimal(value)


def _optional_boolean(element: ET.Element | None, path: str) -> bool | None:
    if element is None:
        return None
    value = _leaf(element, path).strip()
    if value not in _BOOLEANS:
        raise _error(path, f"{value!r} is not a boolean", _TVS)
    return _BOOLEANS[value]


def _date(element: ET.Element, path: str) -> dt.date:
    value = _leaf(element, path).strip()
    try:
        if _DATE.fullmatch(value):
            return dt.date.fromisoformat(value)
    except ValueError:
        pass
    raise _error(path, f"{value!r} is not an ISO date (YYYY-MM-DD)", _TVS)


def _date_time(element: ET.Element, path: str) -> dt.datetime:
    value = _leaf(element, path).strip()
    try:
        if _DATE_TIME.fullmatch(value):
            return dt.datetime.fromisoformat(value)
    except ValueError:
        pass
    raise _error(path, f"{value!r} is not an ISO date-time", _TVS)


def _error(path: str, rule: str, source: str) -> DocumentError:
    return DocumentError(f"{path}: {rule} [{source}]")
