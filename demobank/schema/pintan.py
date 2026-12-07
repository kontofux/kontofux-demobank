"""PIN/TAN segments: two-step TAN (HKTAN #6/#7), HIPINS, TAN media (HKTAB #5).

Source: [PINTAN] B.5.1 (HKTAN #6), B.5.2 (HKTAN #7, decoupled), B.8.1
(HIPINS), C.3.1.1 (HKTAB #5) and the data dictionary (chapter D).
"""

from __future__ import annotations

from typing import Any

from .common import KTI, KTV, gv_params
from .core import DAT, ID, JN, TIM, C, M, O, an, bin_, code, de, deg, group, num, required_if, segment

_TAN_PROCESS_6 = ("1", "2", "3", "4")
_TAN_PROCESS_7 = ("1", "2", "3", "4", "S")

PARAMETER_CHALLENGE_KLASSE = group(
    "Parameter Challenge-Klasse",
    de("Challenge-Klasse Parameter", an(999), O, count=9),
    ref="PINTAN data dictionary",
)

ANTWORT_HHD_UC = group(
    "Antwort HHD_UC",
    de("ATC", an(5)),
    de("Application Cryptogram AC", bin_(256)),
    de("EF_ID Data", bin_(256)),
    de("CVR", bin_(256)),
    de("Versionsinfo der chipTAN-Applikation", bin_(256)),
    ref="PINTAN data dictionary",
)

GUELTIGKEIT_CHALLENGE = group(
    "Gültigkeitsdatum und -uhrzeit für Challenge",
    de("Datum", DAT),
    de("Uhrzeit", TIM),
    ref="PINTAN data dictionary",
)


def _hktan(version: int, processes: tuple[str, ...], ref: str) -> Any:
    # "Weitere TAN folgt" is M for TAN-Prozess 1, 2 (and S in #7), N for 3, 4.
    continued = ("1", "2", "S") if "S" in processes else ("1", "2")
    reference = ("2", "3", "S") if "S" in processes else ("2", "3")
    return segment(
        "HKTAN", version, "Zwei-Schritt-TAN-Einreichung", ref,
        de("TAN-Prozess", code(1, *processes, exact=True)),
        de("Segmentkennung", an(6), C, when=required_if("TAN-Prozess", "1", otherwise=O),
           note="M: TAN-Prozess=1; M: TAN-Prozess=4 bei starker Authentifizierung; O: sonst"),
        deg("Kontoverbindung international Auftraggeber", KTI, C,
            note="M: TAN-Prozess=1 und 'Auftraggeberkonto erforderlich'=2; N: sonst"),
        de("Auftrags-Hashwert", bin_(256), C, note="M: Auftrags-Hashwertverfahren<>0 und TAN-Prozess=1; N: sonst"),
        de("Auftragsreferenz", an(35), C, when=required_if("TAN-Prozess", *reference, otherwise=O),
           note=f"M: TAN-Prozess={', '.join(reference)}; O: sonst"),
        de("Weitere TAN folgt", JN, C, when=required_if("TAN-Prozess", *continued),
           note=f"M: TAN-Prozess={', '.join(continued)}; N: TAN-Prozess=3, 4"),
        de("Auftrag stornieren", JN, C, note="O: TAN-Prozess=2 und 'Auftragsstorno erlaubt'=J; N: sonst"),
        deg("SMS-Abbuchungskonto", KTI, C, note="M: TAN-Prozess=1, 3, 4 und 'SMS-Abbuchungskonto erforderlich'=2"),
        de("Challenge-Klasse", num(2), C, note="M: TAN-Prozess=1 und 'Challenge-Klasse erforderlich'=J"),
        deg("Parameter Challenge-Klasse", PARAMETER_CHALLENGE_KLASSE, C, note="O: TAN-Prozess=1 und ..."),
        de("Bezeichnung des TAN-Mediums", an(32), C,
           note="M: TAN-Prozess=1, 3, 4 und mehrere aktive TAN-Medien und 'Bezeichnung des TAN-Mediums erforderlich'=2"),
        deg("Antwort HHD_UC", ANTWORT_HHD_UC, C, note="M: TAN-Prozess=2 und 'Antwort HHD_UC erforderlich'=J"),
    )


def _hitan(version: int, processes: tuple[str, ...], ref: str) -> Any:
    return segment(
        "HITAN", version, "Zwei-Schritt-TAN-Einreichung Rückmeldung", ref,
        de("TAN-Prozess", code(1, *processes, exact=True)),
        de("Auftrags-Hashwert", bin_(256), C),
        de("Auftragsreferenz", an(35), C, note="M: TAN-Prozess=2, 3, 4 (, S); 'noref' wenn keine TAN nötig"),
        de("Challenge", an(2048), C, note="M: TAN-Prozess=1, 3, 4; 'nochallenge' wenn keine TAN nötig"),
        de("Challenge HHD_UC", bin_(), O),
        deg("Gültigkeitsdatum und -uhrzeit für Challenge", GUELTIGKEIT_CHALLENGE, O),
        de("Bezeichnung des TAN-Mediums", an(32), C),
        sender="I",
    )


def _verfahrensparameter(version: int) -> Any:
    decoupled_only = version >= 7
    fields = [
        de("Sicherheitsfunktion, kodiert", code(3)),
        de("TAN-Prozess", code(1, "1", "2", exact=True)),
        de("Technische Identifikation TAN-Verfahren", ID),
        de("DK TAN-Verfahren" if decoupled_only else "ZKA TAN-Verfahren", an(32), O),
        de("Version DK TAN-Verfahren" if decoupled_only else "Version ZKA TAN-Verfahren", an(10), O),
        de("Name des Zwei-Schritt-Verfahrens", an(30)),
        de("Maximale Länge des TAN-Eingabewertes im Zwei-Schritt-Verfahren", num(2), C if decoupled_only else M,
           note="N: DK-TAN-Verfahren = Decoupled/DecoupledPush; M: sonst" if decoupled_only else ""),
        de("Erlaubtes Format im Zwei-Schritt-Verfahren", code(1, "1", "2", exact=True), C if decoupled_only else M),
        de("Text zur Belegung des Rückgabewertes im Zwei-Schritt-Verfahren", an(30)),
        de("Maximale Länge des Rückgabewertes im Zwei-Schritt-Verfahren", num(4)),
        de("Mehrfach-TAN erlaubt", JN),
        de("TAN Zeit- und Dialogbezug", code(1, "1", "2", "3", "4", exact=True)),
        de("Auftragsstorno erlaubt", JN),
        de("SMS-Abbuchungskonto erforderlich", code(1, "0", "1", "2", exact=True)),
        de("Auftraggeberkonto erforderlich", code(1, "0", "2", exact=True)),
        de("Challenge-Klasse erforderlich", JN),
        de("Challenge strukturiert", JN),
        de("Initialisierungsmodus", code(2, "00", "01", "02", exact=True)),
        de("Bezeichnung des TAN-Mediums erforderlich", code(1, "0", "1", "2", exact=True)),
        de("Antwort HHD_UC erforderlich", JN),
        de("Anzahl unterstützter aktiver TAN-Medien", num(1), O),
    ]
    if decoupled_only:
        fields += [
            de("Maximale Anzahl Statusabfragen Decoupled", num(3), C, note="M: Decoupled; N: sonst"),
            de("Wartezeit vor erster Statusabfrage", num(3), C, note="M: Decoupled; N: sonst"),
            de("Wartezeit vor nächster Statusabfrage", num(3), C, note="M: Decoupled; N: sonst"),
            de("Manuelle Bestätigung möglich", JN, C, note="O: Decoupled; N: sonst"),
            de("Automatisierte Statusabfragen erlaubt", JN, C, note="O: Decoupled; N: sonst"),
        ]
    return group(
        "Verfahrensparameter Zwei-Schritt-Verfahren", *fields,
        ref=f"PINTAN data dictionary, Elementversion #{version}",
    )


def _parameter_zwei_schritt(version: int) -> Any:
    return group(
        "Parameter Zwei-Schritt-TAN-Einreichung",
        de("Einschritt-Verfahren erlaubt", JN),
        de("Mehr als ein TAN-pflichtiger Auftrag pro Nachricht erlaubt", JN),
        de("Auftrags-Hashwertverfahren", code(1, "0", "1", "2", exact=True)),
        deg("Verfahrensparameter Zwei-Schritt-Verfahren", _verfahrensparameter(version), M, count=98),
        ref=f"PINTAN data dictionary, Elementversion #{version}",
    )


HKTAN6 = _hktan(6, _TAN_PROCESS_6, "PINTAN B.5.1")
HITAN6 = _hitan(6, _TAN_PROCESS_6, "PINTAN B.5.1")
HITANS6 = gv_params("HITANS", 6, "Zwei-Schritt-TAN-Einreichung, Parameter", "PINTAN B.5.1", _parameter_zwei_schritt(6))
HKTAN7 = _hktan(7, _TAN_PROCESS_7, "PINTAN B.5.2")
HITAN7 = _hitan(7, _TAN_PROCESS_7, "PINTAN B.5.2")
HITANS7 = gv_params("HITANS", 7, "Zwei-Schritt-TAN-Einreichung, Parameter", "PINTAN B.5.2", _parameter_zwei_schritt(7))

GV_PIN_TAN = group(
    "Geschäftsvorfallspezifische PIN/TAN-Informationen",
    de("Segmentkennung", an(6)),
    de("TAN erforderlich", JN),
    ref="PINTAN data dictionary",
)

HIPINS1 = gv_params(
    "HIPINS", 1, "PIN/TAN-spezifische Informationen", "PINTAN B.8.1",
    group(
        "Parameter PIN/TAN-spezifische Informationen",
        de("Minimale PIN-Länge", num(2), O),
        de("Maximale PIN-Länge", num(2), O),
        de("Maximale TAN-Länge", num(2), O),
        de("Text zur Belegung der Benutzerkennung", an(30), O),
        de("Text zur Belegung der Kunden-ID", an(30), O),
        deg("Geschäftsvorfallspezifische PIN/TAN-Informationen", GV_PIN_TAN, O, count=999),
        ref="PINTAN B.8.1",
    ),
)

HKTAB5 = segment(
    "HKTAB", 5, "TAN-Generator/Liste anzeigen Bestand", "PINTAN C.3.1.1",
    de("TAN-Medium-Art", code(1, "0", "1", "2", exact=True)),
    de("TAN-Medium-Klasse", code(1, "A", "L", "G", "M", "S", "B", exact=True)),
)

TAN_MEDIUM_LISTE5 = group(
    "TAN-Medium-Liste",
    de("TAN-Medium-Klasse", code(1, "A", "G", "L", "M", "S", "B", exact=True)),
    de("Status", code(1, "1", "2", "3", "4", exact=True)),
    de("Sicherheitsfunktion, kodiert", num(3), C, when=required_if("TAN-Medium-Klasse", "B")),
    de("Kartennummer", ID, C, when=required_if("TAN-Medium-Klasse", "G")),
    de("Kartenfolgenummer", ID, C, when=required_if("TAN-Medium-Klasse", "G")),
    de("Kartenart", num(2), C),
    deg("Kontoverbindung Auftraggeber", KTV, C),
    de("gültig ab", DAT, C),
    de("gültig bis", DAT, C),
    de("TAN-Listennummer", an(20), C, when=required_if("TAN-Medium-Klasse", "L")),
    de("Bezeichnung des TAN-Mediums", an(32), C, when=required_if("TAN-Medium-Klasse", "M", otherwise=O)),
    de("Mobiltelefonnummer verschleiert", an(35), C),
    de("Mobiltelefonnummer", an(35), C),
    deg("SMS-Abbuchungskonto", KTI, C),
    de("Anzahl freie TANs", num(3), O),
    de("Letzte Benutzung", DAT, O),
    de("Freigeschaltet am", DAT, O),
    ref="PINTAN data dictionary 'TAN-Medium-Liste', Elementversion #5",
)

HITAB5 = segment(
    "HITAB", 5, "TAN-Generator/Liste anzeigen Bestand Rückmeldung", "PINTAN C.3.1.1",
    de("TAN-Einsatzoption", code(1, "0", "1", "2", exact=True)),
    deg("TAN-Medium-Liste", TAN_MEDIUM_LISTE5, O, count=99),
    sender="I",
)

HITABS5 = gv_params("HITABS", 5, "TAN-Generator/Liste anzeigen Bestand Parameter", "PINTAN C.3.1.1")

SEGMENTS = (HKTAN6, HITAN6, HITANS6, HKTAN7, HITAN7, HITANS7, HIPINS1, HKTAB5, HITAB5, HITABS5)

