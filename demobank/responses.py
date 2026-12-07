"""Return codes and the reply under construction.

Default texts follow the examples in [Codes] B and [PINTAN] B.6 / [VOP]
C.10.7. The return text is ``an..80`` ([Formals] data dictionary
"Rückmeldungstext"); for rejections it ends with a pointer to the trace
entry that explains the violated rule in full.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .rules import Finding, Severity
from .schema.core import SegmentDef

TEXTS: dict[str, str] = {
    "0010": "Nachricht entgegengenommen",
    "0020": "Auftrag ausgeführt",
    "0025": "Keine Namensabweichung",
    "0030": "Auftrag empfangen - Sicherheitsfreigabe erforderlich",
    "0100": "Dialog beendet",
    "0900": "Sicherheitsfreigabe gültig",
    "3040": "Es liegen weitere Informationen vor",
    "3045": "SEPA-Instant Payment Statusabfrage HKIPS veranlassen",
    "3060": "Bitte beachten Sie die enthaltenen Warnungen/Hinweise",
    "3076": "Keine starke Authentifizierung erforderlich",
    "3078": "Unregistriertes FinTS-Produkt",
    "3079": "Bitte an SW-Hersteller wenden",
    "3090": "Ergebnis Namensabgleich prüfen",
    "3091": "VOP-Ausführungsauftrag nicht benötigt",
    "3093": "Namensabgleich ist noch in Bearbeitung",
    "3094": "Namensabgleich ist komplett",
    "3910": "TAN wurde nicht verbraucht",
    "3945": "Freigabe kann nicht erteilt werden",
    "3920": "Zugelassene Zwei-Schritt-Verfahren für den Benutzer",
    "3955": "Sicherheitsfreigabe erfolgt über anderen Kanal",
    "3956": "Starke Kundenauthentifizierung noch ausstehend",
    "9010": "Verarbeitung nicht möglich",
    "9050": "Die Nachricht enthält Fehler",
    "9075": "Dialog abgebrochen - starke Authentifizierung erforderlich",
    "9076": "Namensabgleich erforderlich",
    "9078": "Dialog abgebrochen - FinTS-Produkt nicht registriert",
    "9110": "Unbekannter Aufbau",
    "9120": "Nicht erwartet",
    "9130": "Inhalt syntaktisch ungültig",
    "9140": "Inhalt zu lang",
    "9145": "Inhalt zu kurz",
    "9150": "Belegung nicht erlaubt",
    "9160": "Fehlt",
    "9170": "Tritt zu oft auf",
    "9180": "Wird nicht mehr akzeptiert",
    "9185": "HBCI-/FinTS-Version wird nicht unterstützt",
    "9210": "Auftrag abgelehnt",
    "9250": "Namensabgleich nicht möglich",
    "9340": "Signatur fehlerhaft",
    "9380": "Benutzer hat keine Auftragsberechtigung",
    "9391": "Neue Kundensystem-ID holen",
    "9800": "Dialog abgebrochen",
    "9930": "Ihre PIN ist gesperrt",
    "9931": "Sperrung des Kontos nach %1 Fehlversuchen",
    "9941": "TAN ungültig",
    "9942": "PIN ungültig",
    "9943": "TAN bereits verbraucht",
    "9951": "Zeitüberschreitung im Zwei-Schritt-Verfahren - TAN ungültig",
    "9953": "Nur ein TAN-pflichtiger Auftrag pro Nachricht erlaubt",
    "9955": "Ein-Schritt-TAN-Verfahren nicht zugelassen",
}

MAX_TEXT = 80


@dataclass(frozen=True)
class Code:
    """One Rückmeldung ([Formals] data dictionary)."""

    code: str
    text: str
    element: str = ""  # Bezugsdatenelement (HIRMS only)
    params: tuple[str, ...] = ()
    finding: Finding | None = None

    @property
    def is_error(self) -> bool:
        return self.code.startswith("9")

    @property
    def is_warning(self) -> bool:
        return self.code.startswith("3")


def ok(code: str, text: str | None = None, params: tuple[str, ...] = ()) -> Code:
    return Code(code, text or TEXTS[code], params=params)


def from_finding(finding: Finding, pointer: str) -> Code:
    """The code a rule prescribes, with a short text that points into the trace."""
    base = TEXTS.get(finding.rule.code, finding.rule.summary)
    suffix = f" ({finding.rule.id}, {pointer})" if pointer else f" ({finding.rule.id})"
    text = base[: MAX_TEXT - len(suffix)] + suffix
    return Code(finding.rule.code, text[:MAX_TEXT], finding.element, finding.params, finding)


@dataclass
class DataSegment:
    definition: SegmentDef
    values: dict[str, Any]
    reference: int | None  # Bezugssegment: the customer segment it answers


@dataclass
class Reply:
    """What the bank will answer; built up while a message is processed."""

    message_codes: list[Code] = field(default_factory=list)
    segment_codes: dict[int, list[Code]] = field(default_factory=dict)
    data: list[DataSegment] = field(default_factory=list)
    ends_dialog: bool = False

    def add(self, segment: int | None, *codes: Code) -> None:
        if segment is None:
            self.message_codes.extend(codes)
        else:
            self.segment_codes.setdefault(segment, []).extend(codes)

    def data_segment(self, definition: SegmentDef, values: dict[str, Any], reference: int | None) -> None:
        self.data.append(DataSegment(definition, values, reference))

    @property
    def all_codes(self) -> list[Code]:
        return self.message_codes + [c for codes in self.segment_codes.values() for c in codes]

    def has_errors(self) -> bool:
        return any(c.is_error for c in self.all_codes)

    def summary_codes(self) -> list[Code]:
        """HIRMG: explicit message codes, else a summary of the segment codes ([Formals] B.7.2)."""
        if self.message_codes:
            return self.message_codes
        if any(c.is_error for c in self.all_codes):
            return [ok("9050")]
        codes = [ok("0010")]
        if any(c.is_warning for c in self.all_codes):
            codes.append(ok("3060"))
        return codes


def findings_to_codes(findings: list[Finding], pointer: str) -> list[Code]:
    return [from_finding(f, pointer) for f in findings if f.severity is Severity.ERROR]
