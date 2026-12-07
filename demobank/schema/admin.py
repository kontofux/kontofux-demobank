"""Administrative segments: message frame, security envelope, dialog, BPD, UPD.

Sources: [Formals] B.5 (control structures), B.7 (return codes), C.3-C.8
(dialog initialisation, end, synchronisation), D (BPD), E (UPD); [HBCI] B.5
(security segments), profiled for PIN/TAN by [PINTAN] B.9.
"""

from __future__ import annotations

from .common import (
    BENUTZERDEFINIERTE_SIGNATUR,
    BTG,
    HASHALGORITHMUS,
    KIK,
    KTV,
    RUECKMELDUNG,
    SCHLUESSELNAME,
    SICHERHEITSDATUM,
    SICHERHEITSIDENTIFIKATION,
    SICHERHEITSPROFIL,
    SIGNATURALGORITHMUS,
    VERSCHLUESSELUNGSALGORITHMUS,
    ZERTIFIKAT,
)
from .core import CUR, ID, JN, C, M, N, O, an, bin_, code, de, deg, dig, group, num, required_if, segment

BEZUGSNACHRICHT = group(
    "Bezugsnachricht",
    de("Dialog-ID", ID),
    de("Nachrichtennummer", num(4)),
    ref="Formals data dictionary 'Bezugsnachricht'",
)

HNHBK3 = segment(
    "HNHBK", 3, "Nachrichtenkopf", "Formals B.5.2",
    de("Nachrichtengröße", dig(12, exact=True)),
    de("HBCI-Version", num(3)),
    de("Dialog-ID", ID),
    de("Nachrichtennummer", num(4)),
    deg("Bezugsnachricht", BEZUGSNACHRICHT, C, note="M: bei Kreditinstitutsnachrichten, N: bei Kundennachrichten"),
)

HNHBS1 = segment("HNHBS", 1, "Nachrichtenabschluss", "Formals B.5.3", de("Nachrichtennummer", num(4)))

HNVSK3 = segment(
    "HNVSK", 3, "Verschlüsselungskopf", "HBCI B.5.3; PINTAN B.9.8",
    deg("Sicherheitsprofil", SICHERHEITSPROFIL),
    de("Sicherheitsfunktion, kodiert", code(3)),
    de("Rolle des Sicherheitslieferanten, kodiert", code(3, "1", "4")),
    deg("Sicherheitsidentifikation, Details", SICHERHEITSIDENTIFIKATION),
    deg("Sicherheitsdatum und -uhrzeit", SICHERHEITSDATUM),
    deg("Verschlüsselungsalgorithmus", VERSCHLUESSELUNGSALGORITHMUS),
    deg("Schlüsselname", SCHLUESSELNAME),
    de("Komprimierungsfunktion", code(3)),
    deg("Zertifikat", ZERTIFIKAT, N, note="PINTAN B.9.8: darf nicht belegt werden"),
)

HNVSD1 = segment("HNVSD", 1, "Verschlüsselte Daten", "HBCI B.5.4; PINTAN B.9.10", de("Daten, verschlüsselt", bin_()))

HNSHK4 = segment(
    "HNSHK", 4, "Signaturkopf", "HBCI B.5.1; PINTAN B.9.4",
    deg("Sicherheitsprofil", SICHERHEITSPROFIL),
    de("Sicherheitsfunktion, kodiert", code(3)),
    de("Sicherheitskontrollreferenz", an(14)),
    de("Bereich der Sicherheitsapplikation, kodiert", code(3, "1", "2")),
    de("Rolle des Sicherheitslieferanten, kodiert", code(3, "1", "3", "4")),
    deg("Sicherheitsidentifikation, Details", SICHERHEITSIDENTIFIKATION),
    de("Sicherheitsreferenznummer", num(16)),
    deg("Sicherheitsdatum und -uhrzeit", SICHERHEITSDATUM),
    deg("Hashalgorithmus", HASHALGORITHMUS),
    deg("Signaturalgorithmus", SIGNATURALGORITHMUS),
    deg("Schlüsselname", SCHLUESSELNAME),
    deg("Zertifikat", ZERTIFIKAT, N, note="PINTAN B.9.4: darf nicht belegt werden"),
)

HNSHA2 = segment(
    "HNSHA", 2, "Signaturabschluss", "HBCI B.5.2; PINTAN B.9.7",
    de("Sicherheitskontrollreferenz", an(14)),
    de("Validierungsresultat", bin_(512), N, note="PINTAN B.9.7: darf nicht belegt werden"),
    deg("Benutzerdefinierte Signatur", BENUTZERDEFINIERTE_SIGNATUR, C, note="PIN/TAN: PIN (und ggf. TAN)"),
)

HIRMG2 = segment(
    "HIRMG", 2, "Rückmeldungen zur Gesamtnachricht", "Formals B.7.2",
    deg("Rückmeldung", RUECKMELDUNG, M, count=99), sender="I",
)

HIRMS2 = segment(
    "HIRMS", 2, "Rückmeldungen zu Segmenten", "Formals B.7.3",
    deg("Rückmeldung", RUECKMELDUNG, M, count=99), sender="I",
)

HKIDN2 = segment(
    "HKIDN", 2, "Identifikation", "Formals C.3.1.2",
    deg("Kreditinstitutskennung", KIK),
    de("Kunden-ID", ID),
    de("Kundensystem-ID", ID),
    de("Kundensystem-Status", code(1, "0", "1", exact=True)),
)

HKVVB3 = segment(
    "HKVVB", 3, "Verarbeitungsvorbereitung", "Formals C.3.1.3",
    de("BPD-Version", num(3)),
    de("UPD-Version", num(3)),
    de("Dialogsprache", code(3, "0", "1", "2", "3")),
    de("Produktbezeichnung", an(25)),
    de("Produktversion", an(5)),
)

HKSYN3 = segment("HKSYN", 3, "Synchronisierung", "Formals C.8.1", de("Synchronisierungsmodus", code(1, "0", "1", "2", exact=True)))

HISYN4 = segment(
    "HISYN", 4, "Synchronisierungsantwort", "Formals C.8.2",
    de("Kundensystem-ID", ID, C, note="M: Synchronisierungsmodus = 0"),
    de("Nachrichtennummer", num(4), C, note="M: Synchronisierungsmodus = 1"),
    de("Sicherheitsreferenznummer für Signierschlüssel", num(16), C, note="M: Synchronisierungsmodus = 2"),
    de("Sicherheitsreferenznummer für Digitale Signatur", num(16), C, note="N bei PIN/TAN"),
    sender="I",
)

HKEND1 = segment("HKEND", 1, "Dialogende", "Formals C.4.2", de("Dialog-ID", ID))

UNTERSTUETZTE_SPRACHEN = group(
    "Unterstützte Sprachen", de("Unterstützte Sprache", code(3, "0", "1", "2", "3"), M, count=9),
    ref="Formals data dictionary",
)
UNTERSTUETZTE_HBCI_VERSIONEN = group(
    "Unterstützte HBCI-Versionen", de("Unterstützte HBCI-Version", num(3), M, count=9),
    ref="Formals data dictionary",
)

HIBPA3 = segment(
    "HIBPA", 3, "Bankparameter allgemein", "Formals D.2",
    de("BPD-Version", num(3)),
    deg("Kreditinstitutskennung", KIK),
    de("Kreditinstitutsbezeichnung", an(60)),
    de("Anzahl Geschäftsvorfallsarten", num(3)),
    deg("Unterstützte Sprachen", UNTERSTUETZTE_SPRACHEN),
    deg("Unterstützte HBCI-Versionen", UNTERSTUETZTE_HBCI_VERSIONEN),
    de("Maximale Nachrichtengröße", num(4), O),
    de("Minimaler Timeout-Wert", num(4), O),
    de("Maximaler Timeout-Wert", num(4), O),
    sender="I",
)

KOMMUNIKATIONSPARAMETER = group(
    "Kommunikationsparameter",
    de("Kommunikationsdienst", num(2)),
    de("Kommunikationsadresse", an(512)),
    de("Kommunikationsadressenzusatz", an(512), C, when=required_if("Kommunikationsdienst", "1")),
    de("Filterfunktion", an(3, exact=True), C, when=required_if("Kommunikationsdienst", "2"),
       note="M: Kommunikationsdienst = 2, N: sonst"),
    de("Version der Filterfunktion", num(3), C),
    ref="Formals data dictionary 'Kommunikationsparameter'",
)

HIKOM4 = segment(
    "HIKOM", 4, "Kommunikationszugang rückmelden", "Formals I.5, D.3",
    deg("Kreditinstitutskennung", KIK),
    de("Standardsprache", num(3)),
    deg("Kommunikationsparameter", KOMMUNIKATIONSPARAMETER, M, count=9),
    sender="I",
)

UNTERSTUETZTE_SICHERHEITSVERFAHREN = group(
    "Unterstützte Sicherheitsverfahren",
    de("Sicherheitsverfahren, Code", code(3, "DDV", "RAH", "RDH", "PIN", exact=True)),
    de("Version des Sicherheitsverfahrens", num(3), M, count=9),
    ref="Formals data dictionary",
)

HISHV3 = segment(
    "HISHV", 3, "Sicherheitsverfahren", "Formals D.4",
    de("Mischung zulässig", JN),
    deg("Unterstützte Sicherheitsverfahren", UNTERSTUETZTE_SICHERHEITSVERFAHREN, M, count=9),
    sender="I",
)

HIUPA4 = segment(
    "HIUPA", 4, "Userparameter allgemein", "Formals E.2",
    de("Benutzerkennung", ID),
    de("UPD-Version", num(3)),
    de("UPD-Verwendung", code(1, "0", "1", exact=True)),
    de("Benutzername", an(35), O),
    de("Erweiterung, allgemein", an(2048), O),
    sender="I",
)

KONTOLIMIT = group(
    "Kontolimit",
    de("Limitart", code(1, "E", "T", "W", "M", "Z", exact=True)),
    deg("Limitbetrag", BTG, C),
    de("Limit-Tage", num(3), C),
    ref="Formals data dictionary",
)

ERLAUBTE_GESCHAEFTSVORFAELLE = group(
    "Erlaubte Geschäftsvorfälle",
    de("Geschäftsvorfall", an(6)),
    de("Anzahl benötigter Signaturen", num(2)),
    de("Limitart", code(1, "E", "T", "W", "M", "Z", exact=True), O),
    deg("Limitbetrag", BTG, C),
    de("Limit-Tage", num(3), C),
    ref="Formals data dictionary",
)

HIUPD6 = segment(
    "HIUPD", 6, "Kontoinformation", "Formals E.3",
    deg("Kontoverbindung", KTV, C, note="N: bei Geschäftsvorfällen ohne Kontenbezug, M: sonst"),
    de("IBAN", an(34), O),
    de("Kunden-ID", ID),
    de("Kontoart", num(2), O),
    de("Kontowährung", CUR, O),
    de("Name des Kontoinhabers 1", an(27)),
    de("Name des Kontoinhabers 2", an(27), O),
    de("Kontoproduktbezeichnung", an(30), O),
    deg("Kontolimit", KONTOLIMIT, O),
    deg("Erlaubte Geschäftsvorfälle", ERLAUBTE_GESCHAEFTSVORFAELLE, O, count=999),
    de("Erweiterung, kontobezogen", an(2048), O),
    sender="I",
)

SEGMENTS = (
    HNHBK3, HNHBS1, HNVSK3, HNVSD1, HNSHK4, HNSHA2, HIRMG2, HIRMS2,
    HKIDN2, HKVVB3, HKSYN3, HISYN4, HKEND1,
    HIBPA3, HIKOM4, HISHV3, HIUPA4, HIUPD6,
)
