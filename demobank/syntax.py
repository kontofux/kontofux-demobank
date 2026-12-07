"""FinTS 3.0 wire syntax: bytes <-> raw segments.

Implements [Formals] H.1 (syntax characters, release character, binary data,
omission and truncation). The raw tree knows nothing about segment
definitions: a segment is a list of data elements separated by ``+``, each a
list of group data elements ("atoms") separated by ``:``. Mapping atoms to
named elements is the job of :mod:`demobank.schema`.

Every atom keeps its byte offset so diagnostics can point at it.
"""

from __future__ import annotations

from dataclasses import dataclass

DE_SEP = ord("+")
GD_SEP = ord(":")
SEG_END = ord("'")
RELEASE = ord("?")
BINARY = ord("@")
SYNTAX_CHARS = frozenset((DE_SEP, GD_SEP, SEG_END, RELEASE, BINARY))
MAX_BINARY_LENGTH_DIGITS = 9  # far above any message size the server accepts


@dataclass(frozen=True)
class Atom:
    """One group data element as it appears on the wire (unescaped)."""

    value: bytes
    binary: bool = False
    offset: int = 0

    @property
    def empty(self) -> bool:
        return not self.binary and not self.value


@dataclass
class RawSegment:
    """A segment: ``elements[0]`` is the segment header, the rest follow it."""

    elements: list[list[Atom]]
    offset: int = 0
    length: int = 0

    @property
    def code(self) -> str:
        return self._header_text(0)

    @property
    def number(self) -> str:
        return self._header_text(1)

    @property
    def version(self) -> str:
        return self._header_text(2)

    def _header_text(self, index: int) -> str:
        header = self.elements[0] if self.elements else []
        if index < len(header) and not header[index].binary:
            return header[index].value.decode("latin-1")
        return ""


class SyntaxProblem(Exception):
    """The byte stream violates [Formals] H.1. ``kind`` names the rule."""

    def __init__(self, kind: str, offset: int, detail: str) -> None:
        super().__init__(f"{detail} (byte {offset})")
        self.kind = kind
        self.offset = offset
        self.detail = detail


def parse(data: bytes, base_offset: int = 0) -> list[RawSegment]:
    """Splits a message (or the content of HNVSD) into raw segments.

    Raises :class:`SyntaxProblem` on the first violation. ``base_offset`` is
    added to all offsets (used for segments nested in HNVSD).
    """
    segments: list[RawSegment] = []
    pos = 0
    end = len(data)
    while pos < end:
        segment, pos = _parse_segment(data, pos, base_offset)
        segments.append(segment)
    return segments


def _parse_segment(data: bytes, start: int, base: int) -> tuple[RawSegment, int]:
    elements: list[list[Atom]] = []
    atoms: list[Atom] = []
    pos = start
    end = len(data)
    while True:
        atom, pos = _parse_atom(data, pos, base)
        atoms.append(atom)
        if pos >= end:
            raise SyntaxProblem(
                "unterminated", base + start, "segment is not terminated by the segment end character \"'\""
            )
        sep = data[pos]
        pos += 1
        if sep == GD_SEP:
            continue
        elements.append(atoms)
        atoms = []
        if sep == SEG_END:
            return RawSegment(elements, base + start, pos - start), pos
        # sep == DE_SEP: next data element


def _parse_atom(data: bytes, pos: int, base: int) -> tuple[Atom, int]:
    start = pos
    end = len(data)
    if pos < end and data[pos] == BINARY:
        return _parse_binary(data, pos, base)
    out = bytearray()
    while pos < end:
        byte = data[pos]
        if byte == RELEASE:
            if pos + 1 >= end:
                raise SyntaxProblem("release-at-end", base + pos, "release character '?' at the end of the data")
            out.append(data[pos + 1])
            pos += 2
            continue
        if byte in (DE_SEP, GD_SEP, SEG_END):
            break
        if byte == BINARY:
            raise SyntaxProblem(
                "unescaped-binary-marker",
                base + pos,
                "binary marker '@' inside a data element; outside binary data it must be escaped as '?@'",
            )
        out.append(byte)
        pos += 1
    return Atom(bytes(out), False, base + start), pos


def _parse_binary(data: bytes, pos: int, base: int) -> tuple[Atom, int]:
    start = pos
    pos += 1
    digits_start = pos
    while pos < len(data) and 0x30 <= data[pos] <= 0x39 and pos - digits_start < MAX_BINARY_LENGTH_DIGITS:
        pos += 1
    if pos == digits_start or pos >= len(data) or data[pos] != BINARY:
        raise SyntaxProblem("binary-header", base + start, "binary data must start with '@<length>@'")
    length = int(data[digits_start:pos])
    pos += 1
    if pos + length > len(data):
        raise SyntaxProblem(
            "binary-length",
            base + start,
            f"binary length @{length}@ exceeds the remaining {len(data) - pos} bytes",
        )
    value = data[pos : pos + length]
    pos += length
    if pos < len(data) and data[pos] not in (DE_SEP, GD_SEP, SEG_END):
        raise SyntaxProblem(
            "binary-length",
            base + pos,
            f"binary data of length {length} is not followed by a separator; the length is probably wrong",
        )
    return Atom(value, True, base + start), pos


def escape(value: bytes) -> bytes:
    """Escapes syntax characters with the release character ([Formals] H.1.3)."""
    if not any(b in SYNTAX_CHARS for b in value):
        return value
    out = bytearray()
    for byte in value:
        if byte in SYNTAX_CHARS:
            out.append(RELEASE)
        out.append(byte)
    return bytes(out)


def serialize_atom(atom: Atom) -> bytes:
    if atom.binary:
        return b"@%d@" % len(atom.value) + atom.value
    return escape(atom.value)


def serialize_segment(elements: list[list[Atom]]) -> bytes:
    """Serialises one segment, truncating trailing empty elements ([Formals] H.1.5)."""
    parts = [_trim(atoms) for atoms in elements]
    while len(parts) > 1 and not parts[-1]:
        parts.pop()
    return b"+".join(b":".join(serialize_atom(a) for a in atoms) for atoms in parts) + b"'"


def _trim(atoms: list[Atom]) -> list[Atom]:
    end = len(atoms)
    while end > 0 and atoms[end - 1].empty:
        end -= 1
    return atoms[:end]


def serialize(segments: list[list[list[Atom]]]) -> bytes:
    return b"".join(serialize_segment(s) for s in segments)
