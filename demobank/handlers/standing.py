"""SEPA standing orders ([Messages] C.10.2.3): create (HKCDE), list (HKCDB),
change (HKCDN), delete (HKCDL)."""

from __future__ import annotations

import datetime as dt
from typing import Any

from .. import rules
from ..config import BankConfig
from ..ledger import Account, StandingOrder
from ..responses import Reply, ok
from .base import PAIN_001, Context, Order, Transaction, describe_transfer, kti

MONTHLY_TURNUS = "010203040506070809101112"  # BPD "Turnus in Monaten": 01 (monthly) .. 12 (yearly)
WEEKLY_TURNUS = "0102030452"
MONTH_DAYS = "".join(f"{d:02d}" for d in range(1, 31)) + "99"  # 01..30 and 99 = ultimo
WEEK_DAYS = "1234567"
MIN_LEAD_DAYS = 1
MAX_LEAD_DAYS = 365


def _pairs(text: str) -> set[str]:
    return {text[i : i + 2] for i in range(0, len(text), 2)}


def _details(ctx: Context) -> dict[str, Any]:
    details = ctx.segment.get("Dauerauftragdetails")
    if not details:
        ctx.reject(rules.DE_MISSING, "Dauerauftragdetails missing")
    unit = details.get("Zeiteinheit")
    turnus = f"{int(details.get('Turnus', 0)):02d}"
    day = f"{int(details.get('Ausführungstag', 0)):02d}"
    if unit == "M":
        if turnus not in _pairs(MONTHLY_TURNUS):
            ctx.reject(rules.DE_VALUE, f"Turnus {turnus} not in BPD 'Turnus in Monaten' {MONTHLY_TURNUS}")
        if day not in _pairs(MONTH_DAYS):
            ctx.reject(rules.DE_VALUE, f"Ausführungstag {day} not in BPD 'Ausführungstage pro Monat'")
    else:
        if turnus not in _pairs(WEEKLY_TURNUS):
            ctx.reject(rules.DE_VALUE, f"Turnus {turnus} not in BPD 'Turnus in Wochen' {WEEKLY_TURNUS}")
        if day[-1] not in WEEK_DAYS:
            ctx.reject(rules.DE_VALUE, f"Ausführungstag {day} not in BPD 'Ausführungstage pro Woche'")
    first = details.get("Erstmals ausführen am")
    first_day = _virtual_date(first)
    earliest = ctx.today + dt.timedelta(days=MIN_LEAD_DAYS)
    if first_day < earliest or first_day > ctx.today + dt.timedelta(days=MAX_LEAD_DAYS):
        ctx.reject(rules.BIZ_DATE, f"Erstmals ausführen am {first} must lie between {earliest} and {MAX_LEAD_DAYS} days ahead")
    last = details.get("Letztmals ausführen am")
    if last and _virtual_date(last) < first_day:
        ctx.reject(rules.BIZ_DATE, f"Letztmals ausführen am {last} lies before Erstmals ausführen am {first}")
    return dict(details)


def _virtual_date(text: str) -> dt.date:
    """vdat allows day 31 in every month ([Formals] B.4.2); compare by the month's last day."""
    year, month, day = int(text[:4]), int(text[4:6]), int(text[6:])
    for candidate in range(day, 27, -1):
        try:
            return dt.date(year, month, candidate)
        except ValueError:
            continue
    return dt.date(year, month, day)


def create(ctx: Context) -> Order:
    account = ctx.account()
    order, pain = ctx.read_pain(account)
    details = _details(ctx)

    def execute(reply: Reply, ref: int | None) -> None:
        order_id = ctx.next_id("DA")
        account.standing[order_id] = StandingOrder(order_id, pain, PAIN_001, details, order)
        reply.data_segment(ctx.response("HICDE"), {"Auftragsidentifikation": order_id}, ref)
        reply.add(ref, ok("0020", "Dauerauftrag eingerichtet"))

    return Order(execute, "Dauerauftrag " + describe_transfer(order), order.total, order, pain)


def _existing(ctx: Context, account: Account) -> StandingOrder:
    order_id = str(ctx.segment.get("Auftragsidentifikation") or "")
    item = account.standing.get(order_id)
    if item is None:
        ctx.reject(rules.BIZ_ORDER_UNKNOWN, f"no standing order {order_id!r} on {account.iban}")
    return item


def listing(ctx: Context) -> Order:
    account = ctx.account()
    wanted = ctx.segment.get("Auftragsidentifikation")
    orders = [o for o in sorted(account.standing.values(), key=lambda o: o.order_id) if not wanted or o.order_id == wanted]
    page, more = ctx.page(orders, ("HKCDB", account.iban, wanted), 50)

    def execute(reply: Reply, ref: int | None) -> None:
        for item in page:
            values = {
                "Kontoverbindung international": kti(account),
                "SEPA Descriptor": item.descriptor,
                "SEPA pain message": item.pain,
                "Auftragsidentifikation": item.order_id,
                "Dauerauftragdetails": item.details,
                "Auftrag änderbar": True,
                "Auftrag aussetzbar": False,
                "Auftrag löschbar": True,
            }
            reply.data_segment(ctx.response("HICDB"), values, ref)
        reply.add(ref, ok("0020") if page else ok("0020", "Keine Daueraufträge vorhanden"))
        if more is not None:
            reply.add(ref, more)

    return Order(execute, f"Daueraufträge {account.iban}")


def change(ctx: Context) -> Order:
    account = ctx.account()
    old = _existing(ctx, account)
    order, pain = ctx.read_pain(account)
    details = _details(ctx)

    def execute(reply: Reply, ref: int | None) -> None:
        account.standing[old.order_id] = StandingOrder(old.order_id, pain, PAIN_001, details, order)
        reply.data_segment(ctx.response("HICDN"), {"Auftragsidentifikation": old.order_id}, ref)
        reply.add(ref, ok("0020", "Dauerauftrag geändert"))

    return Order(execute, "Änderung Dauerauftrag " + describe_transfer(order), order.total, order, pain)


def delete(ctx: Context) -> Order:
    account = ctx.account()
    item = _existing(ctx, account)

    def execute(reply: Reply, ref: int | None) -> None:
        account.standing.pop(item.order_id, None)
        reply.add(ref, ok("0020", "Dauerauftrag gelöscht"))

    return Order(execute, "Löschung Dauerauftrag " + describe_transfer(item.order), item.order.total)


def _create_parameters(bank: BankConfig, version: int) -> dict[str, Any]:
    return {
        "Maximale Anzahl Verwendungszweckzeilen": 4,
        "Minimale Vorlaufzeit": MIN_LEAD_DAYS,
        "Maximale Vorlaufzeit": MAX_LEAD_DAYS,
        "Turnus in Monaten": MONTHLY_TURNUS,
        "Ausführungstage pro Monat": MONTH_DAYS,
        "Turnus in Wochen": WEEKLY_TURNUS,
        "Ausführungstage pro Woche": WEEK_DAYS,
    }


def _change_parameters(bank: BankConfig, version: int) -> dict[str, Any]:
    changeable = dict.fromkeys(
        (
            "CreditorAccount/Agent änderbar", "Creditor änderbar", "InstructedAmount änderbar",
            "RemittanceInformation änderbar", "Erstes Ausführungsdatum änderbar", "Zeiteinheit änderbar",
            "Turnus änderbar", "Ausführungstag änderbar", "Letztes Ausführungsdatum änderbar",
        ),
        True,
    )
    return {
        "Anzahl terminierter Änderungen": 0,
        "Minimale Vorlaufzeit": MIN_LEAD_DAYS,
        "Maximale Vorlaufzeit": MAX_LEAD_DAYS,
        **changeable,
        "Turnus in Monaten": MONTHLY_TURNUS,
        "Ausführungstage pro Monat": MONTH_DAYS,
        "Turnus in Wochen": WEEKLY_TURNUS,
        "Ausführungstage pro Woche": WEEK_DAYS,
    }


def _delete_parameters(bank: BankConfig, version: int) -> dict[str, Any]:
    return {
        "Minimale Vorlaufzeit": 0,
        "Maximale Vorlaufzeit": MAX_LEAD_DAYS,
        "Löschung terminierbar": False,
        "Senden der Auftragsdaten erforderlich": False,
    }


TRANSACTIONS = (
    Transaction("HKCDE", create, _create_parameters),
    Transaction("HKCDB", listing, lambda bank, version: {"Eingabe Anzahl Einträge erlaubt": True}),
    Transaction("HKCDN", change, _change_parameters),
    Transaction("HKCDL", delete, _delete_parameters),
)
