"""TAN media list (HKTAB #5, [PINTAN] C.3.1.1)."""

from __future__ import annotations

from typing import Any

from ..config import BankConfig
from ..responses import Reply, ok
from .base import Context, Order, Transaction

STATUS_ACTIVE = "1"


def tan_media(ctx: Context) -> Order:
    kind = ctx.segment.get("TAN-Medium-Art")  # 0 all, 1 active, 2 available
    wanted_class = ctx.segment.get("TAN-Medium-Klasse")  # A = all media
    media = [m for m in ctx.user.tan_media if wanted_class in ("A", m.kind)]
    if kind == "2":
        media = []  # every demo medium is active

    def execute(reply: Reply, ref: int | None) -> None:
        listing: list[dict[str, Any]] = []
        for medium in media:
            entry: dict[str, Any] = {"TAN-Medium-Klasse": medium.kind, "Status": STATUS_ACTIVE, "Bezeichnung des TAN-Mediums": medium.name}
            if medium.kind == "M" and medium.phone_masked:
                entry["Mobiltelefonnummer verschleiert"] = medium.phone_masked
            if medium.kind == "G":
                entry["Kartennummer"] = "0000000001"
                entry["Kartenfolgenummer"] = "1"
            listing.append(entry)
        reply.data_segment(ctx.response("HITAB"), {"TAN-Einsatzoption": "0", "TAN-Medium-Liste": listing}, ref)
        reply.add(ref, ok("0020"))

    return Order(execute, "TAN-Medien")


def _parameters(bank: BankConfig, version: int) -> dict[str, Any] | None:
    return None


TRANSACTIONS = (Transaction("HKTAB", tan_media, _parameters, account_related=False),)
