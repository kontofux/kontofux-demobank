"""SEPA credit transfers: single (HKCCS, [Messages] C.10.2.1), instant
(HKIPZ/HKIPS, C.10.2.9), scheduled (HKCSE/HKCSB/HKCSL, C.10.2.2)."""

from __future__ import annotations

import datetime as dt
from typing import Any

from .. import rules
from ..config import BankConfig
from ..ledger import ScheduledTransfer
from ..responses import Reply, ok
from .base import PAIN_001, Context, Order, Transaction, describe_transfer, kti

MIN_LEAD_DAYS = 1  # BPD "Minimale Vorlaufzeit" for scheduled transfers
MAX_LEAD_DAYS = 365
STATUS_EXECUTED = "7"  # "Auftrag ausgeführt; Geld für den Zahlungsempfänger verfügbar" ([Messages] D)


def single(ctx: Context) -> Order:
    account = ctx.account()
    order, pain = ctx.read_pain(account)
    if order.instant:
        ctx.reject(rules.BIZ_PAIN, "the pain.001 is marked INST (SEPA Instant); use HKIPZ for instant payments")
    if order.requested_execution_date not in (None, ctx.today):
        ctx.reject(rules.BIZ_DATE, f"ReqdExctnDt {order.requested_execution_date} is not today; use HKCSE for scheduled transfers")
    ctx.check_funds(account, order)

    def execute(reply: Reply, ref: int | None) -> None:
        ctx.ledger.transfer(account, order, ctx.today)
        reply.add(ref, ok("0020"))

    return Order(execute, "Überweisung " + describe_transfer(order), order.total, order, pain)


def instant(ctx: Context) -> Order:
    account = ctx.account()
    order, pain = ctx.read_pain(account)
    if not order.instant:
        ctx.reject(rules.BIZ_PAIN, "HKIPZ needs a pain.001 marked as SEPA Instant (PmtTpInf/LclInstrm/Cd INST)")
    if order.total > ctx.bank.instant_limit:
        ctx.reject(rules.BIZ_INSTANT_LIMIT, f"{order.total} exceeds the instant limit {ctx.bank.instant_limit}")
    ctx.check_funds(account, order)

    def execute(reply: Reply, ref: int | None) -> None:
        ctx.ledger.transfer(account, order, ctx.today)
        order_id = ctx.next_id("IP")
        account.instant.add(order_id)
        reply.data_segment(ctx.response("HIIPZ"), {"Auftragsidentifikation": order_id, "Status SEPA-Auftrag": STATUS_EXECUTED}, ref)
        reply.add(ref, ok("0020", "Auftrag ausgeführt; Geld für den Empfänger verfügbar"))

    return Order(execute, "Echtzeitüberweisung " + describe_transfer(order), order.total, order, pain)


def instant_status(ctx: Context) -> Order:
    account = ctx.account()
    order_id = str(ctx.segment.get("Auftragsidentifikation"))
    if order_id not in account.instant:
        ctx.reject(rules.BIZ_ORDER_UNKNOWN, f"no instant payment {order_id!r} for account {account.iban}")

    def execute(reply: Reply, ref: int | None) -> None:
        values = {"Kontoverbindung international": kti(account), "Auftragsidentifikation": order_id, "Status SEPA-Auftrag": STATUS_EXECUTED}
        reply.data_segment(ctx.response("HIIPS"), values, ref)
        reply.add(ref, ok("0020"))

    return Order(execute, f"Status {order_id}")


def scheduled(ctx: Context) -> Order:
    account = ctx.account()
    order, pain = ctx.read_pain(account)
    day = order.requested_execution_date
    earliest = ctx.today + dt.timedelta(days=MIN_LEAD_DAYS)
    latest = ctx.today + dt.timedelta(days=MAX_LEAD_DAYS)
    if day is None or not earliest <= day <= latest:
        ctx.reject(rules.BIZ_DATE, f"ReqdExctnDt {day} must lie between {earliest} and {latest} (BPD Vorlaufzeit)")
    if order.instant:
        ctx.reject(rules.BIZ_PAIN, "scheduled transfers cannot be SEPA Instant")

    def execute(reply: Reply, ref: int | None) -> None:
        order_id = ctx.next_id("CS")
        account.scheduled[order_id] = ScheduledTransfer(order_id, day, pain, PAIN_001, order)
        reply.data_segment(ctx.response("HICSE"), {"Auftragsidentifikation": order_id}, ref)
        reply.add(ref, ok("0020", "Terminierte Überweisung angenommen"))

    return Order(execute, f"Terminüberweisung am {day:%d.%m.%Y}: " + describe_transfer(order), order.total, order, pain)


def scheduled_list(ctx: Context) -> Order:
    account = ctx.account()
    orders = sorted(account.scheduled.values(), key=lambda s: (s.execution_date, s.order_id))
    page, more = ctx.page(orders, ("HKCSB", account.iban), 50)

    def execute(reply: Reply, ref: int | None) -> None:
        for item in page:
            values: dict[str, Any] = {
                "Kontoverbindung international": kti(account),
                "SEPA Descriptor": item.descriptor,
                "SEPA pain message": item.pain,
                "Auftragsidentifikation": item.order_id,
                "Auftrag änderbar": False,
            }
            if ctx.segment.definition.version == 1:
                values["Auftrag löschbar"] = True
            else:
                values["Status SEPA-Auftrag"] = "1"  # in Terminierung
            reply.data_segment(ctx.response("HICSB"), values, ref)
        reply.add(ref, ok("0020") if page else ok("0020", "Keine terminierten Überweisungen vorhanden"))
        if more is not None:
            reply.add(ref, more)

    return Order(execute, f"Terminüberweisungen {account.iban}")


def scheduled_delete(ctx: Context) -> Order:
    account = ctx.account()
    order_id = str(ctx.segment.get("Auftragsidentifikation"))
    item = account.scheduled.get(order_id)
    if item is None:
        ctx.reject(rules.BIZ_ORDER_UNKNOWN, f"no scheduled transfer {order_id!r} on {account.iban}")

    def execute(reply: Reply, ref: int | None) -> None:
        account.scheduled.pop(order_id, None)
        reply.add(ref, ok("0020", "Terminierte Überweisung gelöscht"))

    return Order(execute, "Löschung Terminüberweisung " + describe_transfer(item.order), item.order.total)


def _sepa_formats(bank: BankConfig, version: int) -> dict[str, Any]:
    return {"Unterstützte SEPA-Datenformate": [PAIN_001]}


def _instant_parameters(bank: BankConfig, version: int) -> dict[str, Any]:
    values = _sepa_formats(bank, version)
    if version >= 2:
        values["Umwandlung nach SEPA-Überweisung zulässig erlaubt"] = False
    return values


def _instant_status_parameters(bank: BankConfig, version: int) -> dict[str, Any]:
    return {"Mindestwartezeit": 1, "Unterstützte SEPA-Datenformate": [PAIN_001]}


def _scheduled_parameters(bank: BankConfig, version: int) -> dict[str, Any]:
    return {"Minimale Vorlaufzeit": MIN_LEAD_DAYS, "Maximale Vorlaufzeit": MAX_LEAD_DAYS}


def _scheduled_list_parameters(bank: BankConfig, version: int) -> dict[str, Any]:
    values: dict[str, Any] = {"Eingabe Anzahl Einträge erlaubt": True, "Zeitraum möglich": False}
    if version >= 2:
        values["Unterstützte SEPA-Datenformate"] = [PAIN_001]
    return values


def _scheduled_delete_parameters(bank: BankConfig, version: int) -> dict[str, Any]:
    return {"Senden der Auftragsdaten erforderlich": False}


TRANSACTIONS = (
    Transaction("HKCCS", single, lambda bank, version: None),
    Transaction("HKIPZ", instant, _instant_parameters),
    Transaction("HKIPS", instant_status, _instant_status_parameters),
    Transaction("HKCSE", scheduled, _scheduled_parameters),
    Transaction("HKCSB", scheduled_list, _scheduled_list_parameters),
    Transaction("HKCSL", scheduled_delete, _scheduled_delete_parameters),
)
