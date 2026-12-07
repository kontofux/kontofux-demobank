"""In-memory accounts built from the configuration.

State lives only for the lifetime of the server process (docs/design.md §7):
a restart resets every account to ``demobank.toml``. Executed payments are
booked immediately so the next statement fetch shows them.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from decimal import Decimal

from .config import AccountConfig, BankConfig, UserConfig
from .formats.model import AccountRef, Booking, CreditTransferOrder, Party, Statement

GVC_TRANSFER_DEBIT = "116"
GVC_TRANSFER_CREDIT = "166"
GVC_STANDING_ORDER = "117"


@dataclass
class ScheduledTransfer:
    order_id: str
    execution_date: dt.date
    pain: bytes
    descriptor: str
    order: CreditTransferOrder


@dataclass
class StandingOrder:
    order_id: str
    pain: bytes
    descriptor: str
    details: dict[str, object]
    order: CreditTransferOrder


@dataclass
class Account:
    config: AccountConfig
    owner: str
    bic: str
    bank_code: str
    bookings: list[Booking]
    balance: Decimal  # current booked balance
    scheduled: dict[str, ScheduledTransfer] = field(default_factory=dict)
    standing: dict[str, StandingOrder] = field(default_factory=dict)
    instant: set[str] = field(default_factory=set)  # executed instant payments (HKIPS)
    _counter: int = 0

    @property
    def iban(self) -> str:
        return self.config.iban

    @property
    def ref(self) -> AccountRef:
        return AccountRef(self.iban, self.bic, self.config.currency, self.owner, self.config.number, self.bank_code)

    def next_ref(self, prefix: str) -> str:
        self._counter += 1
        return f"{prefix}{self.config.number}-{self._counter:05d}"

    def available(self) -> Decimal:
        return self.balance + self.config.limit

    def book(self, booking: Booking) -> None:
        self.bookings.append(booking)
        self.bookings.sort(key=lambda b: (b.booking_date, b.entry_ref))
        if booking.booked:
            self.balance += booking.amount

    def booked_between(self, start: dt.date, end: dt.date) -> list[Booking]:
        return [b for b in self.bookings if b.booked and start <= b.booking_date <= end]

    def pending(self) -> list[Booking]:
        return [b for b in self.bookings if not b.booked]

    def balance_after(self, day: dt.date) -> Decimal:
        later = sum((b.amount for b in self.bookings if b.booked and b.booking_date > day), Decimal(0))
        return self.balance - later

    def statement(self, entries: list[Booking], start: dt.date, end: dt.date, created: dt.datetime, sequence: int, message_id: str) -> Statement:
        """A statement for ``entries`` (one page) with the balances around them."""
        if entries:
            first = (entries[0].booking_date, entries[0].entry_ref)
            from_first = (b.amount for b in self.bookings if b.booked and (b.booking_date, b.entry_ref) >= first)
            opening = self.balance - sum(from_first, Decimal(0))
            closing = opening + sum((b.amount for b in entries if b.booked), Decimal(0))
            opening_date, closing_date = entries[0].booking_date, entries[-1].booking_date
        else:
            opening = closing = self.balance_after(end)
            opening_date = closing_date = end
        return Statement(
            account=self.ref,
            bookings=tuple(entries),
            opening_balance=opening,
            opening_date=opening_date,
            closing_balance=closing,
            closing_date=closing_date,
            created=created,
            message_id=message_id,
            from_date=start,
            to_date=end,
            sequence=sequence,
        )


class Ledger:
    """All accounts of one bank, keyed by IBAN and by account number."""

    def __init__(self, bank: BankConfig, today: dt.date) -> None:
        self.bank = bank
        self.accounts: dict[str, Account] = {}
        for user in bank.users:
            for account_config in user.accounts:
                self.accounts[account_config.iban] = _account(bank, user, account_config, today)

    def of_user(self, user: UserConfig) -> list[Account]:
        return [self.accounts[a.iban] for a in user.accounts]

    def owner_name(self, iban: str) -> str | None:
        account = self.accounts.get(iban)
        return account.owner if account else None

    def transfer(self, account: Account, order: CreditTransferOrder, day: dt.date, gvc: str = GVC_TRANSFER_DEBIT) -> None:
        """Books every transfer of ``order`` as a debit; credits another demo account of this bank."""
        for transfer in order.transfers:
            account.book(
                Booking(
                    entry_ref=account.next_ref("E"),
                    booking_date=day,
                    value_date=day,
                    amount=-transfer.amount,
                    currency=transfer.currency,
                    counterparty=transfer.creditor,
                    purpose=transfer.purpose,
                    end_to_end_id=transfer.end_to_end_id,
                    transaction_code=gvc,
                )
            )
            target = self.accounts.get(transfer.creditor.iban)
            if target is not None and target is not account:
                target.book(
                    Booking(
                        entry_ref=target.next_ref("E"),
                        booking_date=day,
                        value_date=day,
                        amount=transfer.amount,
                        currency=transfer.currency,
                        counterparty=Party(order.debtor.name, order.debtor.iban, order.debtor.bic),
                        purpose=transfer.purpose,
                        end_to_end_id=transfer.end_to_end_id,
                        transaction_code=GVC_TRANSFER_CREDIT,
                    )
                )


def _account(bank: BankConfig, user: UserConfig, config: AccountConfig, today: dt.date) -> Account:
    account = Account(config, user.name, bank.bic, bank.bank_code, [], config.balance)
    initial = []
    for index, entry in enumerate(sorted(config.bookings, key=lambda b: b.day)):
        initial.append(
            Booking(
                entry_ref=f"C{config.number}-{index + 1:05d}",
                booking_date=today + dt.timedelta(days=entry.day),
                value_date=today + dt.timedelta(days=entry.day),
                amount=entry.amount,
                currency=config.currency,
                counterparty=Party(entry.name, entry.iban, entry.bic),
                purpose=entry.purpose,
                end_to_end_id=None,
                transaction_code=entry.gvc or (GVC_TRANSFER_CREDIT if entry.amount > 0 else GVC_TRANSFER_DEBIT),
                booked=entry.booked,
            )
        )
    # The configured balance is today's booked balance, i.e. after all configured bookings.
    account.bookings = initial
    return account
