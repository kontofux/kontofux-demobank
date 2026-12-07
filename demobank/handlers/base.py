"""What a business-transaction handler sees and returns.

A handler validates one order segment and returns an :class:`Order` whose
``execute`` writes the result into the reply. The engine decides whether a
TAN is needed in between ([PINTAN] B.4.2), so handlers never deal with SCA,
and Verification of Payee only needs the ``vop_subject`` of an order.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from typing import TYPE_CHECKING, Any, NoReturn

from .. import rules
from ..config import BankConfig, UserConfig
from ..dialog import Dialog, Touchdown
from ..formats import pain001
from ..formats.model import CreditTransferOrder, DocumentError
from ..ledger import Account, Ledger
from ..responses import Code, Reply, ok
from ..rules import Finding, Rule
from ..schema.core import Decoded, SegmentDef

if TYPE_CHECKING:
    from ..schema import Registry

PAIN_001 = "urn:iso:std:iso:20022:tech:xsd:pain.001.001.09"
CAMT_052 = "urn:iso:std:iso:20022:tech:xsd:camt.052.001.08"
PAIN_002 = "urn:iso:std:iso:20022:tech:xsd:pain.002.001.10"
KIK_COUNTRY = "280"


class Rejected(Exception):
    """The order is refused; ``finding`` names the rule."""

    def __init__(self, finding: Finding) -> None:
        super().__init__(finding.describe())
        self.finding = finding


@dataclass
class Order:
    execute: Callable[[Reply, int | None], None]
    summary: str = ""
    amount: Decimal | None = None
    vop_subject: CreditTransferOrder | None = None
    pain: bytes | None = None


@dataclass
class Context:
    """Everything a handler may use; built by the engine for one segment."""

    bank: BankConfig
    ledger: Ledger
    dialog: Dialog
    user: UserConfig
    segment: Decoded
    registry: Registry
    now: dt.datetime
    next_id: Callable[[str], str]

    @property
    def today(self) -> dt.date:
        return self.now.date()

    def reject(self, rule: Rule, detail: str, element: str = "") -> NoReturn:
        location = f"{self.segment.label} #{self.segment.number}"
        raise Rejected(Finding(rule, detail, location, self.segment.number, element))

    def response(self, code: str) -> SegmentDef:
        """The bank segment answering this customer segment, in the same version ([Formals] B.7.4)."""
        definition = self.registry.find(code, self.segment.definition.version)
        assert definition is not None, f"{code}:{self.segment.definition.version} not defined"
        return definition

    def account(self, name: str = "Kontoverbindung international") -> Account:
        """The user's account named by a kti/ktv group ([Messages] B.3)."""
        value = self.segment.get(name) or {}
        iban = value.get("IBAN")
        number = value.get("Konto-/Depotnummer")
        bank_code = (value.get("Kreditinstitutskennung") or {}).get("Kreditinstitutscode")
        for account in self.ledger.of_user(self.user):
            if iban and account.iban == iban:
                return account
            if not iban and number and account.config.number == number and bank_code == self.bank.bank_code:
                return account
        shown = iban or f"{number}/{bank_code}"
        self.reject(rules.BIZ_ACCOUNT, f"account {shown} is not an account of user {self.user.login}", "2")

    def no_all_accounts(self) -> None:
        if self.segment.get("Alle Konten") == "J":
            self.reject(rules.BIZ_NOT_ALLOWED, "'Alle Konten' = J is not offered (BPD 'Alle Konten erlaubt' = N)")

    def page(self, items: list[Any], request: tuple[Any, ...], page_size: int) -> tuple[list[Any], Code | None]:
        """One page of ``items`` and, if more follow, code 3040 with the new Aufsetzpunkt ([Formals] B.6.3)."""
        start = 0
        token = self.segment.get("Aufsetzpunkt")
        if token:
            touchdown = self.dialog.touchdowns.pop(str(token), None)
            if touchdown is None or touchdown.request != request:
                self.reject(rules.BIZ_TOUCHDOWN, f"Aufsetzpunkt {token!r} was not issued for this request in dialog {self.dialog.id}")
            start = touchdown.position
        limit = self.segment.get("Maximale Anzahl Einträge")
        size = min(page_size, int(limit)) if limit else page_size
        page = items[start : start + size]
        if start + size >= len(items):
            return page, None
        new_token = self.next_id("TD")
        self.dialog.touchdowns[new_token] = Touchdown(request, start + size)
        return page, ok("3040", params=(new_token,))

    def read_pain(self, account: Account, single: bool = True) -> tuple[CreditTransferOrder, bytes]:
        """The pain.001 of a SEPA order segment, checked against the segment ([Messages] C.10.2)."""
        descriptor = self.segment.get("SEPA Descriptor")
        if descriptor != PAIN_001:
            self.reject(rules.BIZ_SEPA_DESCRIPTOR, f"SEPA Descriptor {descriptor!r}; this bank offers {PAIN_001}")
        data = self.segment.get("SEPA pain message")
        if not isinstance(data, bytes):
            self.reject(rules.DE_MISSING, "SEPA pain message missing")
        try:
            order = pain001.read(data)
        except DocumentError as error:
            self.reject(rules.BIZ_PAIN, error.detail)
        if order.debtor.iban != account.iban:
            self.reject(rules.BIZ_DEBTOR, f"pain.001 debtor IBAN {order.debtor.iban} differs from the segment's account {account.iban}")
        if single and len(order.transfers) != 1:
            self.reject(rules.BIZ_PAIN, f"{self.segment.definition.code} is a single order; the pain.001 has {len(order.transfers)} transactions")
        if any(t.currency != account.config.currency for t in order.transfers):
            self.reject(rules.BIZ_PAIN, f"currency differs from the account currency {account.config.currency}")
        return order, data

    def check_funds(self, account: Account, order: CreditTransferOrder) -> None:
        if order.total > account.available():
            self.reject(rules.BIZ_FUNDS, f"amount {order.total} exceeds the available {account.available()} {account.config.currency}")


def kti(account: Account) -> dict[str, Any]:
    """Kontoverbindung international of one of the bank's accounts."""
    return {
        "IBAN": account.iban,
        "BIC": account.bic,
        "Konto-/Depotnummer": account.config.number,
        "Kreditinstitutskennung": {"Länderkennzeichen": KIK_COUNTRY, "Kreditinstitutscode": account.bank_code},
    }


def describe_transfer(order: CreditTransferOrder) -> str:
    transfer = order.transfers[0]
    amount = f"{transfer.amount:.2f}".replace(".", ",")
    more = f" (+{len(order.transfers) - 1} weitere)" if len(order.transfers) > 1 else ""
    return f"{amount} {transfer.currency} an {transfer.creditor.name}, {transfer.creditor.iban}{more}"


@dataclass(frozen=True)
class Transaction:
    """One business transaction: its handler and its BPD parameter values."""

    code: str
    handler: Callable[[Context], Order]
    parameters: Callable[[BankConfig, int], dict[str, Any] | None]
    account_related: bool = True
