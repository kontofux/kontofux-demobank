"""Business-transaction segments ("Geschäftsvorfälle").

Transcribed from the format tables of [Messages] chapter C (data elements
from its data dictionary, chapter D) and, for Verification of Payee, from
[VOP] C.10.7 and its data dictionary. Element names are the spec's own
(German, de-hyphenated); handlers read values by these names.

Conventions (see core.py): a ``C`` element whose condition depends only on
other elements of the same segment/group gets a ``when``; a condition that
depends on BPD values or business context keeps the spec's text in ``note``
and is treated like ``O``.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping

from .common import BTG, KTI, KTV, KTZ, SDO, TSP, gv_params
from .core import (
    CUR,
    DAT,
    JN,
    VDAT,
    C,
    Condition,
    Field,
    M,
    N,
    O,
    SegmentDef,
    Status,
    Value,
    an,
    bin_,
    code,
    de,
    deg,
    dig,
    group,
    lookup,
    num,
    segment,
)

# The spec's "n" (no fixed maximum). The two lists using it are bounded in
# practice: camt messages are one per booking day (the storage period has at
# most 4 digits of days), segment codes by the number of transactions.
UNBOUNDED = 9999

# --------------------------------------------------------------------------
# Conditions on the presence of sibling elements
# --------------------------------------------------------------------------


def _filled(scope: Mapping[str, Value], name: str) -> bool:
    return lookup(scope, name) not in (None, [])


def _when(test: Callable[[Mapping[str, Value]], bool], then: Status, otherwise: Status = N) -> Condition:
    def condition(scope: Mapping[str, Value]) -> Status:
        return then if test(scope) else otherwise

    return condition


def _required_if_filled(name: str) -> Condition:
    """``M`` if ``name`` is present, ``N`` otherwise."""
    return _when(lambda scope: _filled(scope, name), M)


def _required_if_empty(name: str) -> Condition:
    """``M`` if ``name`` is absent, ``N`` otherwise."""
    return _when(lambda scope: not _filled(scope, name), M)


def _allowed_if_filled(name: str) -> Condition:
    """``O`` if ``name`` is present, ``N`` otherwise."""
    return _when(lambda scope: _filled(scope, name), O)


def _allowed_if_empty(name: str) -> Condition:
    """``O`` if ``name`` is absent, ``N`` otherwise."""
    return _when(lambda scope: not _filled(scope, name), O)


# --------------------------------------------------------------------------
# Recurring elements of the business-transaction tables
# --------------------------------------------------------------------------

_BPD_ANZAHL = "O: „Eingabe Anzahl Einträge erlaubt“ (BPD) = „J“, N: sonst"
_AUFSETZPUNKT = "M: vom Institut wurde ein Aufsetzpunkt rückgemeldet, N: sonst"
_SENDEN_AUFTRAGSDATEN = "M: „Senden der Auftragsdaten erforderlich“ (BPD) = „J“, O: sonst"


def _kti() -> Field:
    return deg("Kontoverbindung international", KTI)


def _alle_konten() -> Field:
    return de("Alle Konten", JN)


def _max_eintraege() -> Field:
    return de("Maximale Anzahl Einträge", num(4), C, note=f">0; {_BPD_ANZAHL}")


def _aufsetzpunkt() -> Field:
    return de("Aufsetzpunkt", an(35), C, note=_AUFSETZPUNKT)


def _sepa_descriptor(status: Status = M, note: str = "") -> Field:
    return de("SEPA Descriptor", an(256), status, note=note)


def _sepa_pain(status: Status = M, note: str = "") -> Field:
    return de("SEPA pain message", bin_(), status, note=note)


def _auftragsidentifikation(status: Status = M, note: str = "") -> Field:
    return de("Auftragsidentifikation", an(99), status, note=note)


_AUFTRAGSID_ERTEILT = "M: vom Institut wurde Auftragsidentifikation erteilt, N: sonst"

# [Messages] D "Unterstützte SEPA pain messages", version 1
UNTERSTUETZTE_SEPA_PAIN_MESSAGES = group(
    "Unterstützte SEPA pain messages",
    de("SEPA Descriptor", an(256), M, count=99),
    ref="Messages D 'Unterstützte SEPA pain messages'",
)

# [Messages] D "Unterstützte camt-messages", version 1
UNTERSTUETZTE_CAMT_MESSAGES = group(
    "Unterstützte camt-messages",
    de("camt-Descriptor", an(256), M, count=99),
    ref="Messages D 'Unterstützte camt-messages'",
)

# [Messages] D "Gebuchte camt-Umsätze", version 1
GEBUCHTE_CAMT_UMSAETZE = group(
    "Gebuchte camt-Umsätze",
    de("camt-Umsätze gebucht", bin_(), M, count=UNBOUNDED, note="je Buchungstag genau eine camt.052 message"),
    ref="Messages D 'Gebuchte camt-Umsätze'",
)

# [Messages] D "Dauerauftragdetails", version 3
DAUERAUFTRAGDETAILS = group(
    "Dauerauftragdetails",
    de("Erstmals ausführen am", VDAT),
    de("Zeiteinheit", code(1, "M", "W", exact=True)),
    de("Turnus", num(2), note=">0"),
    de("Ausführungstag", num(2), note=">0"),
    de("Letztmals ausführen am", VDAT, O),
    ref="Messages D 'Dauerauftragdetails'",
)

# [Messages] D "Aussetzung", version 3
AUSSETZUNG = group(
    "Aussetzung",
    de("Aussetzung jährlich wiederkehrend", JN),
    de("Aussetzen von", DAT, O),
    de(
        "Aussetzen bis",
        DAT,
        C,
        when=_required_if_empty("Anzahl Aussetzungen"),
        note="M: „Anzahl Aussetzungen“ leer, N: sonst",
    ),
    de(
        "Anzahl Aussetzungen",
        num(2),
        C,
        when=_required_if_empty("Aussetzen bis"),
        note="M: „Aussetzen bis“ leer, N: sonst",
    ),
    deg("Abweichender Betrag", BTG, C, note="O: „Abweichender Betrag erlaubt“ (BPD) = „J“, N: sonst"),
    ref="Messages D 'Aussetzung'",
)



# [Messages] D "SEPA-C-Code" versions 1 and 2, "Status SEPA-Auftrag" versions 1
# and 2: format code, length 1; the allowed values are those of the table row.
def _sepa_c_code(*values: str) -> Field:
    return de("SEPA-C-Code", code(1, *values, exact=True), O)


def _status_sepa_auftrag(*values: str) -> Field:
    return de("Status SEPA-Auftrag", code(1, *values, exact=True), O)


_STATUS_V2 = tuple(str(i) for i in range(1, 10))

# --------------------------------------------------------------------------
# SEPA-Kontoverbindung anfordern ([Messages] C.10.1)
# --------------------------------------------------------------------------

_PARAM_SPA_1 = group(
    "Parameter SEPA-Kontoverbindung anfordern",
    de("Einzelkontenabruf erlaubt", JN),
    de("Nationale Kontoverbindung erlaubt", JN),
    de("Strukturierter Verwendungszweck erlaubt", JN),
    de("Unterstützte SEPA-Datenformate", an(256), O, count=99),
    ref="Messages D 'Parameter SEPA-Kontoverbindung anfordern' v1",
)

_PARAM_SPA_2 = group(
    "Parameter SEPA-Kontoverbindung anfordern",
    de("Einzelkontenabruf erlaubt", JN),
    de("Nationale Kontoverbindung erlaubt", JN),
    de("Strukturierter Verwendungszweck erlaubt", JN),
    de("Eingabe Anzahl Einträge erlaubt", JN),
    de("Unterstützte SEPA-Datenformate", an(256), O, count=99),
    ref="Messages D 'Parameter SEPA-Kontoverbindung anfordern' v2",
)

_PARAM_SPA_3 = group(
    "Parameter SEPA-Kontoverbindung anfordern",
    de("Einzelkontenabruf erlaubt", JN),
    de("Nationale Kontoverbindung erlaubt", JN),
    de("Strukturierter Verwendungszweck erlaubt", JN),
    de("Eingabe Anzahl Einträge erlaubt", JN),
    de("Anzahl reservierter Verwendungszweckstellen", num(2)),
    de("Unterstützte SEPA-Datenformate", an(256), O, count=99),
    ref="Messages D 'Parameter SEPA-Kontoverbindung anfordern' v3",
)


def _hispa(version: int, ref: str) -> SegmentDef:
    # The spec prints "Version: 1" for HISPA in all three chapters, with
    # "Anzahl: 1/2/3" -- version and count are evidently swapped. The layout
    # is identical in all three; each answers the HKSPA of the same version.
    return segment(
        "HISPA", version, "SEPA-Kontoverbindung rückmelden", ref,
        deg("SEPA-Kontoverbindung", KTZ, O, count=999),
        sender="I",
    )


_SPA = (
    segment(
        "HKSPA", 1, "SEPA-Kontoverbindung anfordern", "Messages C.10.1.3",
        deg("Kontoverbindung", KTV, O, count=999),
    ),
    _hispa(1, "Messages C.10.1.3"),
    gv_params("HISPAS", 1, "SEPA-Kontoverbindung anfordern, Parameter", "Messages C.10.1.3", _PARAM_SPA_1),
    segment(
        "HKSPA", 2, "SEPA-Kontoverbindung anfordern", "Messages C.10.1.4",
        deg("Kontoverbindung", KTV, O, count=999),
        _max_eintraege(),
        _aufsetzpunkt(),
    ),
    _hispa(2, "Messages C.10.1.4"),
    gv_params("HISPAS", 2, "SEPA-Kontoverbindung anfordern, Parameter", "Messages C.10.1.4", _PARAM_SPA_2),
    segment(
        "HKSPA", 3, "SEPA-Kontoverbindung anfordern", "Messages C.10.1.5",
        deg("Kontoverbindung", KTV, O, count=999),
        _max_eintraege(),
        _aufsetzpunkt(),
    ),
    _hispa(3, "Messages C.10.1.5"),
    gv_params("HISPAS", 3, "SEPA-Kontoverbindung anfordern, Parameter", "Messages C.10.1.5", _PARAM_SPA_3),
)

# --------------------------------------------------------------------------
# Saldenabfrage ([Messages] C.2.1.2)
# --------------------------------------------------------------------------


def _hksal(version: int, ref: str) -> SegmentDef:
    return segment("HKSAL", version, "Saldenabfrage", ref, _kti(), _alle_konten(), _max_eintraege(), _aufsetzpunkt())


_HISAL_7_FIELDS = (
    _kti(),
    de("Kontoproduktbezeichnung", an(30)),
    de("Kontowährung", CUR),
    deg("Gebuchter Saldo", SDO),
    deg("Saldo der vorgemerkten Umsätze", SDO, O),
    deg("Kreditlinie", BTG, O),
    deg("Verfügbarer Betrag", BTG, O),
    deg("Bereits verfügter Betrag", BTG, O),
    deg("Überziehung", BTG, O, note="nur belegen, wenn der verfügbare Betrag Null ist"),
    deg("Buchungszeitpunkt", TSP, O),
    de("Fälligkeit", DAT, C, note="O: bei Kreditkartenkonten, N: sonst"),
)

_PARAM_SAL = group(
    "Parameter Saldenabfrage",
    de("Eingabe Anzahl Einträge erlaubt", JN),
    ref="Messages D 'Parameter Saldenabfrage' v1",
)

_SAL = (
    _hksal(7, "Messages C.2.1.2.2"),
    segment("HISAL", 7, "Saldenrückmeldung", "Messages C.2.1.2.2", *_HISAL_7_FIELDS, sender="I"),
    gv_params("HISALS", 7, "Saldenabfrage Parameter", "Messages C.2.1.2.2"),
    _hksal(8, "Messages C.2.1.2.3"),
    segment(
        "HISAL", 8, "Saldenrückmeldung", "Messages C.2.1.2.3",
        *_HISAL_7_FIELDS,
        deg("Ab Monatswechsel pfändbar", BTG, O),
        sender="I",
    ),
    gv_params("HISALS", 8, "Saldenabfrage Parameter", "Messages C.2.1.2.3", _PARAM_SAL),
)

# --------------------------------------------------------------------------
# Kontoumsätze/Zeitraum, MT 940 ([Messages] C.2.1.1.1.2)
# --------------------------------------------------------------------------

_PARAM_KAZ = group(
    "Parameter Kontoumsätze/Zeitraum",
    de("Speicherzeitraum", num(4), note=">0"),
    de("Eingabe Anzahl Einträge erlaubt", JN),
    de("Alle Konten erlaubt", JN),
    ref="Messages D 'Parameter Kontoumsätze/Zeitraum' v2",
)

_KAZ = (
    segment(
        "HKKAZ", 7, "Kontoumsätze anfordern/Zeitraum", "Messages C.2.1.1.1.2",
        _kti(),
        _alle_konten(),
        de("Von Datum", DAT, O),
        de("Bis Datum", DAT, O),
        _max_eintraege(),
        _aufsetzpunkt(),
    ),
    segment(
        "HIKAZ", 7, "Kontoumsätze rückmelden/Zeitraum", "Messages C.2.1.1.1.2",
        de("Gebuchte Umsätze", bin_(), note="MT 940 (SRG 2001)"),
        de("Nicht gebuchte Umsätze", bin_(), O, note="MT 942 (SRG 2001)"),
        sender="I",
    ),
    gv_params("HIKAZS", 7, "Kontoumsätze/Zeitraum Parameter", "Messages C.2.1.1.1.2", _PARAM_KAZ),
)

# --------------------------------------------------------------------------
# Kontoumsätze/Zeitraum camt ([Messages] C.2.3.1.1.1)
# --------------------------------------------------------------------------

_PARAM_CAZ = group(
    "Parameter Kontoumsätze/Zeitraum camt",
    de("Speicherzeitraum", num(4), note=">0"),
    de("Eingabe Anzahl Einträge erlaubt", JN),
    de("Alle Konten erlaubt", JN),
    de("Unterstützte camt-Datenformate", an(256), M, count=99),
    ref="Messages D 'Parameter Kontoumsätze/Zeitraum camt' v1",
)

_CAZ = (
    segment(
        "HKCAZ", 1, "Kontoumsätze anfordern/Zeitraum camt", "Messages C.2.3.1.1.1",
        _kti(),
        deg("Unterstützte camt-messages", UNTERSTUETZTE_CAMT_MESSAGES, note="gemäß BPD zugelassene Formate"),
        _alle_konten(),
        de("Von Datum", DAT, O),
        de("Bis Datum", DAT, O),
        _max_eintraege(),
        _aufsetzpunkt(),
    ),
    segment(
        "HICAZ", 1, "Kontoumsätze rückmelden/Zeitraum camt", "Messages C.2.3.1.1.1",
        _kti(),
        de("camt-Descriptor", an(256)),
        deg("Gebuchte camt-Umsätze", GEBUCHTE_CAMT_UMSAETZE),
        de("Nicht gebuchte camt-Umsätze", bin_(), O),
        sender="I",
    ),
    gv_params("HICAZS", 1, "Kontoumsätze/Zeitraum camt Parameter", "Messages C.2.3.1.1.1", _PARAM_CAZ),
)

# --------------------------------------------------------------------------
# SEPA-Einzelüberweisung ([Messages] C.10.2.1); no bank data segment
# --------------------------------------------------------------------------

_CCS = (
    segment(
        "HKCCS", 1, "SEPA Einzelüberweisung", "Messages C.10.2.1",
        _kti(),
        _sepa_descriptor(),
        _sepa_pain(note="RequestedExecutionDate = 1999-01-01"),
    ),
    gv_params("HICCSS", 1, "SEPA Einzelüberweisung Parameter", "Messages C.10.2.1"),
)

# --------------------------------------------------------------------------
# SEPA-Instant Payment Zahlung und Status ([Messages] C.10.2.9)
# --------------------------------------------------------------------------

_PARAM_IPZ_1 = group(
    "Parameter SEPA-Instant Payment Zahlung",
    de("Zulässige Purpose codes", an(4096), O),
    de("Unterstützte SEPA-Datenformate", an(256), O, count=9),
    ref="Messages D 'Parameter SEPA-Instant Payment Zahlung' v1",
)

_PARAM_IPZ_2 = group(
    "Parameter SEPA-Instant Payment Zahlung",
    de("Umwandlung nach SEPA-Überweisung zulässig erlaubt", JN),
    de("Zulässige Purpose codes", an(4096), O),
    de("Unterstützte SEPA-Datenformate", an(256), O, count=9),
    ref="Messages D 'Parameter SEPA-Instant Payment Zahlung' v2",
)

_PARAM_IPS = group(
    "Parameter SEPA-Instant Payment Status",
    de("Mindestwartezeit", num(2)),
    de("Unterstützte SEPA-Datenformate", an(256), O, count=9),
    ref="Messages D 'Parameter SEPA-Instant Payment Status' v1",
)

_IPZ = (
    segment(
        "HKIPZ", 1, "SEPA-Instant Payment Zahlung", "Messages C.10.2.9.1.1",
        _kti(),
        _sepa_descriptor(),
        _sepa_pain(note="RequestedExecutionDate = 1999-01-01"),
    ),
    segment(
        "HIIPZ", 1, "SEPA-Instant Payment Zahlung rückmelden", "Messages C.10.2.9.1.1",
        _auftragsidentifikation(),
        _sepa_c_code("1", "2", "3", "4"),
        _status_sepa_auftrag(*_STATUS_V2),
        sender="I",
    ),
    gv_params("HIIPZS", 1, "SEPA-Instant Payment Zahlung Parameter", "Messages C.10.2.9.1.1", _PARAM_IPZ_1),
    segment(
        "HKIPZ", 2, "SEPA-Instant Payment Zahlung", "Messages C.10.2.9.1.2",
        _kti(),
        _sepa_descriptor(),
        _sepa_pain(note="RequestedExecutionDate = 1999-01-01"),
        de(
            "Umwandlung nach SEPA-Überweisung zulässig",
            JN,
            C,
            note="M: „Umwandlung nach SEPA-Überweisung zulässig erlaubt“ (BPD) = „J“, N: sonst",
        ),
    ),
    segment(
        "HIIPZ", 2, "SEPA-Instant Payment Zahlung rückmelden", "Messages C.10.2.9.1.2",
        _auftragsidentifikation(),
        _sepa_c_code("3", "4"),
        _status_sepa_auftrag(*_STATUS_V2),
        sender="I",
    ),
    gv_params("HIIPZS", 2, "SEPA-Instant Payment Zahlung Parameter", "Messages C.10.2.9.1.2", _PARAM_IPZ_2),
    segment(
        "HKIPS", 1, "SEPA-Instant Payment Status anfordern", "Messages C.10.2.9.2",
        _kti(),
        deg("Unterstützte SEPA pain messages", UNTERSTUETZTE_SEPA_PAIN_MESSAGES),
        _auftragsidentifikation(),
    ),
    segment(
        "HIIPS", 1, "SEPA-Instant Payment Status rückmelden", "Messages C.10.2.9.2",
        _kti(),
        _sepa_descriptor(O),
        _sepa_pain(O),
        _auftragsidentifikation(),
        _sepa_c_code("1", "2", "3", "4"),
        _status_sepa_auftrag(*_STATUS_V2),
        sender="I",
    ),
    gv_params("HIIPSS", 1, "SEPA-Instant Payment Status Parameter", "Messages C.10.2.9.2", _PARAM_IPS),
)

# --------------------------------------------------------------------------
# Terminierte SEPA-Überweisung ([Messages] C.10.2.2)
# --------------------------------------------------------------------------

_PARAM_CSE = group(
    "Parameter terminierte SEPA-Überweisung einreichen",
    de("Minimale Vorlaufzeit", num(4)),
    de("Maximale Vorlaufzeit", num(4)),
    ref="Messages D 'Parameter terminierte SEPA-Überweisung einreichen' v1",
)

_PARAM_CSB_1 = group(
    "Parameter Bestand terminierter SEPA-Überweisungen",
    de("Eingabe Anzahl Einträge erlaubt", JN),
    de("Zeitraum möglich", JN),
    ref="Messages D 'Parameter Bestand terminierter SEPA-Überweisungen' v1",
)

_PARAM_CSB_2 = group(
    "Parameter Bestand terminierter SEPA-Überweisungen",
    de("Eingabe Anzahl Einträge erlaubt", JN),
    de("Zeitraum möglich", JN),
    de("Unterstützte SEPA-Datenformate", an(256), O, count=9),
    ref="Messages D 'Parameter Bestand terminierter SEPA-Überweisungen' v2",
)

_PARAM_CSL = group(
    "Parameter Löschung terminierter SEPA-Überweisungen",
    de("Senden der Auftragsdaten erforderlich", JN),
    ref="Messages D 'Parameter Löschung terminierter SEPA-Überweisungen' v1",
)

_ZEITRAUM = "O: „Zeitraum möglich“ (BPD) = „J“, N: sonst"


def _hkcsb(version: int, ref: str) -> SegmentDef:
    return segment(
        "HKCSB", version, "Bestand terminierter SEPA-Überweisungen anfordern", ref,
        _kti(),
        deg("Unterstützte SEPA pain messages", UNTERSTUETZTE_SEPA_PAIN_MESSAGES),
        de("Von Datum", DAT, C, note=_ZEITRAUM),
        de("Bis Datum", DAT, C, note=_ZEITRAUM),
        _max_eintraege(),
        _aufsetzpunkt(),
    )


_CSE = (
    segment(
        "HKCSE", 1, "Terminierte SEPA-Überweisung einreichen", "Messages C.10.2.2.1",
        _kti(),
        _sepa_descriptor(),
        _sepa_pain(),
    ),
    segment(
        "HICSE", 1, "Einreichung terminierter SEPA-Überweisung bestätigen", "Messages C.10.2.2.1",
        _auftragsidentifikation(O),
        sender="I",
    ),
    gv_params("HICSES", 1, "Terminierte SEPA-Überweisung einreichen Parameter", "Messages C.10.2.2.1", _PARAM_CSE),
    _hkcsb(1, "Messages C.10.2.2.3.1"),
    segment(
        "HICSB", 1, "Bestand terminierter SEPA-Überweisungen rückmelden", "Messages C.10.2.2.3.1",
        _kti(),
        _sepa_descriptor(),
        _sepa_pain(),
        _auftragsidentifikation(C, _AUFTRAGSID_ERTEILT),
        de("Auftrag löschbar", JN, O),
        de("Auftrag änderbar", JN, O),
        sender="I",
    ),
    gv_params("HICSBS", 1, "Bestand terminierter SEPA-Überweisungen Parameter", "Messages C.10.2.2.3.1", _PARAM_CSB_1),
    _hkcsb(2, "Messages C.10.2.2.3.2"),
    segment(
        "HICSB", 2, "Bestand terminierter SEPA-Überweisungen rückmelden", "Messages C.10.2.2.3.2",
        _kti(),
        _sepa_descriptor(),
        _sepa_pain(),
        _auftragsidentifikation(C, _AUFTRAGSID_ERTEILT),
        _sepa_c_code("1", "2", "3"),
        de("Auftrag änderbar", JN, O),
        _status_sepa_auftrag("1", "2", "3", "4", "5"),
        sender="I",
    ),
    gv_params("HICSBS", 2, "Bestand terminierter SEPA-Überweisungen Parameter", "Messages C.10.2.2.3.2", _PARAM_CSB_2),
    segment(
        "HKCSL", 1, "Terminierte SEPA-Überweisung löschen", "Messages C.10.2.2.4",
        _kti(),
        _sepa_descriptor(C, _SENDEN_AUFTRAGSDATEN),
        _sepa_pain(C, _SENDEN_AUFTRAGSDATEN),
        _auftragsidentifikation(),
    ),
    gv_params("HICSLS", 1, "Terminierte SEPA-Überweisung löschen Parameter", "Messages C.10.2.2.4", _PARAM_CSL),
)

# --------------------------------------------------------------------------
# SEPA-Dauerauftrag ([Messages] C.10.2.3)
# --------------------------------------------------------------------------

_TAGE_PRO_WOCHE = "M: „Turnus in Wochen“ belegt, N: sonst"

_PARAM_CDE = group(
    "Parameter SEPA-Dauerauftrag einrichten",
    de("Maximale Anzahl Verwendungszweckzeilen", num(2), note="überflüssig, kundenseitig nicht zu prüfen"),
    de("Minimale Vorlaufzeit", num(4)),
    de("Maximale Vorlaufzeit", num(4)),
    de("Turnus in Monaten", dig(24)),
    de("Ausführungstage pro Monat", dig(64)),
    de("Turnus in Wochen", dig(104), O),
    de("Ausführungstage pro Woche", dig(7), C, when=_required_if_filled("Turnus in Wochen"), note=_TAGE_PRO_WOCHE),
    ref="Messages D 'Parameter SEPA-Dauerauftrag einrichten' v1",
)

_PARAM_CDN = group(
    "Parameter SEPA-Dauerauftrag ändern",
    de("Anzahl terminierter Änderungen", num(1, exact=True)),
    de("Minimale Vorlaufzeit", num(4)),
    de("Maximale Vorlaufzeit", num(4)),
    de("CreditorAccount/Agent änderbar", JN),
    de("Creditor änderbar", JN),
    de("InstructedAmount änderbar", JN),
    de("RemittanceInformation änderbar", JN),
    de("Erstes Ausführungsdatum änderbar", JN),
    de("Zeiteinheit änderbar", JN),
    de("Turnus änderbar", JN),
    de("Ausführungstag änderbar", JN),
    de("Letztes Ausführungsdatum änderbar", JN),
    de("Turnus in Monaten", dig(24)),
    de("Ausführungstage pro Monat", dig(64)),
    de("Turnus in Wochen", dig(104), O),
    de("Ausführungstage pro Woche", dig(7), C, when=_required_if_filled("Turnus in Wochen"), note=_TAGE_PRO_WOCHE),
    ref="Messages D 'Parameter SEPA-Dauerauftrag ändern' v1",
)

_PARAM_CDB = group(
    "Parameter SEPA-Dauerauftragsbestand",
    de("Eingabe Anzahl Einträge erlaubt", JN),
    ref="Messages D 'Parameter SEPA-Dauerauftragsbestand' v1",
)

_PARAM_CDL = group(
    "Parameter SEPA-Dauerauftrag löschen",
    de("Minimale Vorlaufzeit", num(4)),
    de("Maximale Vorlaufzeit", num(4)),
    de("Löschung terminierbar", JN),
    de("Senden der Auftragsdaten erforderlich", JN),
    ref="Messages D 'Parameter SEPA-Dauerauftrag löschen' v1",
)

_CDE = (
    segment(
        "HKCDE", 1, "SEPA-Dauerauftrag einrichten", "Messages C.10.2.3.1",
        _kti(),
        _sepa_descriptor(),
        _sepa_pain(),
        deg("Dauerauftragdetails", DAUERAUFTRAGDETAILS),
    ),
    segment(
        "HICDE", 1, "SEPA-Dauerauftragseinrichtung bestätigen", "Messages C.10.2.3.1",
        _auftragsidentifikation(O),
        sender="I",
    ),
    gv_params("HICDES", 1, "SEPA-Dauerauftrag einrichten Parameter", "Messages C.10.2.3.1", _PARAM_CDE),
    segment(
        "HKCDB", 1, "SEPA-Dauerauftragsbestand anfordern", "Messages C.10.2.3.4",
        _kti(),
        deg("Unterstützte SEPA pain messages", UNTERSTUETZTE_SEPA_PAIN_MESSAGES),
        _auftragsidentifikation(O, "leer: alle Daueraufträge des Kontos"),
        _max_eintraege(),
        _aufsetzpunkt(),
    ),
    segment(
        "HICDB", 1, "SEPA-Dauerauftragsbestand rückmelden", "Messages C.10.2.3.4",
        _kti(),
        _sepa_descriptor(),
        _sepa_pain(),
        _auftragsidentifikation(O),
        deg("Dauerauftragdetails", DAUERAUFTRAGDETAILS),
        deg("Aussetzung", AUSSETZUNG, O),
        de("Auftrag änderbar", JN, O),
        de("Auftrag aussetzbar", JN, O),
        de("Auftrag löschbar", JN, O),
        sender="I",
    ),
    gv_params("HICDBS", 1, "SEPA-Dauerauftragsbestand Parameter", "Messages C.10.2.3.4", _PARAM_CDB),
    segment(
        "HKCDN", 1, "SEPA-Dauerauftrag ändern", "Messages C.10.2.3.2",
        _kti(),
        _sepa_descriptor(),
        _sepa_pain(),
        de("Ausführungsdatum", DAT, C, note="O: „Anzahl term. Änderungen“ (BPD) >= 1, N: sonst"),
        _auftragsidentifikation(C, "M: Auftragsidentifikation wurde vom Institut erteilt, N: sonst"),
        deg(
            "Dauerauftragdetails",
            DAUERAUFTRAGDETAILS,
            C,
            note=(
                "M: „Anzahl term. Änderungen“ (BPD) <= 1 ODER > 1 und Dauerauftragsdetails nicht änderbar "
                "ODER > 1 und änderbar und sollen geändert werden, N: sonst"
            ),
        ),
    ),
    segment(
        "HICDN", 1, "SEPA-Dauerauftragsänderung bestätigen", "Messages C.10.2.3.2",
        _auftragsidentifikation(),
        de("Auftragsidentifikation alt", an(99), O),
        sender="I",
    ),
    gv_params("HICDNS", 1, "SEPA-Dauerauftrag ändern Parameter", "Messages C.10.2.3.2", _PARAM_CDN),
    segment(
        "HKCDL", 1, "SEPA-Dauerauftrag löschen", "Messages C.10.2.3.6",
        _kti(),
        _sepa_descriptor(C, _SENDEN_AUFTRAGSDATEN),
        _sepa_pain(C, _SENDEN_AUFTRAGSDATEN),
        de("Ausführungsdatum", DAT, C, note="O: „Löschung terminierbar“ (BPD) = „J“, N: sonst"),
        _auftragsidentifikation(C, "M: Auftragsidentifikation wurde vom Institut erteilt, N: sonst"),
        deg("Dauerauftragdetails", DAUERAUFTRAGDETAILS),
    ),
    gv_params("HICDLS", 1, "SEPA-Dauerauftrag löschen Parameter", "Messages C.10.2.3.6", _PARAM_CDL),
)

# --------------------------------------------------------------------------
# Namensabgleich / Verification of Payee ([VOP] C.10.7)
# --------------------------------------------------------------------------

# [Messages] D "Unterstütze Payment Status Reports" (sic), version 1
UNTERSTUETZTE_PAYMENT_STATUS_REPORTS = group(
    "Unterstützte Payment Status Reports",
    de("Payment Status Report Descriptor", an(256), M, count=99),
    ref="Messages D 'Unterstütze Payment Status Reports'",
)

# [VOP] D "Ergebnis VOP-Prüfung Einzeltransaktion", version 1
ERGEBNIS_VOP_PRUEFUNG = group(
    "Ergebnis VOP-Prüfung Einzeltransaktion",
    de("IBAN Empfänger", an(34)),
    de("IBAN-Zusatzinformationen", an(140), O),
    de(
        "Abweichender Empfängername",
        an(140),
        C,
        when=_when(
            lambda scope: not _filled(scope, "Anderes Identifikationmerkmal")
            and lookup(scope, "VOP-Prüfergebnis") == "RVMC",
            M,
        ),
        note="M: „Anderes Identifikationmerkmal“ nicht belegt und „VOP-Prüfergebnis“ = RVMC, N: sonst",
    ),
    de(
        "Anderes Identifikationmerkmal",
        an(256),
        C,
        when=_allowed_if_empty("Abweichender Empfängername"),
        note="O: „Abweichender Empfängername“ nicht belegt, N: sonst",
    ),
    de("VOP-Prüfergebnis", code(4, "RVMC", "RCVC", "RVNM", "RVNA", "PDNG", exact=True)),
    de(
        "Grund RVNA",
        an(256),
        C,
        when=_when(lambda scope: lookup(scope, "VOP-Prüfergebnis") == "RVNA", O),
        note="O: „VOP-Prüfergebnis“ = RVNA, N: sonst",
    ),
    ref="VOP D 'Ergebnis VOP-Prüfung Einzeltransaktion'",
)

_PARAM_VPP = group(
    "Parameter Namensabgleich Prüfauftrag",
    de("Maximale Anzahl CreditTransferTransactionInformation Opt-In", num(7), note="0 = unbegrenzt"),
    de("Aufklärungstext strukturiert", JN),
    de("Art der Lieferung Payment Status Report", code(1, "S", "V", exact=True)),
    de("Sammelzahlungen mit einem Auftrag erlaubt", JN),
    de("Eingabe Anzahl Einträge erlaubt", JN),
    de("Unterstützte Payment Status Report Datenformate", an(1024), note="mehrere URNs durch Semikolon getrennt"),
    de("VOP-pflichtiger Zahlungsverkehrsauftrag", an(6), M, count=UNBOUNDED),
    ref="VOP D 'Parameter Namensabgleich Prüfauftrag' v1",
)

_PARAM_VOO = group(
    "Parameter Namensabgleich Opt-Out",
    de("Aufklärungstext strukturiert", JN),
    de("Opt-Out Zahlungsverkehrsauftrag", an(6), M, count=UNBOUNDED),
    ref="VOP D 'Parameter Namensabgleich Opt-Out' v1",
)

_VOP = (
    segment(
        "HKVPP", 1, "Namensabgleich Prüfauftrag", "VOP C.10.7.1.1",
        deg("Unterstützte Payment Status Reports", UNTERSTUETZTE_PAYMENT_STATUS_REPORTS),
        de(
            "Polling-ID",
            bin_(),
            C,
            note="M: „Aufsetzpunkt“ belegt und vom Institut wurde eine Polling-ID geliefert, N: sonst",
        ),
        _max_eintraege(),
        _aufsetzpunkt(),
    ),
    segment(
        "HIVPP", 1, "Namensabgleich Prüfergebnis", "VOP C.10.7.1.1",
        de(
            "VOP-ID",
            bin_(),
            C,
            note=(
                "M: „Payment Status Report“ bzw. „Ergebnis der VOP-Prüfung Einzeltransaktion“ "
                "ist vollständig an Kunden übermittelt, N: sonst"
            ),
        ),
        deg("VOP-ID gültig bis", TSP, C, when=_allowed_if_filled("VOP-ID"), note="O: „VOP-ID“ belegt, N: sonst"),
        de("Polling-ID", bin_(), O),
        de(
            "Payment Status Report Descriptor",
            an(256),
            C,
            when=_required_if_filled("Payment Status Report"),
            note="M: „Payment Status Report“ belegt, N: sonst",
        ),
        de(
            "Payment Status Report",
            bin_(),
            C,
            when=_allowed_if_empty("Ergebnis VOP-Prüfung Einzeltransaktion"),
            note="O: „Ergebnis VOP-Prüfung Einzeltransaktion“ nicht belegt, N: sonst",
        ),
        deg(
            "Ergebnis VOP-Prüfung Einzeltransaktion",
            ERGEBNIS_VOP_PRUEFUNG,
            C,
            when=_allowed_if_empty("Payment Status Report"),
            note="O: „Payment Status Report“ nicht belegt, N: sonst",
        ),
        de("Aufklärungstext Autorisierung trotz Abweichung", an(65535), O),
        de("Wartezeit vor nächster Abfrage", num(1, exact=True), O, note="Sekunden"),
        sender="I",
    ),
    gv_params("HIVPPS", 1, "Namensabgleich Prüfauftrag Parameter", "VOP C.10.7.1.1", _PARAM_VPP),
    segment(
        "HKVPA", 1, "Namensabgleich Ausführungsauftrag", "VOP C.10.7.1.2",
        de("VOP-ID", bin_(), note="Wert aus HIVPP"),
    ),
    gv_params("HIVPAS", 1, "Namensabgleich Ausführungsauftrag Parameter", "VOP C.10.7.1.2"),
    segment("HKVOO", 1, "Namensabgleich Opt-Out", "VOP C.10.7.2"),
    segment(
        "HIVOO", 1, "Namensabgleich Opt-Out rückmelden", "VOP C.10.7.2",
        de("VOP-ID", bin_()),
        de("Aufklärungstext Opt-Out", an(65535), O),
        sender="I",
    ),
    gv_params("HIVOOS", 1, "Namensabgleich Opt-Out Parameter", "VOP C.10.7.2", _PARAM_VOO),
)

SEGMENTS: tuple[SegmentDef, ...] = (
    *_SPA,
    *_SAL,
    *_KAZ,
    *_CAZ,
    *_CCS,
    *_IPZ,
    *_CSE,
    *_CDE,
    *_VOP,
)
