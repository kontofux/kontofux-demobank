"""Statements: MT940 (HKKAZ #7, [Messages] C.2.1.1.1.2) and camt.052 (HKCAZ #1,
[Messages] C.2.3.1.1.1), both with touchdown ([Formals] B.6.3).

One page = one MT940 / one camt.052 document with the balances around its
entries. Pending entries are delivered only by HKCAZ ("Nicht gebuchte
camt-Umsätze", camt.052 with status PDNG); the MT942 that HKKAZ would need
for them is not implemented (README "Limits").
"""

from __future__ import annotations

import datetime as dt
from typing import Any

from .. import rules
from ..config import BankConfig
from ..formats import camt052, mt940
from ..responses import Reply, ok
from .base import CAMT_052, Context, Order, Transaction, kti

STORAGE_DAYS = 365  # BPD "Speicherzeitraum"


def _period(ctx: Context) -> tuple[dt.date, dt.date]:
    def date(name: str) -> dt.date | None:
        value = ctx.segment.get(name)
        return dt.datetime.strptime(value, "%Y%m%d").date() if value else None

    start = date("Von Datum") or ctx.today - dt.timedelta(days=STORAGE_DAYS)
    end = date("Bis Datum") or ctx.today
    if start > end:
        ctx.reject(rules.BIZ_PERIOD, f"Von Datum {start} is after Bis Datum {end}")
    return start, end


def mt940_statements(ctx: Context) -> Order:
    ctx.no_all_accounts()
    account = ctx.account()
    start, end = _period(ctx)
    entries = account.booked_between(start, end)
    page, more = ctx.page(entries, ("HKKAZ", account.iban, start, end), account.config.page_size)
    sequence = entries.index(page[0]) // max(len(page), 1) + 1 if page else 1

    def execute(reply: Reply, ref: int | None) -> None:
        statement = account.statement(page, start, end, ctx.now, sequence, ctx.next_id("STMT"))
        reply.data_segment(ctx.response("HIKAZ"), {"Gebuchte Umsätze": mt940.render(statement)}, ref)
        reply.add(ref, ok("0020"))
        if more is not None:
            reply.add(ref, more)

    return Order(execute, f"Umsätze {account.iban}")


def mt940_parameters(bank: BankConfig, version: int) -> dict[str, Any]:
    return {"Speicherzeitraum": STORAGE_DAYS, "Eingabe Anzahl Einträge erlaubt": True, "Alle Konten erlaubt": False}


def camt_statements(ctx: Context) -> Order:
    ctx.no_all_accounts()
    account = ctx.account()
    descriptors = (ctx.segment.get("Unterstützte camt-messages") or {}).get("camt-Descriptor", [])
    if CAMT_052 not in descriptors:
        ctx.reject(rules.BIZ_CAMT_DESCRIPTOR, f"requested {', '.join(descriptors) or 'nothing'}; this bank offers {CAMT_052}")
    start, end = _period(ctx)
    entries = account.booked_between(start, end)
    page, more = ctx.page(entries, ("HKCAZ", account.iban, start, end), account.config.page_size)
    sequence = entries.index(page[0]) // max(len(page), 1) + 1 if page else 1

    def execute(reply: Reply, ref: int | None) -> None:
        statement = account.statement(page, start, end, ctx.now, sequence, ctx.next_id("CAMT"))
        values: dict[str, Any] = {
            "Kontoverbindung international": kti(account),
            "camt-Descriptor": CAMT_052,
            "Gebuchte camt-Umsätze": {"camt-Umsätze gebucht": [camt052.render(statement)]},
        }
        pending = account.pending()
        if more is None and pending:
            pending_statement = account.statement(pending, start, end, ctx.now, sequence + 1, ctx.next_id("CAMT"))
            values["Nicht gebuchte camt-Umsätze"] = camt052.render(pending_statement)
        reply.data_segment(ctx.response("HICAZ"), values, ref)
        reply.add(ref, ok("0020"))
        if more is not None:
            reply.add(ref, more)

    return Order(execute, f"camt-Umsätze {account.iban}")


def camt_parameters(bank: BankConfig, version: int) -> dict[str, Any]:
    return {
        "Speicherzeitraum": STORAGE_DAYS,
        "Eingabe Anzahl Einträge erlaubt": True,
        "Alle Konten erlaubt": False,
        "Unterstützte camt-Datenformate": [CAMT_052],
    }


TRANSACTIONS = (
    Transaction("HKKAZ", mt940_statements, mt940_parameters),
    Transaction("HKCAZ", camt_statements, camt_parameters),
)
