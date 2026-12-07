"""Conformance per segment, generated from every definition in the registry.

For each customer segment version: a minimal valid instance decodes without
errors; dropping any mandatory element gives DE-01 (9160); an over-long
element gives DE-03 (9140); a non-numeric value in a num element gives
DE-05 (9130); an extra element gives DE-09 (9110). For each bank segment
version: encode -> serialise -> parse -> decode round-trips with the same
values ([Formals] B.3, B.4, H.1).
"""

from __future__ import annotations

import unittest
from typing import Any

from demobank.schema import default_registry
from demobank.schema.core import Fmt, Group, M, SegmentDef, Status, decode, encode
from demobank.syntax import parse, serialize_segment

REGISTRY = default_registry()
SAMPLES = {"an": "A", "txt": "T", "id": "X1", "num": "1", "dig": "1", "float": "1,", "wrt": "1,", "jn": "J",
           "dat": "20261204", "vdat": "20261231", "tim": "120000", "ctr": "280", "cur": "EUR", "code": "1"}
CONDITIONAL = {"DE-01", "DE-02"}  # findings that minimal instances may raise through C elements


def sample(fmt: Fmt) -> Any:
    if fmt.kind == "bin":
        return b"\x00'@"
    if fmt.values:
        return fmt.values[0]
    value = SAMPLES[fmt.kind]
    if fmt.exact and fmt.length and len(value) != fmt.length:
        value = (value * fmt.length)[: fmt.length] if fmt.kind not in ("num",) else "1" + "0" * (fmt.length - 1)
    return value


def minimal(fields: tuple[Any, ...], everything: bool = False) -> dict[str, Any]:
    values: dict[str, Any] = {}
    for f in fields:
        if f.status is not M and not everything:
            continue
        if f.status is Status.N:
            continue
        item = minimal(f.type.fields, everything) if isinstance(f.type, Group) else sample(f.type)
        values[f.name] = [item] if f.count > 1 else item
    return values


def wire(definition: SegmentDef, values: dict[str, Any]) -> bytes:
    return serialize_segment(encode(definition, 3, values))


def rules_of(definition: SegmentDef, data: bytes) -> set[str]:
    (raw,) = parse(data)
    return {f.rule.id for f in decode(definition, raw).findings}


CUSTOMER = [d for d in REGISTRY if d.sender == "K"]
BANK = [d for d in REGISTRY if d.sender == "I"]


class CustomerSegmentTest(unittest.TestCase):
    def test_registry_covers_v1_scope(self) -> None:
        for code, version in [("HKIDN", 2), ("HKVVB", 3), ("HKSYN", 3), ("HKEND", 1), ("HKTAN", 6), ("HKTAN", 7), ("HKTAB", 5),
                              ("HKSPA", 3), ("HKSAL", 7), ("HKSAL", 8), ("HKKAZ", 7), ("HKCAZ", 1), ("HKCCS", 1), ("HKIPZ", 2),
                              ("HKIPS", 1), ("HKCSE", 1), ("HKCSB", 2), ("HKCSL", 1), ("HKCDE", 1), ("HKCDB", 1), ("HKCDN", 1),
                              ("HKCDL", 1), ("HKVPP", 1), ("HKVPA", 1)]:
            self.assertIsNotNone(REGISTRY.find(code, version), f"{code}:{version}")

    def test_minimal_instance_is_valid(self) -> None:
        for definition in CUSTOMER:
            with self.subTest(f"{definition.code}:{definition.version}"):
                self.assertLessEqual(rules_of(definition, wire(definition, minimal(definition.fields))), CONDITIONAL)

    def test_missing_mandatory_element_is_9160(self) -> None:
        for definition in CUSTOMER:
            base = minimal(definition.fields)
            for name in [f.name for f in definition.fields if f.status is M]:
                with self.subTest(f"{definition.code}:{definition.version} without {name}"):
                    values = dict(base)
                    del values[name]
                    elements = encode_lenient(definition, values)
                    self.assertIn("DE-01", rules_of(definition, elements))

    def test_too_long_element_is_9140(self) -> None:
        for definition in CUSTOMER:
            for f in definition.fields:
                if isinstance(f.type, Fmt) and f.count == 1 and f.type.kind in ("an", "id") and f.type.length and not f.type.values:
                    with self.subTest(f"{definition.code}:{definition.version} {f.name}"):
                        values = minimal(definition.fields, everything=True)
                        values[f.name] = "A" * (f.type.length + 1)
                        self.assertIn("DE-03", rules_of(definition, encode_lenient(definition, values)))

    def test_non_numeric_value_is_9130(self) -> None:
        for definition in CUSTOMER:
            for f in definition.fields:
                if isinstance(f.type, Fmt) and f.count == 1 and f.type.kind == "num" and not f.type.values:
                    with self.subTest(f"{definition.code}:{definition.version} {f.name}"):
                        values = minimal(definition.fields, everything=True)
                        values[f.name] = "1A"
                        self.assertIn("DE-05", rules_of(definition, encode_lenient(definition, values)))

    def test_extra_element_is_9110(self) -> None:
        for definition in CUSTOMER:
            if definition.fields and definition.fields[-1].count > 1:
                continue  # a trailing repeated element absorbs extra occurrences (DE-07 instead)
            with self.subTest(f"{definition.code}:{definition.version}"):
                values = minimal(definition.fields, everything=True)
                data = wire(definition, values)
                slots = sum(f.count for f in definition.fields[:-1]) + 1  # repeated elements are padded ([Formals] H.1.5)
                filled = data[:-1] + b"+" * (1 + slots - data.count(b"+")) + b"EXTRA'"
                self.assertIn("DE-09", rules_of(definition, filled))


def encode_lenient(definition: SegmentDef, values: dict[str, Any]) -> bytes:
    """Encodes values even if they break the definition (to test the decoder)."""
    relaxed = SegmentDef(definition.code, definition.version, definition.name, definition.ref,
                         tuple(_relax(f) for f in definition.fields), definition.sender)
    return wire(relaxed, values)


def _relax(f: Any) -> Any:
    from dataclasses import replace

    kind = f.type
    if isinstance(kind, Group):
        kind = Group(kind.name, tuple(_relax(x) for x in kind.fields), kind.ref)
    else:
        kind = Fmt("txt" if kind.kind != "bin" else "bin")
    return replace(f, type=kind, status=Status.O)


class BankSegmentTest(unittest.TestCase):
    def test_full_instance_round_trips(self) -> None:
        for definition in BANK:
            with self.subTest(f"{definition.code}:{definition.version}"):
                values = minimal(definition.fields, everything=True)
                data = wire(definition, values)
                (raw,) = parse(data)
                decoded = decode(definition, raw)
                self.assertLessEqual({f.rule.id for f in decoded.findings}, CONDITIONAL, [f.describe() for f in decoded.findings])
                self.assertEqual(serialize_segment(encode(definition, 3, decoded.values)), data)


if __name__ == "__main__":
    unittest.main()
