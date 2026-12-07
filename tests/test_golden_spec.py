"""Golden segments: each must parse, decode against the definition of its
segment version with exactly the expected findings, and serialise back to
the same bytes.

``golden/synthetic_examples.txt`` was written for this project and always
runs. ``golden/spec_examples.txt`` holds the specification's own examples
([Formals] H.2, [PINTAN] B.8.1, F.2); it is local-only and its tests are
skipped where it is absent (``tests/golden_util.py``)."""

from __future__ import annotations

import unittest

from demobank.envelope import Unknown, unwrap
from demobank.schema import default_registry
from demobank.schema.core import decode, encode
from demobank.syntax import parse, serialize_segment
from tests.golden_util import GOLDEN, Example, load_examples, load_local_spec_examples

REGISTRY = default_registry()


def assert_expected_findings(case: unittest.TestCase, examples: list[Example]) -> None:
    for example in examples:
        with case.subTest(example.ref):
            (raw,) = parse(example.data)
            definition = REGISTRY.find(raw.code, int(raw.version))
            case.assertIsNotNone(definition, f"{raw.code}:{raw.version} not defined")
            decoded = decode(definition, raw)
            case.assertEqual({f.rule.id for f in decoded.findings}, set(example.expect), [f.describe() for f in decoded.findings])


def assert_valid_round_trip(case: unittest.TestCase, examples: list[Example]) -> None:
    for example in examples:
        if example.expect:
            continue
        with case.subTest(example.ref):
            (raw,) = parse(example.data)
            definition = REGISTRY.find(raw.code, int(raw.version))
            decoded = decode(definition, raw)
            reference = int(raw.elements[0][3].value) if len(raw.elements[0]) > 3 else None
            again = serialize_segment(encode(definition, decoded.number, decoded.values, reference))
            case.assertEqual(again, example.data)


class SyntheticExamplesTest(unittest.TestCase):
    def test_examples_decode_with_expected_findings(self) -> None:
        examples = load_examples(GOLDEN / "synthetic_examples.txt")
        self.assertGreaterEqual(len(examples), 15)
        assert_expected_findings(self, examples)

    def test_valid_examples_round_trip_byte_identical(self) -> None:
        assert_valid_round_trip(self, load_examples(GOLDEN / "synthetic_examples.txt"))


class SpecExamplesTest(unittest.TestCase):
    def test_examples_decode_with_expected_findings(self) -> None:
        examples = load_local_spec_examples("spec_examples.txt")
        self.assertGreaterEqual(len(examples), 15)
        assert_expected_findings(self, examples)

    def test_valid_examples_round_trip_byte_identical(self) -> None:
        assert_valid_round_trip(self, load_local_spec_examples("spec_examples.txt"))


class MessageFrameTest(unittest.TestCase):
    """[PINTAN] F.2.2: a one-step dialog initialisation, synthetic values."""

    def build(self) -> bytes:
        inner = (
            b"HNSHK:2:4+PIN:1+999+5309172+1+1+1::DEMOSYS0001+1+1:20261207:093015+1:999:1+6:10:16+280:99912345:alice:S:0:0'"
            b"HKIDN:3:2+280:99912345+alice+DEMOSYS0001+1'"
            b"HKVVB:4:3+0+0+1+DEMOPRODUCT0001+1.4'"
            b"HNSHA:5:2+5309172++24680'"
        )
        middle = (
            b"HNVSK:998:3+PIN:1+998+1+1::DEMOSYS0001+1:20261207:093015+2:2:13:@8@" + bytes(8) + b":5:1+280:99912345:alice:V:0:0+0'"
            + b"HNVSD:999:1+@" + str(len(inner)).encode() + b"@" + inner + b"'"
        )
        trailer = b"HNHBS:6:1+1'"
        size = len(b"HNHBK:1:3+000000000000+300+0+1'") + len(middle) + len(trailer)
        return f"HNHBK:1:3+{size:012d}+300+0+1'".encode() + middle + trailer

    def test_frame_and_envelope_are_accepted(self) -> None:
        incoming = unwrap(self.build(), REGISTRY)
        labels = [s.label if not isinstance(s, Unknown) else f"{s.code}:{s.version}?" for s in incoming.segments]
        self.assertEqual(labels, ["HNSHK:4", "HKIDN:2", "HKVVB:3", "HNSHA:2"])
        self.assertEqual(incoming.encryption["Sicherheitsfunktion, kodiert"], "998")

    def test_pin_is_located_for_masking(self) -> None:
        raw = self.build()
        incoming = unwrap(raw, REGISTRY)
        (start, length), = incoming.secret_ranges
        self.assertEqual(raw[start : start + length], b"24680")


if __name__ == "__main__":
    unittest.main()
