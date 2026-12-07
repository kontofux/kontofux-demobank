"""Message frame and PIN/TAN security envelope.

Incoming: [Formals] B.5 (HNHBK/HNHBS), B.8 and [PINTAN] B.9.8-B.9.10
(HNVSK/HNVSD with plain-text "encryption", security function 998; the
content of HNVSD is all segments except HNHBK/HNHBS), segment numbering
([Formals] data dictionary "Segmentnummer").

Outgoing: the same frame; optional bank signature without PIN/TAN
([PINTAN] B.7); the fixed abort message ([Formals] B.7.6) when a message
cannot be processed at all.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from typing import Any

from . import rules
from .responses import Code, DataSegment
from .rules import Finding
from .schema import Registry
from .schema.admin import HIRMG2, HNHBK3, HNHBS1, HNSHA2, HNSHK4, HNVSD1, HNVSK3
from .schema.core import Decoded, SegmentDef, decode, encode
from .syntax import Atom, RawSegment, SyntaxProblem, escape, parse, serialize, serialize_segment

FINTS_VERSION = "300"
ENVELOPE_NUMBERS = (998, 999)  # [PINTAN] B.9.8 / B.9.10 examples, [Formals] B.8


class Abort(Exception):
    """The message cannot be processed; answered with the abort message ([Formals] B.7.6)."""

    def __init__(self, finding: Finding, dialog_id: str = "0", number: int = 0) -> None:
        super().__init__(finding.describe())
        self.finding = finding
        self.dialog_id = dialog_id
        self.number = number


@dataclass
class Unknown:
    """A segment the registry has no definition for."""

    raw: RawSegment
    number: int
    code: str
    version: int


@dataclass
class Incoming:
    raw: bytes
    header: Decoded
    trailer: Decoded
    encryption: Decoded | None
    segments: list[Decoded | Unknown]  # between the frame/envelope segments
    secret_ranges: list[tuple[int, int]] = field(default_factory=list)

    @property
    def dialog_id(self) -> str:
        return str(self.header["Dialog-ID"])

    @property
    def number(self) -> int:
        return int(self.header["Nachrichtennummer"])

    def find(self, code: str) -> list[Decoded]:
        return [s for s in self.segments if isinstance(s, Decoded) and s.definition.code == code]


def _abort(rule: rules.Rule, detail: str, dialog_id: str = "0", number: int = 0, element: str = "") -> Abort:
    return Abort(Finding(rule, detail, "message", None, element), dialog_id, number)


def unwrap(raw: bytes, registry: Registry) -> Incoming:
    try:
        segments = parse(raw)
    except SyntaxProblem as problem:
        raise _abort(rules.SYNTAX_RULES[problem.kind], f"{problem.detail} at byte {problem.offset}") from None
    if not segments:
        raise _abort(rules.SYN_EMPTY, "the message contains no segments")
    first = segments[0]
    if first.code != "HNHBK" or first.version != "3":
        raise _abort(rules.MSG_NO_HEADER, f"first segment is {first.code}:{first.version}")
    header = decode(HNHBK3, first)
    dialog_id = str(header.get("Dialog-ID", "0"))
    number = _int(header.get("Nachrichtennummer"))
    errors = [f for f in header.findings]
    if errors:
        raise Abort(errors[0], dialog_id, number)
    if _int(header["Nachrichtengröße"]) != len(raw):
        raise _abort(rules.MSG_SIZE, f"HNHBK says {int(header['Nachrichtengröße'])} bytes, the message has {len(raw)}", dialog_id, number, "2")
    if header["HBCI-Version"] != FINTS_VERSION:
        raise _abort(rules.MSG_VERSION, f"HBCI-Version is {header['HBCI-Version']}, this bank speaks 300", dialog_id, number, "3")
    last = segments[-1]
    if last.code != "HNHBS" or last.version != "1" or len(segments) < 2:
        raise _abort(rules.MSG_NO_TRAILER, f"last segment is {last.code}:{last.version}", dialog_id, number)
    trailer = decode(HNHBS1, last)
    if trailer.findings or _int(trailer["Nachrichtennummer"]) != number:
        raise _abort(rules.MSG_TRAILER_NUMBER, f"HNHBS has message number {trailer.get('Nachrichtennummer')}, HNHBK {number}", dialog_id, number)

    encryption = None
    body = segments[1:-1]
    if body and body[0].code == "HNVSK":
        if len(body) != 2 or body[1].code != "HNVSD":
            raise _abort(rules.MSG_ENVELOPE, f"HNVSK is followed by {', '.join(s.code for s in body[1:]) or 'nothing'}", dialog_id, number)
        encryption = decode(HNVSK3, body[0])
        content = decode(HNVSD1, body[1])
        problems = encryption.findings + content.findings
        if problems:
            raise Abort(problems[0], dialog_id, number)
        for segment, expected in zip(body, ENVELOPE_NUMBERS, strict=True):
            if segment.number != str(expected):
                raise _abort(rules.MSG_SEGMENT_NUMBERS, f"{segment.code} has number {segment.number}, expected {expected}", dialog_id, number)
        data_atom = body[1].elements[1][0]
        data = content["Daten, verschlüsselt"]
        assert isinstance(data, bytes)
        offset = data_atom.offset + len(f"@{len(data)}@")
        try:
            body = parse(data, offset)
        except SyntaxProblem as problem:
            raise Abort(Finding(rules.SYNTAX_RULES[problem.kind], f"inside HNVSD: {problem.detail} at byte {problem.offset}"), dialog_id, number) from None
    elif any(s.code in ("HNVSK", "HNVSD") for s in body):
        raise _abort(rules.MSG_ENVELOPE, "HNVSK/HNVSD must directly follow HNHBK", dialog_id, number)

    expected = 2
    for segment in body:
        if segment.number != str(expected):
            raise _abort(rules.MSG_SEGMENT_NUMBERS, f"{segment.code} has number {segment.number!r}, expected {expected}", dialog_id, number)
        expected += 1
    if last.number != str(expected):
        raise _abort(rules.MSG_SEGMENT_NUMBERS, f"HNHBS has number {last.number!r}, expected {expected}", dialog_id, number)
    if first.number != "1":
        raise _abort(rules.MSG_SEGMENT_NUMBERS, f"HNHBK has number {first.number!r}, expected 1", dialog_id, number)

    incoming = Incoming(raw, header, trailer, encryption, [_decode(registry, s) for s in body])
    incoming.secret_ranges = _secret_ranges(incoming)
    return incoming


def _decode(registry: Registry, raw: RawSegment) -> Decoded | Unknown:
    version = _int(raw.version)
    definition = registry.find(raw.code, version)
    if definition is None or definition.sender != "K":
        return Unknown(raw, _int(raw.number), raw.code, version)
    decoded = decode(definition, raw)
    header = raw.elements[0]
    if len(header) > 3 and not header[3].empty:
        decoded.findings.append(
            Finding(rules.MSG_BEZUGSSEGMENT, "customer segment carries a Bezugssegment", f"{decoded.label} #{decoded.number}", decoded.number, "1,4")
        )
    return decoded


def _secret_ranges(incoming: Incoming) -> list[tuple[int, int]]:
    ranges = []
    for segment in incoming.find("HNSHA"):
        elements = segment.raw.elements
        if len(elements) > 3:
            for atom in elements[3][:2]:
                if not atom.empty:
                    ranges.append((atom.offset, len(escape(atom.value))))
    return ranges


def _int(value: Any) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


# --------------------------------------------------------------------------
# Outgoing
# --------------------------------------------------------------------------


@dataclass
class Security:
    """How to wrap the response: mirrors the customer's envelope ([PINTAN] B.7, B.9)."""

    profile_version: str
    security_function: str
    bank_code: str
    user_id: str
    system_id: str
    sign: bool


def _frame(dialog_id: str, number: int, reference: tuple[str, int] | None, size: int) -> list[list[Atom]]:
    values: dict[str, Any] = {
        "Nachrichtengröße": f"{size:012d}",
        "HBCI-Version": FINTS_VERSION,
        "Dialog-ID": dialog_id,
        "Nachrichtennummer": number,
    }
    if reference is not None:
        values["Bezugsnachricht"] = {"Dialog-ID": reference[0], "Nachrichtennummer": reference[1]}
    return encode(HNHBK3, 1, values)


def _finish(dialog_id: str, number: int, reference: tuple[str, int] | None, middle: bytes, last_number: int) -> bytes:
    trailer = serialize_segment(encode(HNHBS1, last_number, {"Nachrichtennummer": number}))
    head = serialize_segment(_frame(dialog_id, number, reference, 0))
    size = len(head) + len(middle) + len(trailer)
    head = serialize_segment(_frame(dialog_id, number, reference, size))
    return head + middle + trailer


def build(
    segments: list[DataSegment],
    dialog_id: str,
    number: int,
    reference: tuple[str, int] | None,
    security: Security | None,
    now: dt.datetime,
    control_reference: str = "1",
) -> bytes:
    """Serialises a bank message. ``segments`` are numbered from 2 (after HNSHK if signed)."""
    body: list[tuple[SegmentDef, dict[str, Any], int | None]] = [(s.definition, s.values, s.reference) for s in segments]
    if security is not None and security.sign:
        body.insert(0, (HNSHK4, _signature_head(security, now, control_reference), None))
        body.append((HNSHA2, {"Sicherheitskontrollreferenz": control_reference}, None))
    encoded = [encode(d, i + 2, v, r) for i, (d, v, r) in enumerate(body)]
    inner = serialize(encoded)
    last_number = len(body) + 2
    if security is None:
        return _finish(dialog_id, number, reference, inner, last_number)
    envelope = serialize_segment(encode(HNVSK3, 998, _encryption_head(security, now)))
    envelope += serialize_segment(encode(HNVSD1, 999, {"Daten, verschlüsselt": inner}))
    return _finish(dialog_id, number, reference, envelope, last_number)


def _key_name(security: Security, kind: str) -> dict[str, Any]:
    return {
        "Kreditinstitutskennung": {"Länderkennzeichen": "280", "Kreditinstitutscode": security.bank_code},
        "Benutzerkennung": security.user_id,
        "Schlüsselart": kind,
        "Schlüsselnummer": 0,
        "Schlüsselversion": 0,
    }


def _encryption_head(security: Security, now: dt.datetime) -> dict[str, Any]:
    # Filler values as in [PINTAN] B.9.8, B.9.9 and the example F.2.2.
    return {
        "Sicherheitsprofil": {"Sicherheitsverfahren, Code": "PIN", "Version des Sicherheitsverfahrens": security.profile_version},
        "Sicherheitsfunktion, kodiert": "998",
        "Rolle des Sicherheitslieferanten, kodiert": "1",
        "Sicherheitsidentifikation, Details": {"Bezeichner für Sicherheitspartei": "2", "Identifizierung der Partei": security.system_id},
        "Sicherheitsdatum und -uhrzeit": {"Datum- und Zeitbezeichner, kodiert": "1", "Datum": now.date(), "Uhrzeit": now.time()},
        "Verschlüsselungsalgorithmus": {
            "Verwendung des Verschlüsselungsalgorithmus, kodiert": "2",
            "Operationsmodus, kodiert": "2",
            "Verschlüsselungsalgorithmus, kodiert": "13",
            "Wert des Algorithmusparameters, Schlüssel": b"\x00" * 8,
            "Bezeichner für Algorithmusparameter, Schlüssel": "5",
            "Bezeichner für Algorithmusparameter, IV": "1",
        },
        "Schlüsselname": _key_name(security, "V"),
        "Komprimierungsfunktion": "0",
    }


def _signature_head(security: Security, now: dt.datetime, control_reference: str) -> dict[str, Any]:
    return {
        "Sicherheitsprofil": {"Sicherheitsverfahren, Code": "PIN", "Version des Sicherheitsverfahrens": security.profile_version},
        "Sicherheitsfunktion, kodiert": security.security_function,
        "Sicherheitskontrollreferenz": control_reference,
        "Bereich der Sicherheitsapplikation, kodiert": "1",
        "Rolle des Sicherheitslieferanten, kodiert": "1",
        "Sicherheitsidentifikation, Details": {"Bezeichner für Sicherheitspartei": "2", "Identifizierung der Partei": security.system_id},
        "Sicherheitsreferenznummer": 1,
        "Sicherheitsdatum und -uhrzeit": {"Datum- und Zeitbezeichner, kodiert": "1", "Datum": now.date(), "Uhrzeit": now.time()},
        "Hashalgorithmus": {"Verwendung des Hashalgorithmus, kodiert": "1", "Hashalgorithmus, kodiert": "999", "Bezeichner für Hashalgorithmusparameter": "1"},
        "Signaturalgorithmus": {"Verwendung des Signaturalgorithmus, kodiert": "6", "Signaturalgorithmus, kodiert": "10", "Operationsmodus, kodiert": "16"},
        "Schlüsselname": _key_name(security, "S"),
    }


def rueckmeldungen(codes: list[Code], with_element: bool) -> list[dict[str, Any]]:
    result = []
    for code in codes[:99]:
        entry: dict[str, Any] = {"Rückmeldungscode": code.code, "Rückmeldungstext": code.text}
        if with_element and code.element:
            entry["Bezugsdatenelement"] = code.element
        if code.params:
            entry["Rückmeldungsparameter"] = list(code.params[:10])
        result.append(entry)
    return result


def abort_message(abort: Abort, pointer: str) -> bytes:
    """[Formals] B.7.6: HNHBK, HIRMG, HNHBS; neither encrypted nor signed."""
    from .responses import from_finding, ok

    codes = [from_finding(abort.finding, pointer)]
    if abort.finding.rule.code != "9800":
        codes.append(ok("9800"))
    segment = DataSegment(HIRMG2, {"Rückmeldung": rueckmeldungen(codes, False)}, None)
    number = abort.number if abort.number > 0 else 1
    reference = (abort.dialog_id or "0", number)
    inner = serialize([encode(segment.definition, 2, segment.values)])
    return _finish(abort.dialog_id or "0", number, reference, inner, 3)
