"""Neutral data model shared by the document writers and readers.

The FinTS handlers build these values from the ledger; the format modules
turn them into MT940 / camt.052 / pain.002 bytes, or read pain.001 into
:class:`CreditTransferOrder`.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True)
class Party:
    name: str
    iban: str
    bic: str | None = None


@dataclass(frozen=True)
class AccountRef:
    iban: str
    bic: str
    currency: str
    owner_name: str
    account_number: str
    bank_code: str


@dataclass(frozen=True)
class Booking:
    """One booked (or pending) entry on an account.

    ``amount`` is signed: negative = debit, positive = credit.
    ``transaction_code`` is the German GVC (DK "Geschäftsvorfallcode",
    e.g. "116" SEPA credit transfer debit, "166" SEPA credit transfer credit).
    """

    entry_ref: str
    booking_date: dt.date
    value_date: dt.date
    amount: Decimal
    currency: str
    counterparty: Party | None
    purpose: str
    end_to_end_id: str | None = None
    transaction_code: str = "116"
    booked: bool = True


@dataclass(frozen=True)
class Statement:
    """Entries of one account for a period, with balances around them."""

    account: AccountRef
    bookings: tuple[Booking, ...]
    opening_balance: Decimal
    opening_date: dt.date
    closing_balance: Decimal
    closing_date: dt.date
    created: dt.datetime
    message_id: str
    from_date: dt.date
    to_date: dt.date
    sequence: int = 1  # page / statement number, used in MT940 :28C: and camt ElctrncSeqNb


@dataclass(frozen=True)
class CreditTransfer:
    end_to_end_id: str
    amount: Decimal
    currency: str
    creditor: Party
    purpose: str


@dataclass(frozen=True)
class CreditTransferOrder:
    """Content of a pain.001 document (one payment information block)."""

    message_id: str
    debtor: Party
    instant: bool
    requested_execution_date: dt.date | None
    batch_booking: bool | None
    transfers: tuple[CreditTransfer, ...]
    payment_info_id: str = ""

    @property
    def total(self) -> Decimal:
        return sum((t.amount for t in self.transfers), Decimal(0))


class DocumentError(ValueError):
    """A customer document (pain.001) is invalid; ``detail`` says why and where."""

    def __init__(self, detail: str) -> None:
        super().__init__(detail)
        self.detail = detail


@dataclass(frozen=True)
class VopResult:
    """Result of Verification of Payee for one transfer ([VOP] D data dictionary)."""

    end_to_end_id: str
    creditor_iban: str
    requested_name: str
    result: str  # RCVC (match), RVMC (close match), RVNM (no match), RVNA (not applicable), PDNG (pending)
    matched_name: str | None = None  # the account holder's name for RVMC (close match)
    reason: str | None = None  # "Grund RVNA"
