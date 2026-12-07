"""SEPA account list (HKSPA, [Messages] C.10.1) and balance (HKSAL, [Messages] C.2.1.2)."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from ..config import BankConfig
from ..responses import Reply, ok
from .base import KIK_COUNTRY, PAIN_001, Context, Order, Transaction, kti


def accounts(ctx: Context) -> Order:
    requested = ctx.segment.get("Kontoverbindung", [])
    if ctx.segment.get("Aufsetzpunkt"):
        ctx.page([], ("HKSPA",), 1)  # no touchdown is ever issued for the short account list
    own = ctx.ledger.of_user(ctx.user)
    wanted = {(r.get("Konto-/Depotnummer"), (r.get("Kreditinstitutskennung") or {}).get("Kreditinstitutscode")) for r in requested}
    selected = [a for a in own if not wanted or (a.config.number, a.bank_code) in wanted]

    def execute(reply: Reply, ref: int | None) -> None:
        values = [
            {
                "Kontoverwendung SEPA": "J",
                "IBAN": a.iban,
                "BIC": a.bic,
                "Konto-/Depotnummer": a.config.number,
                "Kreditinstitutskennung": {"Länderkennzeichen": KIK_COUNTRY, "Kreditinstitutscode": a.bank_code},
            }
            for a in selected
        ]
        reply.data_segment(ctx.response("HISPA"), {"SEPA-Kontoverbindung": values}, ref)
        reply.add(ref, ok("0020"))

    return Order(execute, "SEPA-Kontoverbindungen")


def accounts_parameters(bank: BankConfig, version: int) -> dict[str, Any]:
    values: dict[str, Any] = {
        "Einzelkontenabruf erlaubt": True,
        "Nationale Kontoverbindung erlaubt": False,
        "Strukturierter Verwendungszweck erlaubt": False,
        "Unterstützte SEPA-Datenformate": [PAIN_001],
    }
    if version >= 2:
        values["Eingabe Anzahl Einträge erlaubt"] = False
    if version >= 3:
        values["Anzahl reservierter Verwendungszweckstellen"] = 0
    return values


def _sdo(amount: Decimal, currency: str, day: Any, time: Any = None) -> dict[str, Any]:
    """Saldo ([Messages] B.4): unsigned amount with credit/debit mark."""
    values = {"Soll-Haben-Kennzeichen": "C" if amount >= 0 else "D", "Betrag": {"Wert": abs(amount), "Währung": currency}, "Datum": day}
    if time is not None:
        values["Uhrzeit"] = time
    return values


def balance(ctx: Context) -> Order:
    ctx.no_all_accounts()
    account = ctx.account()
    if ctx.segment.get("Aufsetzpunkt"):
        ctx.page([], ("HKSAL", account.iban), 1)

    def execute(reply: Reply, ref: int | None) -> None:
        currency = account.config.currency
        values: dict[str, Any] = {
            "Kontoverbindung international": kti(account),
            "Kontoproduktbezeichnung": account.config.name,
            "Kontowährung": currency,
            "Gebuchter Saldo": _sdo(account.balance, currency, ctx.today, ctx.now.time()),
            "Verfügbarer Betrag": {"Wert": max(account.available(), Decimal(0)), "Währung": currency},
            "Buchungszeitpunkt": {"Datum": ctx.today, "Uhrzeit": ctx.now.time()},
        }
        pending = sum((b.amount for b in account.pending()), Decimal(0))
        if account.pending():
            values["Saldo der vorgemerkten Umsätze"] = _sdo(pending, currency, ctx.today)
        if account.config.limit > 0:
            values["Kreditlinie"] = {"Wert": account.config.limit, "Währung": currency}
        if account.balance < 0:
            values["Überziehung"] = {"Wert": -account.balance, "Währung": currency}
        reply.data_segment(ctx.response("HISAL"), values, ref)
        reply.add(ref, ok("0020"))

    return Order(execute, f"Saldo {account.iban}")


def balance_parameters(bank: BankConfig, version: int) -> dict[str, Any] | None:
    return {"Eingabe Anzahl Einträge erlaubt": False} if version >= 8 else None


TRANSACTIONS = (
    Transaction("HKSPA", accounts, accounts_parameters, account_related=False),
    Transaction("HKSAL", balance, balance_parameters),
)
