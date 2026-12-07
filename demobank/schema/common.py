"""Multiply used elements and groups shared by many segments.

Sources: [Messages] B (Mehrfach verwendete Elemente), [Formals] data
dictionary, [HBCI] data dictionary (security groups as profiled by
[PINTAN] B.9).
"""

from __future__ import annotations

from .core import CTR, CUR, DAT, ID, TIM, WRT, C, Fmt, Group, O, SegmentDef, an, bin_, code, de, deg, dig, group, num, segment

# [Messages] B.1 Betrag (btg)
BTG = group("Betrag", de("Wert", WRT), de("Währung", CUR), ref="Messages B.1")

# [Messages] B.2 Kreditinstitutskennung (kik)
KIK = group(
    "Kreditinstitutskennung",
    de("Länderkennzeichen", CTR),
    de("Kreditinstitutscode", an(30), C, note="M: im angegebenen Land existieren Kreditinstitutscodes"),
    ref="Messages B.2",
)

# [Messages] B.3.1 Kontoverbindung (ktv), version 3
KTV = group(
    "Kontoverbindung",
    de("Konto-/Depotnummer", ID),
    de("Unterkontomerkmal", ID, C, note="M: wenn vom Institut in den UPD angegeben"),
    deg("Kreditinstitutskennung", KIK),
    ref="Messages B.3.1",
)

# [Messages] B.3.2 Kontoverbindung international (kti), version 1
KTI = group(
    "Kontoverbindung international",
    de("IBAN", an(34), O),
    de("BIC", an(11), O),
    de("Konto-/Depotnummer", ID, O),
    de("Unterkontomerkmal", ID, O),
    deg("Kreditinstitutskennung", KIK, O),
    ref="Messages B.3.2",
)

# [Messages] B.3.3 Kontoverbindung ZV international (ktz), version 1
KTZ = group(
    "Kontoverbindung ZV international",
    de("Kontoverwendung SEPA", code(1, "J", "N", exact=True)),
    de("IBAN", an(34), C, note="M: wenn Kontoverwendung SEPA = J"),
    de("BIC", an(11), C, note="M: wenn Kontoverwendung SEPA = J"),
    de("Konto-/Depotnummer", ID),
    de("Unterkontomerkmal", ID, C),
    deg("Kreditinstitutskennung", KIK),
    ref="Messages B.3.3",
)

# [Messages] B.4 Saldo (sdo), version 2
SDO = group(
    "Saldo",
    de("Soll-Haben-Kennzeichen", code(1, "C", "D", exact=True)),
    deg("Betrag", BTG),
    de("Datum", DAT),
    de("Uhrzeit", TIM, O),
    ref="Messages B.4",
)

# [Messages] B.6 Zeitstempel (tsp)
TSP = group("Zeitstempel", de("Datum", DAT), de("Uhrzeit", TIM, O), ref="Messages B.6")

# [Formals] data dictionary "Segmentkopf"
SEGMENTKOPF = group(
    "Segmentkopf",
    de("Segmentkennung", an(6)),
    de("Segmentnummer", num(3)),
    de("Segmentversion", num(3)),
    de("Bezugssegment", num(3), C, note="O: in Kreditinstitutsnachricht, N: in Kundennachricht"),
    ref="Formals data dictionary 'Segmentkopf'",
)

# [Formals] data dictionary "Rückmeldung"
RUECKMELDUNG = group(
    "Rückmeldung",
    de("Rückmeldungscode", dig(4, exact=True)),
    de("Bezugsdatenelement", an(7), C, note="O: in HIRMS, N: in HIRMG"),
    de("Rückmeldungstext", an(80)),
    de("Rückmeldungsparameter", an(35), O, count=10),
    ref="Formals data dictionary 'Rückmeldung'",
)

# --- Security groups: [HBCI] data dictionary, profiled by [PINTAN] B.9 -------

SICHERHEITSPROFIL = group(
    "Sicherheitsprofil",
    de("Sicherheitsverfahren, Code", code(3, "PIN", "RAH", "RDH", "DDV", exact=True)),
    de("Version des Sicherheitsverfahrens", num(3)),
    ref="HBCI data dictionary; PINTAN B.9.1",
)

SICHERHEITSIDENTIFIKATION = group(
    "Sicherheitsidentifikation, Details",
    de("Bezeichner für Sicherheitspartei", code(3, "1", "2")),
    de("CID", bin_(256), C, note="PINTAN B.9.3: darf nicht belegt werden"),
    de("Identifizierung der Partei", ID, C, note="PINTAN B.9.3: gültige Kundensystem-ID"),
    ref="HBCI data dictionary; PINTAN B.9.3",
)

SICHERHEITSDATUM = group(
    "Sicherheitsdatum und -uhrzeit",
    de("Datum- und Zeitbezeichner, kodiert", code(3, "1", "6")),
    de("Datum", DAT, O),
    de("Uhrzeit", TIM, O),
    ref="HBCI data dictionary",
)

# Filler values only for PIN/TAN ([PINTAN] B.9.9), so no value restrictions.
VERSCHLUESSELUNGSALGORITHMUS = group(
    "Verschlüsselungsalgorithmus",
    de("Verwendung des Verschlüsselungsalgorithmus, kodiert", code(3)),
    de("Operationsmodus, kodiert", code(3)),
    de("Verschlüsselungsalgorithmus, kodiert", code(3)),
    de("Wert des Algorithmusparameters, Schlüssel", bin_(512)),
    de("Bezeichner für Algorithmusparameter, Schlüssel", code(3)),
    de("Bezeichner für Algorithmusparameter, IV", code(3)),
    de("Wert des Algorithmusparameters, IV", bin_(512), C, note="PINTAN B.9.9: Belegung nicht zulässig"),
    ref="HBCI data dictionary; PINTAN B.9.9",
)

SCHLUESSELNAME = group(
    "Schlüsselname",
    deg("Kreditinstitutskennung", KIK),
    de("Benutzerkennung", ID),
    de("Schlüsselart", code(1, "D", "S", "V", exact=True)),
    de("Schlüsselnummer", num(3)),
    de("Schlüsselversion", num(3)),
    ref="HBCI data dictionary; PINTAN B.9.2",
)

HASHALGORITHMUS = group(
    "Hashalgorithmus",
    de("Verwendung des Hashalgorithmus, kodiert", code(3)),
    de("Hashalgorithmus, kodiert", code(3)),
    de("Bezeichner für Hashalgorithmusparameter", code(3)),
    de("Wert des Hashalgorithmusparameters", bin_(512), C, note="PINTAN B.9.5: darf nicht belegt werden"),
    ref="HBCI data dictionary; PINTAN B.9.5",
)

SIGNATURALGORITHMUS = group(
    "Signaturalgorithmus",
    de("Verwendung des Signaturalgorithmus, kodiert", code(3)),
    de("Signaturalgorithmus, kodiert", code(3)),
    de("Operationsmodus, kodiert", code(3)),
    ref="HBCI data dictionary; PINTAN B.9.6",
)

ZERTIFIKAT = group(
    "Zertifikat",
    de("Zertifikatstyp", code(3)),
    de("Zertifikatsinhalt", bin_(4096)),
    ref="HBCI data dictionary",
)

BENUTZERDEFINIERTE_SIGNATUR = group(
    "Benutzerdefinierte Signatur",
    de("PIN", an(99)),
    de("TAN", an(99), O),
    ref="PINTAN data dictionary 'Benutzerdefinierte Signatur'",
)


def gv_params(code_: str, version: int, name: str, ref: str, parameter: Group | None = None) -> SegmentDef:
    """A business-transaction parameter segment ([Formals] D.6).

    Every ``HIxxxS`` starts with the same three elements; ``parameter`` is the
    transaction-specific DEG (omitted when "Geschäftsvorfallspezifische
    Parameter existieren nicht").
    """
    fields = [
        de("Maximale Anzahl Aufträge", num(3)),
        de("Anzahl Signaturen mindestens", Fmt("num", 1, True, ("0", "1", "2", "3"))),
        de("Sicherheitsklasse", code(1, "0", "1", "2", "3", "4", exact=True)),
    ]
    if parameter is not None:
        fields.append(deg(parameter.name, parameter))
    return segment(code_, version, name, ref, *fields, sender="I")
