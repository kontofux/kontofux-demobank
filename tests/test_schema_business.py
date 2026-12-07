"""Tests for the business-transaction segment definitions (schema/business.py)."""

from __future__ import annotations

import datetime as dt
import unittest
from decimal import Decimal

from demobank.schema import business
from demobank.schema.core import SegmentDef, decode, encode
from demobank.syntax import parse, serialize_segment
from tests.golden_util import GOLDEN, Example, load_examples, load_local_spec_examples

DEFINITIONS = {d.key: d for d in business.SEGMENTS}


def decode_one(wire: bytes) -> tuple[dict, set[str]]:
    segments = parse(wire)
    assert len(segments) == 1, f"expected one segment, got {len(segments)}"
    raw = segments[0]
    definition = DEFINITIONS[(raw.code, int(raw.version))]
    decoded = decode(definition, raw)
    return decoded.values, {f.rule.id for f in decoded.findings}


class SegmentTableTest(unittest.TestCase):
    def test_no_duplicate_code_and_version(self) -> None:
        keys = [d.key for d in business.SEGMENTS]
        self.assertEqual(len(keys), len(set(keys)), "duplicate (code, version)")

    def test_all_entries_are_segment_definitions(self) -> None:
        for definition in business.SEGMENTS:
            self.assertIsInstance(definition, SegmentDef)

    def test_sender_matches_segment_prefix(self) -> None:
        for definition in business.SEGMENTS:
            with self.subTest(segment=definition.code):
                expected = "K" if definition.code.startswith("HK") else "I"
                self.assertEqual(definition.sender, expected)

    def test_every_definition_names_its_spec_chapter(self) -> None:
        for definition in business.SEGMENTS:
            with self.subTest(segment=definition.code):
                self.assertRegex(definition.ref, r"^(Messages|VOP) C\.[0-9.]+$")

    def test_requested_versions_are_defined(self) -> None:
        expected = {
            ("HKSPA", 1), ("HKSPA", 2), ("HKSPA", 3), ("HISPA", 3), ("HISPAS", 3),
            ("HKSAL", 7), ("HKSAL", 8), ("HISAL", 8), ("HISALS", 8),
            ("HKKAZ", 7), ("HIKAZ", 7), ("HIKAZS", 7),
            ("HKCAZ", 1), ("HICAZ", 1), ("HICAZS", 1),
            ("HKCCS", 1), ("HICCSS", 1),
            ("HKIPZ", 2), ("HIIPZ", 2), ("HIIPZS", 2), ("HKIPS", 1), ("HIIPS", 1), ("HIIPSS", 1),
            ("HKCSE", 1), ("HICSE", 1), ("HKCSB", 2), ("HICSB", 2), ("HKCSL", 1), ("HICSLS", 1),
            ("HKCDE", 1), ("HKCDB", 1), ("HICDB", 1), ("HKCDN", 1), ("HICDN", 1), ("HKCDL", 1),
            ("HKVPP", 1), ("HIVPP", 1), ("HIVPPS", 1), ("HKVPA", 1), ("HIVPAS", 1),
            ("HKVOO", 1), ("HIVOO", 1), ("HIVOOS", 1),
        }
        self.assertLessEqual(expected, set(DEFINITIONS))


def assert_expected_findings(case: unittest.TestCase, examples: list[Example]) -> None:
    case.assertTrue(examples)
    for example in examples:
        with case.subTest(ref=example.ref):
            _, found = decode_one(example.data)
            case.assertEqual(found, set(example.expect))


class GoldenExamplesTest(unittest.TestCase):
    """``golden/synthetic_business_examples.txt`` always; the specification's
    examples ([Messages] E.7, local-only) where they are present."""

    def test_synthetic_examples_decode_with_expected_findings(self) -> None:
        assert_expected_findings(self, load_examples(GOLDEN / "synthetic_business_examples.txt"))

    def test_spec_examples_decode_with_expected_findings(self) -> None:
        assert_expected_findings(self, load_local_spec_examples("business_examples.txt"))


class ConditionTest(unittest.TestCase):
    """Conditions that depend only on elements of the same segment or group."""

    PREFIX = b"HICDB:5:1:3+DE40999543210001000002:DEMODEFFXXX+urn?:x+@3@xml++20240101:M:1:1"

    def test_aussetzung_with_end_date_is_valid(self) -> None:
        _, found = decode_one(self.PREFIX + b"+N:20240201:20240301'")
        self.assertEqual(found, set())

    def test_aussetzung_needs_end_date_or_count(self) -> None:
        _, found = decode_one(self.PREFIX + b"+N:20240201'")
        self.assertEqual(found, {"DE-01"})

    def test_aussetzung_forbids_end_date_and_count_together(self) -> None:
        _, found = decode_one(self.PREFIX + b"+N:20240201:20240301:2'")
        self.assertEqual(found, {"DE-02"})

    def test_payment_status_report_requires_descriptor(self) -> None:
        _, found = decode_one(b"HIVPP:4:1:3+@2@id++++@3@xml'")
        self.assertEqual(found, {"DE-01"})

    def test_vop_result_excludes_payment_status_report(self) -> None:
        _, found = decode_one(b"HIVPP:4:1:3+@2@id+++urn+@3@xml+DE88999543210001000011::::RCVC'")
        self.assertEqual(found, {"DE-02"})

    def test_close_match_requires_differing_name(self) -> None:
        _, found = decode_one(b"HIVPP:4:1:3+@2@id+++++DE88999543210001000011::::RVMC'")
        self.assertEqual(found, {"DE-01"})

    def test_close_match_with_differing_name_is_valid(self) -> None:
        values, found = decode_one(b"HIVPP:4:1:3+@2@id+++++DE88999543210001000011::Max Muster::RVMC'")
        self.assertEqual(found, set())
        self.assertEqual(values["Ergebnis VOP-Prüfung Einzeltransaktion"]["Abweichender Empfängername"], "Max Muster")

    def test_reason_rvna_only_with_rvna(self) -> None:
        _, found = decode_one(b"HIVPP:4:1:3+@2@id+++++DE88999543210001000011::::RCVC:Timeout'")
        self.assertEqual(found, {"DE-02"})

    def test_unknown_vop_result_code_is_rejected(self) -> None:
        _, found = decode_one(b"HIVPP:4:1:3+@2@id+++++DE88999543210001000011::::PNDG'")
        self.assertEqual(found, {"DE-06"})


class EncodeTest(unittest.TestCase):
    def test_hisal_8_round_trips_without_findings(self) -> None:
        definition = DEFINITIONS[("HISAL", 8)]
        values = {
            "Kontoverbindung international": {"IBAN": "DE40999543210001000002", "BIC": "DEMODEFFXXX"},
            "Kontoproduktbezeichnung": "Girokonto",
            "Kontowährung": "EUR",
            "Gebuchter Saldo": {
                "Soll-Haben-Kennzeichen": "C",
                "Betrag": {"Wert": Decimal("1000.50"), "Währung": "EUR"},
                "Datum": dt.date(2024, 5, 1),
            },
            "Ab Monatswechsel pfändbar": {"Wert": Decimal("12"), "Währung": "EUR"},
        }
        wire = serialize_segment(encode(definition, 4, values, reference=3))
        decoded, found = decode_one(wire)
        self.assertEqual(found, set())
        self.assertEqual(decoded["Gebuchter Saldo"]["Betrag"]["Wert"], "1000,5")
        self.assertEqual(decoded["Ab Monatswechsel pfändbar"]["Wert"], "12,")

    def test_hispas_3_parameters_round_trip(self) -> None:
        definition = DEFINITIONS[("HISPAS", 3)]
        values = {
            "Maximale Anzahl Aufträge": "1",
            "Anzahl Signaturen mindestens": "1",
            "Sicherheitsklasse": "1",
            "Parameter SEPA-Kontoverbindung anfordern": {
                "Einzelkontenabruf erlaubt": True,
                "Nationale Kontoverbindung erlaubt": False,
                "Strukturierter Verwendungszweck erlaubt": False,
                "Eingabe Anzahl Einträge erlaubt": False,
                "Anzahl reservierter Verwendungszweckstellen": "0",
                "Unterstützte SEPA-Datenformate": ["urn:a", "urn:b"],
            },
        }
        wire = serialize_segment(encode(definition, 9, values, reference=3))
        decoded, found = decode_one(wire)
        self.assertEqual(found, set())
        self.assertEqual(
            decoded["Parameter SEPA-Kontoverbindung anfordern"]["Unterstützte SEPA-Datenformate"], ["urn:a", "urn:b"]
        )


if __name__ == "__main__":
    unittest.main()
