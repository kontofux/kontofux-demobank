"""pain.002.001.10 VOP Status Report, as a bank returns it in HIVPP.

Sources:

* [VOP] D "Payment Status Report": a pain.002 as listed in DFÜ-Abkommen
  Anlage 3; "Art der Lieferung Payment Status Report": FinTS allows one
  payment information block, so the group figures are repeated in
  ``OrgnlPmtInfAndSts``; non-match transactions carry status, EndToEndId,
  name and IBAN from the pain.001 and, for RVMC, the payee bank's name.
* Anlage 3 V26.11, 2.2.6 "VOP Status Report – pain.002.001.10":

  - 2.2.6 / 2.2.6.7: results RCVC (match), RVMC (close match), RVNM (no
    match), RVNA (not applicable, reason AG03 or AB11), PDNG (interim).
  - 2.2.6.4: ``OrgnlMsgNmId`` "pain.001.001.09"; ``GrpSts`` RCVC if every
    transaction matched, RVCM otherwise unless one is still PDNG (then
    omitted); ``StsRsnInf`` once, its ``AddtlInf`` lines start with the
    status code and a space and are mandatory for every RVMC/RVNM/RVNA
    that occurs (RCVC optional, not sent; at most 5 lines per status);
    ``NbOfTxsPerSts`` only for statuses that occur.
  - 2.2.6.5: ``OrgnlNbOfTxs`` mandatory, ``PmtInfSts`` like ``GrpSts``,
    ``TxInfAndSts`` for (at least) every transaction that isn't RCVC.
  - 2.2.6.6: ``OrgnlEndToEndId`` and ``TxSts`` mandatory; ``StsRsnInf``
    once, only for RVNA (``Rsn/Cd`` AB11 or AG03, for AG03 one optional
    ``AddtlInf`` with free text) and RVMC (the payee's account holder name
    in ``AddtlInf``, continued in a second occurrence beyond 105
    characters); ``OrgnlTxRef`` with at least ``Cdtr/Pty/Nm`` and
    ``CdtrAcct/Id/IBAN`` as in the pain.001.

Choices where the annex leaves room or the model has no data:

* ``VopResult.reason`` ([VOP] "Grund RVNA") becomes ``Rsn/Cd`` AB11 or
  AG03 when it is exactly that code; any other text is the AG03
  explanation in ``AddtlInf`` (at most 105 characters).
* 2.2.6.3 makes ``GrpHdr/DbtrAgt`` with the bank's BIC mandatory and
  2.2.6.5 needs the original ``PmtInfId``; neither is a parameter of the
  fixed interface, so both are optional keyword arguments. Without a BIC
  ``DbtrAgt`` is omitted (valid ISO, not DK compliant); without a
  ``PmtInfId`` the original message id is used.
* The explanatory texts are the demo bank's own wording (German).
"""

from __future__ import annotations

import datetime as dt
import xml.etree.ElementTree as ET
from collections import Counter
from collections.abc import Sequence

from demobank.formats.camt052 import iso_date_time
from demobank.formats.model import VopResult

NAMESPACE = "urn:iso:std:iso:20022:tech:xsd:pain.002.001.10"
ORIGINAL_MESSAGE_NAME = "pain.001.001.09"

MATCH = "RCVC"
CLOSE_MATCH = "RVMC"
NO_MATCH = "RVNM"
NOT_APPLICABLE = "RVNA"
PENDING = "PDNG"
# Fixed order of the per-status counts.
VOP_RESULTS = (MATCH, CLOSE_MATCH, NO_MATCH, NOT_APPLICABLE, PENDING)
COMPLETED_WITH_MISMATCHES = "RVCM"
RVNA_REASON_CODES = frozenset(("AB11", "AG03"))
DEFAULT_RVNA_REASON = "AG03"

_MAX105 = 105
_MAX140 = 140
_MAX_NAME_PARTS = 2  # 2.2.6.6: the close-match name uses at most 2 AddtlInf

# 2.2.6.4 explanatory texts, prefixed with their status code on output.
_EXPLANATIONS: dict[str, tuple[str, ...]] = {
    CLOSE_MATCH: (
        "Der Empfängername weicht leicht vom Namen des Kontoinhabers ab.",
        "Bitte prüfen Sie den Namen, den die Empfängerbank genannt hat.",
    ),
    NO_MATCH: (
        "Der Empfängername stimmt nicht mit dem Namen des Kontoinhabers überein.",
        "Bei Ausführung kann das Geld an einen anderen Kontoinhaber gehen.",
    ),
    NOT_APPLICABLE: (
        "Der Empfängername konnte nicht geprüft werden.",
        "Bei Ausführung kann das Geld an einen anderen Kontoinhaber gehen.",
    ),
}


def render_vop(
    results: Sequence[VopResult],
    *,
    message_id: str,
    original_message_id: str,
    created: dt.datetime,
    original_payment_info_id: str | None = None,
    debtor_agent_bic: str | None = None,
) -> bytes:
    """The VOP Status Report (UTF-8) for the results of one pain.001."""
    _check_results(results)
    counts = Counter(result.result for result in results)
    document = ET.Element("Document", xmlns=NAMESPACE)
    report = _sub(document, "CstmrPmtStsRpt")
    _append_group_header(_sub(report, "GrpHdr"), message_id, created, debtor_agent_bic)

    group = _sub(report, "OrgnlGrpInfAndSts")
    _sub(group, "OrgnlMsgId", _text(original_message_id, 35, "original message id"))
    _sub(group, "OrgnlMsgNmId", ORIGINAL_MESSAGE_NAME)
    _sub(group, "OrgnlNbOfTxs", str(len(results)))
    _append_status(group, "GrpSts", counts)
    _append_explanations(group, counts)
    _append_counts(group, counts)

    payment = _sub(report, "OrgnlPmtInfAndSts")
    payment_info_id = original_payment_info_id or original_message_id
    _sub(payment, "OrgnlPmtInfId", _text(payment_info_id, 35, "original payment information id"))
    _sub(payment, "OrgnlNbOfTxs", str(len(results)))
    _append_status(payment, "PmtInfSts", counts)
    _append_counts(payment, counts)
    for result in results:
        if result.result != MATCH:
            _append_transaction(_sub(payment, "TxInfAndSts"), result)
    data: bytes = ET.tostring(document, encoding="UTF-8", xml_declaration=True)
    return data


def _check_results(results: Sequence[VopResult]) -> None:
    if not results:
        raise ValueError("a VOP status report needs at least one result")
    for result in results:
        if result.result not in VOP_RESULTS:
            raise ValueError(f"unknown VOP result {result.result!r}")
        if result.result == CLOSE_MATCH and not result.matched_name:
            raise ValueError(f"RVMC for {result.end_to_end_id!r} needs the matched name")


def _append_group_header(header: ET.Element, message_id: str, created: dt.datetime, bic: str | None) -> None:
    _sub(header, "MsgId", _text(message_id, 35, "message id"))
    _sub(header, "CreDtTm", iso_date_time(created))
    if bic:
        _sub(_sub(_sub(header, "DbtrAgt"), "FinInstnId"), "BICFI", bic)


def _append_status(parent: ET.Element, tag: str, counts: Counter[str]) -> None:
    """2.2.6.4/2.2.6.5: RCVC if all matched, RVCM once nothing is pending."""
    if set(counts) == {MATCH}:
        _sub(parent, tag, MATCH)
    elif PENDING not in counts:
        _sub(parent, tag, COMPLETED_WITH_MISMATCHES)


def _append_explanations(group: ET.Element, counts: Counter[str]) -> None:
    lines = [
        f"{status} {line}" for status in VOP_RESULTS if status in counts for line in _EXPLANATIONS.get(status, ())
    ]
    if lines:
        reason = _sub(group, "StsRsnInf")
        for line in lines:
            _sub(reason, "AddtlInf", line)


def _append_counts(parent: ET.Element, counts: Counter[str]) -> None:
    for status in VOP_RESULTS:
        if counts[status]:
            per_status = _sub(parent, "NbOfTxsPerSts")
            _sub(per_status, "DtldNbOfTxs", str(counts[status]))
            _sub(per_status, "DtldSts", status)


def _append_transaction(transaction: ET.Element, result: VopResult) -> None:
    _sub(transaction, "OrgnlEndToEndId", _text(result.end_to_end_id, 35, "end-to-end id"))
    _sub(transaction, "TxSts", result.result)
    if result.result == CLOSE_MATCH:
        _append_close_match_name(_sub(transaction, "StsRsnInf"), result.matched_name or "")
    elif result.result == NOT_APPLICABLE:
        _append_not_applicable_reason(_sub(transaction, "StsRsnInf"), result.reason)
    reference = _sub(transaction, "OrgnlTxRef")
    _sub(_sub(_sub(reference, "Cdtr"), "Pty"), "Nm", _text(result.requested_name, _MAX140, "creditor name"))
    _sub(_sub(_sub(reference, "CdtrAcct"), "Id"), "IBAN", result.creditor_iban)


def _append_close_match_name(reason: ET.Element, name: str) -> None:
    parts = [name[start : start + _MAX105] for start in range(0, len(name), _MAX105)]
    if len(parts) > _MAX_NAME_PARTS:
        raise ValueError(f"matched name longer than {_MAX_NAME_PARTS * _MAX105} characters")
    for part in parts:
        _sub(reason, "AddtlInf", part)


def _append_not_applicable_reason(reason: ET.Element, text: str | None) -> None:
    if text in RVNA_REASON_CODES:
        _sub(_sub(reason, "Rsn"), "Cd", text)
        return
    _sub(_sub(reason, "Rsn"), "Cd", DEFAULT_RVNA_REASON)
    if text:
        _sub(reason, "AddtlInf", _text(text, _MAX105, "RVNA reason"))


def _sub(parent: ET.Element, tag: str, text: str | None = None) -> ET.Element:
    element = ET.SubElement(parent, tag)
    element.text = text
    return element


def _text(value: str, max_length: int, what: str) -> str:
    if not 1 <= len(value) <= max_length:
        raise ValueError(f"{what} must have 1 to {max_length} characters, got {value!r}")
    return value
