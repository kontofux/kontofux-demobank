"""Strong customer authentication: TAN procedures and pending orders.

Process variant 2 only ([PINTAN] B.4.2): step 1 (HKTAN TAN-Prozess 4 with
the order) returns a challenge, step 2 (HKTAN TAN-Prozess 2 with the TAN in
HNSHA, or TAN-Prozess S for decoupled status queries) executes the order.

A :class:`TanProcedure` turns an order into a challenge and checks the
answer. Text TANs and decoupled approval are implemented; chipTAN
(flicker/QR) and photoTAN plug in as further procedures that fill
``Challenge.hhd_uc`` ([PINTAN] data dictionary "Challenge HHD_UC") once
the HHD/photoTAN specifications are available (docs/design.md §7).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol

from .config import TanMethod, UserConfig

NOREF = "noref"  # [PINTAN] B.4.3.3 step 2b (A): fixed FinTS filler values
NOCHALLENGE = "nochallenge"


@dataclass(frozen=True)
class Challenge:
    text: str  # HITAN "Challenge" (an..2048)
    hhd_uc: bytes | None = None  # HITAN "Challenge HHD_UC" (chipTAN/photoTAN)


class TanProcedure(Protocol):
    decoupled: bool

    def challenge(self, method: TanMethod, user: UserConfig, summary: str, medium: str | None) -> Challenge: ...

    def verify(self, user: UserConfig, tan: str) -> bool: ...

    def parameters(self, method: TanMethod, version: int) -> dict[str, Any]: ...


def _common_parameters(method: TanMethod, process: str = "2") -> dict[str, Any]:
    """Shared part of the DEG "Verfahrensparameter Zwei-Schritt-Verfahren" ([PINTAN] D)."""
    return {
        "Sicherheitsfunktion, kodiert": method.function,
        "TAN-Prozess": process,
        "Technische Identifikation TAN-Verfahren": f"DEMO{method.function}",
        "Name des Zwei-Schritt-Verfahrens": method.name,
        "Text zur Belegung des Rückgabewertes im Zwei-Schritt-Verfahren": "TAN",
        "Maximale Länge des Rückgabewertes im Zwei-Schritt-Verfahren": 2048,
        "Mehrfach-TAN erlaubt": False,
        "TAN Zeit- und Dialogbezug": "1",
        "Auftragsstorno erlaubt": False,
        "SMS-Abbuchungskonto erforderlich": "0",
        "Auftraggeberkonto erforderlich": "0",
        "Challenge-Klasse erforderlich": False,
        "Challenge strukturiert": False,
        "Initialisierungsmodus": "00",
        "Bezeichnung des TAN-Mediums erforderlich": "2" if method.needs_medium else "0",
        "Antwort HHD_UC erforderlich": False,
    }


class TextTan:
    """A TAN the user reads from a text challenge (like smsTAN/pushTAN)."""

    decoupled = False

    def challenge(self, method: TanMethod, user: UserConfig, summary: str, medium: str | None) -> Challenge:
        where = f" auf {medium}" if medium else ""
        return Challenge(f"Demo-TAN{where} für: {summary}. Bitte TAN {user.tan} eingeben.")

    def verify(self, user: UserConfig, tan: str) -> bool:
        return tan == user.tan

    def parameters(self, method: TanMethod, version: int) -> dict[str, Any]:
        values = _common_parameters(method)
        values.update({
            "Maximale Länge des TAN-Eingabewertes im Zwei-Schritt-Verfahren": 20,
            "Erlaubtes Format im Zwei-Schritt-Verfahren": "1",
        })
        if version >= 7:
            values["DK TAN-Verfahren"] = "App"
        return values


class DecoupledApproval:
    """Approval on a second device ([PINTAN] B.4.2.2): no TAN, status queries with TAN-Prozess S."""

    decoupled = True

    def challenge(self, method: TanMethod, user: UserConfig, summary: str, medium: str | None) -> Challenge:
        return Challenge(f"Bitte geben Sie den Auftrag in Ihrer Demo-App frei: {summary}")

    def verify(self, user: UserConfig, tan: str) -> bool:
        return False  # decoupled methods never accept a TAN

    def parameters(self, method: TanMethod, version: int) -> dict[str, Any]:
        values = _common_parameters(method)
        values.update({
            "DK TAN-Verfahren": "Decoupled",
            "Maximale Anzahl Statusabfragen Decoupled": 60,
            "Wartezeit vor erster Statusabfrage": 2,
            "Wartezeit vor nächster Statusabfrage": 2,
            "Manuelle Bestätigung möglich": True,
            "Automatisierte Statusabfragen erlaubt": True,
        })
        return values


PROCEDURES: dict[str, TanProcedure] = {"text": TextTan(), "decoupled": DecoupledApproval()}


def procedure(method: TanMethod) -> TanProcedure:
    return PROCEDURES[method.kind]


@dataclass
class PendingOrder:
    """An order waiting for its TAN or decoupled approval."""

    reference: str
    order_code: str  # segment code of the order, "HKIDN" for login SCA
    method: TanMethod
    challenge: Challenge
    execute: Callable[[Any, int | None], None]  # (reply, reference segment number)
    created: float
    summary: str
    polls: int = 0
    medium: str | None = None
