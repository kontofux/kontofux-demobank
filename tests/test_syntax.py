"""Wire syntax ([Formals] H.1)."""

from __future__ import annotations

import random
import unittest

from demobank.syntax import Atom, SyntaxProblem, escape, parse, serialize_segment


class EscapingTest(unittest.TestCase):
    def test_formals_h13_examples(self) -> None:
        self.assertEqual(escape("Taschengeld für Hans + Franz".encode("latin-1")), "Taschengeld für Hans ?+ Franz".encode("latin-1"))
        self.assertEqual(escape(b"Ist das so richtig??"), b"Ist das so richtig????")

    def test_every_syntax_character_is_released(self) -> None:
        self.assertEqual(escape(b"a+b:c'd?e@f"), b"a?+b?:c?'d??e?@f")

    def test_escaped_values_parse_back(self) -> None:
        (segment,) = parse(b"HKXYZ:1:1+" + escape(b"a+b:c'd?e@f") + b"'")
        self.assertEqual(segment.elements[1][0].value, b"a+b:c'd?e@f")


class StructureTest(unittest.TestCase):
    def test_groups_and_elements(self) -> None:
        (segment,) = parse(b"HKSAL:3:7+DE12:BIC+N'")
        self.assertEqual(segment.code, "HKSAL")
        self.assertEqual(segment.number, "3")
        self.assertEqual(segment.version, "7")
        self.assertEqual([a.value for a in segment.elements[1]], [b"DE12", b"BIC"])

    def test_omitted_elements_formals_h15_example_1(self) -> None:
        (segment,) = parse(b"HKXYZ:1:1+A+B+++C+D+E'")
        self.assertEqual([e[0].value for e in segment.elements[1:]], [b"A", b"B", b"", b"", b"C", b"D", b"E"])

    def test_offsets_point_into_the_message(self) -> None:
        data = b"HNHBS:5:1+3'HKEND:6:1+X'"
        segments = parse(data)
        atom = segments[1].elements[1][0]
        self.assertEqual(data[atom.offset : atom.offset + 1], b"X")

    def test_serialiser_truncates_trailing_empty_elements(self) -> None:
        elements = [[Atom(b"HKXYZ"), Atom(b"1"), Atom(b"1")], [Atom(b"A"), Atom(b""), Atom(b"")], [Atom(b"")], [Atom(b"")]]
        self.assertEqual(serialize_segment(elements), b"HKXYZ:1:1+A'")


class BinaryTest(unittest.TestCase):
    def test_binary_data_is_not_interpreted(self) -> None:
        (segment,) = parse(b"HNVSD:999:1+@5@a'+:?'")
        atom = segment.elements[1][0]
        self.assertTrue(atom.binary)
        self.assertEqual(atom.value, b"a'+:?")

    def test_binary_serialises_with_length(self) -> None:
        elements = [[Atom(b"HNVSD"), Atom(b"999"), Atom(b"1")], [Atom(b"x'y", binary=True)]]
        self.assertEqual(serialize_segment(elements), b"HNVSD:999:1+@3@x'y'")

    def test_too_long_binary_length_is_reported(self) -> None:
        with self.assertRaises(SyntaxProblem) as caught:
            parse(b"HNVSD:999:1+@50@abc'")
        self.assertEqual(caught.exception.kind, "binary-length")

    def test_binary_length_too_short_is_reported(self) -> None:
        with self.assertRaises(SyntaxProblem) as caught:
            parse(b"HNVSD:999:1+@2@abc'")
        self.assertEqual(caught.exception.kind, "binary-length")


class ErrorTest(unittest.TestCase):
    def test_unterminated_segment(self) -> None:
        with self.assertRaises(SyntaxProblem) as caught:
            parse(b"HKEND:2:1+X")
        self.assertEqual(caught.exception.kind, "unterminated")

    def test_release_character_at_end(self) -> None:
        with self.assertRaises(SyntaxProblem) as caught:
            parse(b"HKEND:2:1+X?")
        self.assertEqual(caught.exception.kind, "release-at-end")

    def test_unescaped_binary_marker(self) -> None:
        with self.assertRaises(SyntaxProblem) as caught:
            parse(b"HKEND:2:1+a@b'")
        self.assertEqual(caught.exception.kind, "unescaped-binary-marker")

    def test_mutated_messages_never_crash(self) -> None:
        """Seeded mutation: every input either parses or raises SyntaxProblem."""
        base = b"HNHBK:1:3+000000000100+300+0+1'HKIDN:2:2+280:12345678+u+0+1'HNVSD:999:1+@4@ab'c'HNHBS:3:1+1'"
        rng = random.Random(4711)
        for _ in range(2000):
            data = bytearray(base)
            for _ in range(rng.randint(1, 4)):
                position = rng.randrange(len(data))
                data[position] = rng.choice(b"+:'?@0123456789aZ")
            try:
                parse(bytes(data))
            except SyntaxProblem:
                pass


if __name__ == "__main__":
    unittest.main()
