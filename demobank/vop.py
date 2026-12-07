"""Verification of Payee ([VOP] C.10.7): name matching and HIVPP contents.

The demo bank answers for every payee itself: the payee directory in the
configuration and the bank's own account holders are the "payee banks".
Matching is deterministic:

* exactly the registered name -> RCVC (match)
* same name after normalisation (case, umlauts, punctuation, word order)
  -> RVMC (close match), with the registered name
* any other name -> RVNM (no match)
* IBAN unknown, or payee marked ``vop = "unavailable"`` -> RVNA (not applicable)
* payee marked ``vop = "pending"`` -> PDNG for ``pending_polls`` polls first
* payee marked ``vop = "failed"`` -> no result, return code 9250
"""

from __future__ import annotations

import datetime as dt
import hashlib
import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any

from .config import BankConfig, PayeeConfig
from .formats import pain002
from .formats.model import CreditTransferOrder, VopResult
from .handlers.base import PAIN_002
from .ledger import Ledger

MATCH, CLOSE_MATCH, NO_MATCH, NOT_APPLICABLE, PENDING = "RCVC", "RVMC", "RVNM", "RVNA", "PDNG"
FAILED = "failed"  # no result at all: answered with 9250 ([VOP] C.10.7.1.1), not with HIVPP
REASON_NO_RESPONSE = "AB11"  # [DFÜ-A3] 2.2.6.6: payee PSP did not answer
REASON_UNSUPPORTED = "AG03"
VOP_SUBJECTS = ("HKCCS", "HKIPZ", "HKCSE", "HKCDE", "HKCDN")

EXPLANATION = (
    "Der Name des Zahlungsempfängers stimmt nicht (vollständig) mit dem Namen des Kontoinhabers überein "
    "oder konnte nicht geprüft werden. Wenn Sie den Auftrag trotzdem autorisieren, kann das Geld auf ein "
    "Konto gelangen, dessen Inhaber nicht der von Ihnen angegebene Empfänger ist. Ihr Zahlungsdienstleister "
    "haftet in diesem Fall nicht. (Demobank-Hinweis)"
)

_TRANSLITERATION = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"})


def normalise(name: str) -> str:
    text = name.casefold().translate(_TRANSLITERATION)
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c))
    words = re.findall(r"[a-z0-9]+", text)
    return " ".join(sorted(words))


def match(payee: PayeeConfig | None, requested: str, iban: str, end_to_end_id: str) -> VopResult:
    if payee is None:
        return VopResult(end_to_end_id, iban, requested, NOT_APPLICABLE, reason=REASON_UNSUPPORTED)
    if payee.vop == "failed":
        return VopResult(end_to_end_id, iban, requested, FAILED)
    if payee.vop == "unavailable":
        return VopResult(end_to_end_id, iban, requested, NOT_APPLICABLE, reason=REASON_NO_RESPONSE)
    if requested == payee.name:
        return VopResult(end_to_end_id, iban, requested, MATCH)
    if normalise(requested) == normalise(payee.name):
        return VopResult(end_to_end_id, iban, requested, CLOSE_MATCH, matched_name=payee.name)
    return VopResult(end_to_end_id, iban, requested, NO_MATCH)


def order_digest(pain: bytes) -> bytes:
    return hashlib.sha256(pain).digest()


@dataclass
class VopCheck:
    """One name check, from HKVPP to the matching HKVPA ([VOP] C.10.7.1)."""

    vop_id: bytes
    polling_id: bytes
    digest: bytes
    order: CreditTransferOrder
    results: list[VopResult]
    pending_polls: int
    order_code: str
    created: dt.datetime
    used: bool = False
    report: str = "deg"
    descriptors: list[str] = field(default_factory=list)

    @property
    def complete(self) -> bool:
        return self.pending_polls <= 0

    @property
    def all_match(self) -> bool:
        return self.complete and all(r.result == MATCH for r in self.results)


def run(bank: BankConfig, ledger: Ledger, order: CreditTransferOrder) -> tuple[list[VopResult], int]:
    """Results per transfer and how many polls the check stays pending."""
    directory = {p.iban: p for p in bank.payees}
    results, polls = [], 0
    for transfer in order.transfers:
        payee = directory.get(transfer.creditor.iban)
        if payee is None and (owner := ledger.owner_name(transfer.creditor.iban)) is not None:
            payee = PayeeConfig(transfer.creditor.iban, owner)
        if payee is not None and payee.vop == "pending":
            polls = max(polls, payee.pending_polls)
        results.append(match(payee, transfer.creditor.name, transfer.creditor.iban, transfer.end_to_end_id))
    return results, polls


def hivpp_values(check: VopCheck, bank_bic: str, message_id: str, now: dt.datetime) -> dict[str, Any]:
    """HIVPP for a pending or complete check ([VOP] C.10.7.1.1 'Kreditinstitutsrückmeldung')."""
    if not check.complete:
        return {"Polling-ID": check.polling_id, "Wartezeit vor nächster Abfrage": 1}
    values: dict[str, Any] = {"VOP-ID": check.vop_id}
    if check.report == "pain002":
        values["Payment Status Report Descriptor"] = pain002_descriptor()
        values["Payment Status Report"] = pain002.render_vop(
            check.results,
            message_id=message_id,
            original_message_id=check.order.message_id,
            created=now,
            original_payment_info_id=check.order.payment_info_id or None,
            debtor_agent_bic=bank_bic,
        )
    else:
        result = check.results[0]
        single: dict[str, Any] = {"IBAN Empfänger": result.creditor_iban, "VOP-Prüfergebnis": result.result}
        if result.result == CLOSE_MATCH:
            single["Abweichender Empfängername"] = result.matched_name
        if result.result == NOT_APPLICABLE and result.reason:
            single["Grund RVNA"] = result.reason
        values["Ergebnis VOP-Prüfung Einzeltransaktion"] = single
    if not check.all_match:
        values["Aufklärungstext Autorisierung trotz Abweichung"] = EXPLANATION
    return values


def pain002_descriptor() -> str:
    return PAIN_002
