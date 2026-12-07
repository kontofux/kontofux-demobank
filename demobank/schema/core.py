"""Declarative definitions of data elements, groups and segments.

A segment version is declared once, as a table that mirrors the spec's own
format table, and that single table drives

* decoding a customer segment into named values (with validation findings),
* encoding a bank segment from named values,
* the element names shown in traces.

Values are plain Python data: a data element is ``str`` (text) or ``bytes``
(format ``bin``) or ``None``; a group is a ``dict`` keyed by the spec's element
names (or ``None`` when all its elements are empty); an element with
``count > 1`` is a ``list``.

Layout rules ([Formals] H.1.2, H.1.5; [Messages] B "Mehrfach verwendete
Elemente"): a group nested in a group always occupies its full width (it
must not be shortened), a repeated element occupies ``count`` positions
unless it is the last element of its syntactic unit, and trailing empty
elements may be truncated by the sender.
"""

from __future__ import annotations

import datetime as _dt
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from enum import Enum
from typing import Any

from .. import rules
from ..rules import Finding, Rule
from ..syntax import Atom, RawSegment

Value = Any  # str | bytes | dict[str, Value] | list[Value] | None


class Status(Enum):
    """[Formals] B.3.1: Muss, Kann, Optional? ("O"), Konditional, Nicht erlaubt."""

    M = "M"
    O = "O"  # noqa: E741 - the spec's own letter
    C = "C"
    N = "N"


M, O, C, N = Status.M, Status.O, Status.C, Status.N  # noqa: E741  # the spec's status letters


# --------------------------------------------------------------------------
# Formats ([Formals] B.4)
# --------------------------------------------------------------------------

_DIGITS = re.compile(r"[0-9]+")
_FLOAT = re.compile(r"(0|[1-9][0-9]*),([0-9]*)")


@dataclass(frozen=True)
class Fmt:
    """A data element format: kind plus length ("..n" = max, exact otherwise)."""

    kind: str
    length: int | None = None
    exact: bool = False
    values: tuple[str, ...] = ()

    def label(self) -> str:
        if self.length is None:
            size = "#"
        else:
            size = f"{'' if self.exact else '..'}{self.length}"
        return f"{self.kind} {size}"

    def check(self, value: str | bytes) -> tuple[Rule, str] | None:
        """Returns the violated rule and a detail, or None if valid."""
        if self.kind == "bin":
            if self.length is not None and len(value) > self.length:
                return rules.DE_TOO_LONG, f"{len(value)} bytes, at most {self.length} allowed"
            return None
        assert isinstance(value, str)
        if value != value.strip(" "):
            return rules.DE_TRIMMED, f"value {value!r} has leading or trailing blanks"
        if self.length is not None:
            size = len(value)
            if size > self.length:
                return rules.DE_TOO_LONG, f"{size} characters, {'exactly' if self.exact else 'at most'} {self.length} allowed"
            if self.exact and size < self.length:
                return rules.DE_TOO_SHORT, f"{size} characters, exactly {self.length} required"
        problem = _FORMAT_CHECKS.get(self.kind, _check_an)(value)
        if problem:
            return rules.DE_FORMAT, f"{problem} (format {self.label()})"
        if self.values and value not in self.values:
            return rules.DE_VALUE, f"value {value!r} not in {', '.join(self.values)}"
        return None


def _check_an(value: str) -> str | None:
    if "\r" in value or "\n" in value:
        return "CR/LF not allowed in format an"
    return None


def _check_txt(value: str) -> str | None:
    return None


def _check_num(value: str) -> str | None:
    if not _DIGITS.fullmatch(value):
        return f"{value!r} is not numeric"
    if len(value) > 1 and value[0] == "0":
        return f"{value!r} has leading zeros (format num)"
    return None


def _check_dig(value: str) -> str | None:
    return None if _DIGITS.fullmatch(value) else f"{value!r} is not a digit string"


def _check_float(value: str) -> str | None:
    match = _FLOAT.fullmatch(value)
    if not match:
        return f"{value!r} is not a FinTS float (digits, mandatory comma, no leading zeros)"
    if match.group(2).endswith("0"):
        return f"{value!r} has trailing zeros after the comma"
    return None


def _check_jn(value: str) -> str | None:
    return None if value in ("J", "N") else f"{value!r} is not J or N"


def _check_dat(value: str) -> str | None:
    try:
        _dt.datetime.strptime(value, "%Y%m%d")
    except ValueError:
        return f"{value!r} is not a valid date YYYYMMDD"
    return None if len(value) == 8 else f"{value!r} is not a valid date YYYYMMDD"


def _check_vdat(value: str) -> str | None:
    if not (len(value) == 8 and value.isdigit() and 1 <= int(value[4:6]) <= 12 and 1 <= int(value[6:]) <= 31):
        return f"{value!r} is not a virtual date YYYYMMDD"
    return None


def _check_tim(value: str) -> str | None:
    try:
        _dt.datetime.strptime(value, "%H%M%S")
    except ValueError:
        return f"{value!r} is not a valid time hhmmss"
    return None if len(value) == 6 else f"{value!r} is not a valid time hhmmss"


def _check_cur(value: str) -> str | None:
    return None if re.fullmatch(r"[A-Z]{3}", value) else f"{value!r} is not an ISO 4217 currency code"


_FORMAT_CHECKS: dict[str, Callable[[str], str | None]] = {
    "an": _check_an,
    "txt": _check_txt,
    "id": _check_an,
    "code": _check_an,
    "num": _check_num,
    "dig": _check_dig,
    "float": _check_float,
    "wrt": _check_float,
    "jn": _check_jn,
    "dat": _check_dat,
    "vdat": _check_vdat,
    "tim": _check_tim,
    "ctr": _check_dig,
    "cur": _check_cur,
}


def an(length: int | None = None, exact: bool = False) -> Fmt:
    return Fmt("an", length, exact)


def txt(length: int | None = None) -> Fmt:
    return Fmt("txt", length)


def num(length: int | None = None, exact: bool = False) -> Fmt:
    return Fmt("num", length, exact)


def dig(length: int | None = None, exact: bool = False) -> Fmt:
    return Fmt("dig", length, exact)


def code(length: int | None = None, *values: str, exact: bool = False) -> Fmt:
    return Fmt("code", length, exact, tuple(values))


def bin_(length: int | None = None) -> Fmt:
    return Fmt("bin", length)


ID = Fmt("id", 30)
JN = Fmt("jn", 1, True)
DAT = Fmt("dat", 8, True)
VDAT = Fmt("vdat", 8, True)
TIM = Fmt("tim", 6, True)
CTR = Fmt("ctr", 3, True)
CUR = Fmt("cur", 3, True)
WRT = Fmt("wrt", 15)
FLOAT = Fmt("float", 15)
BIN = Fmt("bin")


# --------------------------------------------------------------------------
# Elements, groups, segments
# --------------------------------------------------------------------------

Condition = Callable[[Mapping[str, Value]], Status]


@dataclass(frozen=True)
class Group:
    """A data element group or a multiply used element ("MVE")."""

    name: str
    fields: tuple[Field, ...]
    ref: str = ""

    @property
    def width(self) -> int:
        return sum(f.width * f.count for f in self.fields)


@dataclass(frozen=True)
class Field:
    """One row of a spec format table.

    ``when`` decides the effective status of a conditional (``C``) element
    from the values decoded so far (siblings and, via ``"^"``, the segment);
    without it a ``C`` element is treated like ``O``. ``note`` keeps the
    spec's restriction text for traces and documentation.
    """

    name: str
    type: Fmt | Group
    status: Status = M
    count: int = 1
    when: Condition | None = None
    note: str = ""

    @property
    def width(self) -> int:
        return self.type.width if isinstance(self.type, Group) else 1

    @property
    def is_group(self) -> bool:
        return isinstance(self.type, Group)


def de(name: str, fmt: Fmt, status: Status = M, count: int = 1, when: Condition | None = None, note: str = "") -> Field:
    return Field(name, fmt, status, count, when, note)


def deg(name: str, group: Group, status: Status = M, count: int = 1, when: Condition | None = None, note: str = "") -> Field:
    return Field(name, group, status, count, when, note)


def group(name: str, *fields: Field, ref: str = "") -> Group:
    return Group(name, tuple(fields), ref)


@dataclass(frozen=True)
class SegmentDef:
    code: str
    version: int
    name: str
    ref: str
    fields: tuple[Field, ...]
    sender: str = "K"  # K = customer, I = bank ([Formals] "Sender")
    tan_segment: bool = field(default=False, compare=False)

    @property
    def key(self) -> tuple[str, int]:
        return (self.code, self.version)


def segment(code: str, version: int, name: str, ref: str, *fields: Field, sender: str = "K") -> SegmentDef:
    return SegmentDef(code, version, name, ref, tuple(fields), sender)


# Conditions -----------------------------------------------------------------


def required_if(name: str, *values: str, otherwise: Status = N, note: str = "") -> Condition:
    """``M`` if the sibling/segment element ``name`` has one of ``values``."""

    def condition(scope: Mapping[str, Value]) -> Status:
        return M if lookup(scope, name) in values else otherwise

    return condition


def allowed_if(name: str, *values: str, otherwise: Status = N) -> Condition:
    """``O`` if ``name`` has one of ``values``, else ``otherwise``."""

    def condition(scope: Mapping[str, Value]) -> Status:
        return O if lookup(scope, name) in values else otherwise

    return condition


def lookup(scope: Mapping[str, Value], path: str) -> Value:
    """Reads ``"a/b"`` paths in decoded values."""
    value: Value = scope
    for part in path.split("/"):
        if not isinstance(value, Mapping):
            return None
        value = value.get(part)
    return value


# --------------------------------------------------------------------------
# Decoding customer segments
# --------------------------------------------------------------------------


@dataclass
class Decoded:
    definition: SegmentDef
    number: int
    values: dict[str, Value]
    findings: list[Finding]
    raw: RawSegment

    def __getitem__(self, name: str) -> Value:
        return lookup(self.values, name)

    def get(self, name: str, default: Value = None) -> Value:
        value = lookup(self.values, name)
        return default if value is None else value

    @property
    def label(self) -> str:
        return f"{self.definition.code}:{self.definition.version}"


class _Cursor:
    def __init__(self, atoms: list[Atom]) -> None:
        self.atoms = atoms
        self.pos = 0

    def take(self) -> Atom | None:
        atom = self.atoms[self.pos] if self.pos < len(self.atoms) else None
        self.pos += 1
        return atom

    @property
    def remaining(self) -> int:
        return max(0, len(self.atoms) - self.pos)


class _Decoder:
    def __init__(self, definition: SegmentDef, number: int) -> None:
        self.definition = definition
        self.number = number
        self.findings: list[Finding] = []

    def finding(self, rule: Rule, path: list[str], position: str, detail: str) -> None:
        location = f"{self.definition.code}:{self.definition.version} #{self.number} › {' › '.join(path)}"
        self.findings.append(Finding(rule, detail, location, self.number, position))

    # Top level: one '+' slot per data element (or per occurrence).
    def decode(self, raw: RawSegment) -> dict[str, Value]:
        slots = raw.elements[1:]
        values: dict[str, Value] = {}
        index = 0
        fields = self.definition.fields
        for i, f in enumerate(fields):
            last = i == len(fields) - 1
            if f.count == 1:
                slot = slots[index] if index < len(slots) else []
                values[f.name] = self._slot(f, slot, [f.name], str(index + 2))
                index += 1
                continue
            occurrences = len(slots) - index if last else f.count
            if last and occurrences > f.count:
                self.finding(rules.DE_TOO_MANY, [f.name], str(index + 2 + f.count), f"{occurrences} occurrences, at most {f.count}")
            items = []
            for n in range(max(0, min(occurrences, f.count))):
                slot = slots[index + n] if index + n < len(slots) else []
                item = self._slot(f, slot, [f"{f.name}[{n + 1}]"], str(index + 2 + n))
                if item is not None:
                    items.append(item)
            values[f.name] = items
            index += f.count if not last else max(occurrences, 0)
        if index < len(slots) and any(not a.empty for s in slots[index:] for a in s):
            self.finding(rules.DE_EXTRA, ["(end)"], str(index + 2), f"{len(slots) - index} data element(s) after the last defined one")
        self._statuses(fields, values, values, [], "")
        return values

    def _slot(self, f: Field, atoms: list[Atom], path: list[str], position: str) -> Value:
        if isinstance(f.type, Group):
            cursor = _Cursor(atoms)
            value = self._group(f.type, cursor, path, position, tail=True)
            if cursor.remaining and any(not a.empty for a in atoms[cursor.pos :]):
                self.finding(rules.DE_EXTRA, path, position, f"{cursor.remaining} group element(s) more than {f.type.name} defines")
            return value
        if len(atoms) > 1 and any(not a.empty for a in atoms[1:]):
            self.finding(rules.DE_EXTRA, path, position, f"data element has {len(atoms)} group elements, expected 1")
        return self._atom(f, atoms[0] if atoms else None, path, position)

    def _group(self, g: Group, cursor: _Cursor, path: list[str], position: str, tail: bool) -> Value:
        values: dict[str, Value] = {}
        for i, f in enumerate(g.fields):
            last = tail and i == len(g.fields) - 1
            sub_position = f"{position},{cursor.pos + 1}"
            if f.count == 1:
                values[f.name] = self._one(f, cursor, path + [f.name], sub_position, last)
                continue
            items = []
            n = 0
            while n < f.count and (not last or cursor.remaining):
                item = self._one(f, cursor, path + [f"{f.name}[{n + 1}]"], sub_position, last and n == f.count - 1)
                if item is not None:
                    items.append(item)
                n += 1
            if last and cursor.remaining and any(not a.empty for a in cursor.atoms[cursor.pos :]):
                self.finding(rules.DE_TOO_MANY, path + [f.name], sub_position, f"more than {f.count} occurrences")
            values[f.name] = items
        return values if any(v not in (None, []) for v in values.values()) else None

    def _one(self, f: Field, cursor: _Cursor, path: list[str], position: str, tail: bool) -> Value:
        if isinstance(f.type, Group):
            return self._group(f.type, cursor, path, position, tail)
        return self._atom(f, cursor.take(), path, position)

    def _atom(self, f: Field, atom: Atom | None, path: list[str], position: str) -> Value:
        assert isinstance(f.type, Fmt)
        if atom is None or atom.empty:
            return None
        if f.type.kind == "bin":
            if not atom.binary:
                self.finding(rules.DE_BINARY, path, position, "format bin requires binary data '@len@...'")
            value: str | bytes = atom.value
        else:
            if atom.binary:
                self.finding(rules.DE_BINARY, path, position, f"binary data in a {f.type.kind} element")
            value = atom.value.decode("latin-1")
        problem = f.type.check(value)
        if problem:
            self.finding(problem[0], path, position, problem[1])
        return value

    def _statuses(self, fields: tuple[Field, ...], scope: dict[str, Value], segment: dict[str, Value], path: list[str], position: str) -> None:
        for f in fields:
            value = scope.get(f.name)
            status = f.status
            if status is C and f.when is not None:
                status = f.when({**segment, **scope, "^": segment})
            empty = value is None or value == []
            where = path + [f.name]
            if status is M and empty:
                hint = f" ({f.note})" if f.note else ""
                self.finding(rules.DE_MISSING, where, position, f"'{f.name}' is mandatory{hint}")
            elif status is N and not empty:
                hint = f" ({f.note})" if f.note else ""
                self.finding(rules.DE_NOT_ALLOWED, where, position, f"'{f.name}' must not be present{hint}")
            if isinstance(f.type, Group) and not empty:
                for item in value if isinstance(value, list) else [value]:
                    if isinstance(item, dict):  # an omitted repetition (None) has nothing to check
                        self._statuses(f.type.fields, item, segment, where, position)


def decode(definition: SegmentDef, raw: RawSegment) -> Decoded:
    try:
        number = int(raw.number)
    except ValueError:
        number = 0
    decoder = _Decoder(definition, number)
    values = decoder.decode(raw)
    return Decoded(definition, number, values, decoder.findings, raw)


# --------------------------------------------------------------------------
# Encoding bank segments
# --------------------------------------------------------------------------


class EncodeError(ValueError):
    """The server tried to send something its own definitions forbid (a bug)."""


def to_text(fmt: Fmt, value: Value) -> str | bytes:
    """Converts Python values to their wire representation for ``fmt``."""
    if isinstance(value, bool):
        return "J" if value else "N"
    if isinstance(value, bytes):
        return value
    if isinstance(value, Decimal):
        return format_float(value)
    if isinstance(value, _dt.datetime):
        return value.strftime("%H%M%S") if fmt.kind == "tim" else value.strftime("%Y%m%d")
    if isinstance(value, _dt.date):
        return value.strftime("%Y%m%d")
    if isinstance(value, _dt.time):
        return value.strftime("%H%M%S")
    return str(value)


def format_float(value: Decimal) -> str:
    """[Formals] B.4.1 float: comma mandatory, trailing zeros removed."""
    sign = "-" if value < 0 else ""
    text = f"{abs(value):f}"
    whole, _, frac = text.partition(".")
    return f"{sign}{int(whole)},{frac.rstrip('0')}"


def parse_float(text: str) -> Decimal:
    try:
        return Decimal(text.replace(",", "."))
    except InvalidOperation as exc:
        raise ValueError(f"not a FinTS float: {text!r}") from exc


def encode(definition: SegmentDef, number: int, values: Mapping[str, Value], reference: int | None = None) -> list[list[Atom]]:
    header = [Atom(definition.code.encode()), Atom(str(number).encode()), Atom(str(definition.version).encode())]
    if reference is not None:
        header.append(Atom(str(reference).encode()))
    elements: list[list[Atom]] = [header]
    fields = definition.fields
    for i, f in enumerate(fields):
        value = values.get(f.name)
        last = i == len(fields) - 1
        _require(definition, f, value)
        if f.count == 1:
            elements.append(_encode_slot(definition, f, value))
            continue
        items = list(value or [])
        if len(items) > f.count:
            raise EncodeError(f"{definition.code}:{definition.version} {f.name}: {len(items)} > {f.count}")
        for item in items:
            elements.append(_encode_slot(definition, f, item))
        if not last:
            elements.extend([] for _ in range(f.count - len(items)))
    return elements


def _require(definition: SegmentDef, f: Field, value: Value) -> None:
    if f.status is M and (value is None or value == []):
        raise EncodeError(f"{definition.code}:{definition.version}: mandatory '{f.name}' missing")


def _encode_slot(definition: SegmentDef, f: Field, value: Value) -> list[Atom]:
    if isinstance(f.type, Group):
        atoms: list[Atom] = []
        _encode_group(definition, f.type, value, atoms, tail=True)
        return atoms
    return [_encode_atom(definition, f, value)]


def _encode_group(definition: SegmentDef, g: Group, value: Value, out: list[Atom], tail: bool) -> None:
    value = value or {}
    for i, f in enumerate(g.fields):
        last = tail and i == len(g.fields) - 1
        item_value = value.get(f.name)
        if item_value not in (None, []):
            _require(definition, f, item_value)
        items = item_value if f.count > 1 else [item_value]
        items = list(items or [])
        if len(items) > f.count:
            raise EncodeError(f"{definition.code}:{definition.version} {g.name}/{f.name}: too many occurrences")
        padded = items if last else items + [None] * (f.count - len(items))
        for item in padded:
            if isinstance(f.type, Group):
                _encode_group(definition, f.type, item, out, tail=last)
            else:
                out.append(_encode_atom(definition, f, item))


def _encode_atom(definition: SegmentDef, f: Field, value: Value) -> Atom:
    assert isinstance(f.type, Fmt)
    if value is None:
        return Atom(b"")
    wire = to_text(f.type, value)
    if f.type.kind == "bin" and isinstance(wire, str):
        wire = wire.encode("latin-1")
    problem = f.type.check(wire)
    if problem:
        raise EncodeError(f"{definition.code}:{definition.version} '{f.name}': {problem[1]}")
    if isinstance(wire, bytes):
        return Atom(wire, binary=True)
    return Atom(wire.encode("latin-1"))
