"""Bank parameter data (BPD, [Formals] D) and user parameter data (UPD, [Formals] E).

Both are generated from the configuration and the segment registry, so they
always describe exactly what the server accepts.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from .config import BankConfig, UserConfig
from .handlers import TRANSACTIONS
from .ledger import Ledger
from .responses import DataSegment
from .sca import procedure
from .schema import Registry
from .vop import VOP_SUBJECTS, pain002_descriptor

KIK_COUNTRY = "280"
LANGUAGE_GERMAN = "1"
PIN_TAN_SEGMENTS = ("HKTAN",)  # HKTAN is listed in BPD/UPD/HIPINS like a GV ([PINTAN] B.5)


def param_code(code: str) -> str:
    return f"HI{code[2:]}S"


def kik(bank: BankConfig) -> dict[str, str]:
    return {"Länderkennzeichen": KIK_COUNTRY, "Kreditinstitutscode": bank.bank_code}


def _vop_parameters(bank: BankConfig, offered: dict[str, tuple[int, ...]]) -> dict[str, Any]:
    return {
        "Maximale Anzahl CreditTransferTransactionInformation Opt-In": 1,
        "Aufklärungstext strukturiert": False,
        "Art der Lieferung Payment Status Report": "V",
        "Sammelzahlungen mit einem Auftrag erlaubt": False,
        "Eingabe Anzahl Einträge erlaubt": False,
        "Unterstützte Payment Status Report Datenformate": pain002_descriptor(),
        "VOP-pflichtiger Zahlungsverkehrsauftrag": [c for c in VOP_SUBJECTS if c in offered],
    }


def bpd(bank: BankConfig, offered: dict[str, tuple[int, ...]], registry: Registry, url: str, max_bytes: int, timeout_s: int, reference: int | None) -> list[DataSegment]:
    def seg(code: str, version: int, values: dict[str, Any]) -> DataSegment:
        definition = registry.find(code, version)
        assert definition is not None, f"{code}:{version}"
        return DataSegment(definition, values, reference)

    business = [c for c in offered if c not in PIN_TAN_SEGMENTS]
    segments = [
        seg("HIBPA", 3, {
            "BPD-Version": bank.bpd_version,
            "Kreditinstitutskennung": kik(bank),
            "Kreditinstitutsbezeichnung": bank.name,
            "Anzahl Geschäftsvorfallsarten": 9,
            "Unterstützte Sprachen": {"Unterstützte Sprache": [LANGUAGE_GERMAN]},
            "Unterstützte HBCI-Versionen": {"Unterstützte HBCI-Version": ["300"]},
            "Maximale Nachrichtengröße": max(1, max_bytes // 1024),
            "Minimaler Timeout-Wert": 1,
            "Maximaler Timeout-Wert": timeout_s,
        }),
        seg("HIKOM", 4, {
            "Kreditinstitutskennung": kik(bank),
            "Standardsprache": LANGUAGE_GERMAN,
            # Kommunikationsdienst 3 = https; "Filterfunktion" is N for it ([Formals] data dictionary).
            "Kommunikationsparameter": [{"Kommunikationsdienst": 3, "Kommunikationsadresse": url}],
        }),
        seg("HISHV", 3, {
            "Mischung zulässig": False,
            "Unterstützte Sicherheitsverfahren": [{"Sicherheitsverfahren, Code": "PIN", "Version des Sicherheitsverfahrens": ["1", "2"]}],
        }),
    ]
    for version in offered.get("HKTAN", ()):
        segments.append(seg("HITANS", version, _gv_header() | {"Parameter Zwei-Schritt-TAN-Einreichung": _two_step(bank, version)}))
    segments.append(seg("HIPINS", 1, _gv_header() | {
        "Parameter PIN/TAN-spezifische Informationen": {
            "Minimale PIN-Länge": 4,
            "Maximale PIN-Länge": 20,
            "Maximale TAN-Länge": 20,
            "Text zur Belegung der Benutzerkennung": "Anmeldename",
            "Text zur Belegung der Kunden-ID": "Kunden-ID",
            "Geschäftsvorfallspezifische PIN/TAN-Informationen": [
                {"Segmentkennung": code, "TAN erforderlich": bank.tan_required.get(code, False)}
                for code in ["HKTAN", *business]
            ],
        }
    }))
    for code in business:
        for version in offered[code]:
            parameter = _parameters(bank, code, version, offered)
            definition = registry.find(param_code(code), version)
            assert definition is not None, f"{param_code(code)}:{version}"
            values = _gv_header()
            group_field = definition.fields[3].name if len(definition.fields) > 3 else None
            if group_field is not None and parameter is not None:
                values[group_field] = parameter
            segments.append(DataSegment(definition, values, reference))
    return segments


def _parameters(bank: BankConfig, code: str, version: int, offered: dict[str, tuple[int, ...]]) -> dict[str, Any] | None:
    if code == "HKVPP":
        return _vop_parameters(bank, offered)
    if code == "HKVPA":
        return None
    builder: Callable[[BankConfig, int], dict[str, Any] | None] = TRANSACTIONS[code].parameters
    return builder(bank, version)


def _gv_header() -> dict[str, Any]:
    return {"Maximale Anzahl Aufträge": 1, "Anzahl Signaturen mindestens": "1", "Sicherheitsklasse": "1"}


def _two_step(bank: BankConfig, version: int) -> dict[str, Any]:
    methods = [procedure(m).parameters(m, version) for m in bank.tan_methods if version >= 7 or not m.decoupled]
    return {
        "Einschritt-Verfahren erlaubt": True,
        "Mehr als ein TAN-pflichtiger Auftrag pro Nachricht erlaubt": False,
        "Auftrags-Hashwertverfahren": "0",
        "Verfahrensparameter Zwei-Schritt-Verfahren": [_for_version(m, version) for m in methods],
    }


def _for_version(values: dict[str, Any], version: int) -> dict[str, Any]:
    if version >= 7:
        return values
    renamed = {k: v for k, v in values.items() if k not in ("DK TAN-Verfahren",)}
    if "DK TAN-Verfahren" in values:
        renamed["ZKA TAN-Verfahren"] = values["DK TAN-Verfahren"]
    return renamed


def upd(bank: BankConfig, user: UserConfig, ledger: Ledger, offered: dict[str, tuple[int, ...]], registry: Registry, reference: int | None) -> list[DataSegment]:
    hiupa = registry.find("HIUPA", 4)
    hiupd = registry.find("HIUPD", 6)
    assert hiupa is not None and hiupd is not None
    allowed = [{"Geschäftsvorfall": code, "Anzahl benötigter Signaturen": 1} for code in offered]
    segments = [DataSegment(hiupa, {
        "Benutzerkennung": user.login,
        "UPD-Version": bank.upd_version,
        "UPD-Verwendung": "0",  # GVs not listed are blocked ([Formals] E.2)
        "Benutzername": user.name[:35],
    }, reference)]
    for account in ledger.of_user(user):
        segments.append(DataSegment(hiupd, {
            "Kontoverbindung": {
                "Konto-/Depotnummer": account.config.number,
                "Kreditinstitutskennung": kik(bank),
            },
            "IBAN": account.iban,
            "Kunden-ID": user.customer_id,
            "Kontoart": account.config.account_type,
            "Kontowährung": account.config.currency,
            "Name des Kontoinhabers 1": user.name[:27],
            "Kontoproduktbezeichnung": account.config.name[:30],
            "Erlaubte Geschäftsvorfälle": allowed,
        }, reference))
    return segments
