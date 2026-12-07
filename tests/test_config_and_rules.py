"""Configuration validation, rule catalogue invariants and the independence rule."""

from __future__ import annotations

import ast
import re
import tomllib
import unittest
from pathlib import Path

from demobank import rules
from demobank.config import ConfigError, load, parse
from demobank.engine import Server
from tests.fixtures import CONFIG

ROOT = Path(__file__).resolve().parent.parent


def broken(edit) -> ConfigError:  # type: ignore[no-untyped-def]
    data = tomllib.loads(CONFIG)
    edit(data)
    try:
        Server(parse(data))
    except ConfigError as error:
        return error
    raise AssertionError("expected a ConfigError")


class ConfigTest(unittest.TestCase):
    def test_shipped_example_is_valid(self) -> None:
        config = load(ROOT / "demobank.toml")
        server = Server(config)
        self.assertEqual(set(server.banks), {"demo", "legacy"})

    def test_errors_name_the_key_path(self) -> None:
        cases = [
            (lambda d: d["bank"][0].update(colour="blue"), "bank[0]", "unknown key"),
            (lambda d: d["bank"][0]["user"][0]["account"][0].update(balance=12.5), "balance", "strings"),
            (lambda d: d["bank"][0]["payee"][0].update(iban="DE00999543210001000002"), "payee[0].iban", "check digits"),
            (lambda d: d["bank"][0]["tan_method"][0].update(kind="chiptan"), "kind", "planned"),
            (lambda d: d["bank"][0].update(offer={"HKSAL": [5], "HKTAN": [7]}), "offer.HKSAL", "not implemented"),
            (lambda d: d["bank"][0]["user"][0]["account"][0]["booking"][0].update(day=3), "day", "past"),
            (lambda d: d["bank"][0]["user"][0].update(tan_methods=["999"]), "tan_methods", "not a"),
        ]
        for edit, path, message in cases:
            with self.subTest(path):
                error = broken(edit)
                self.assertIn(path, str(error))
                self.assertIn(message, str(error))


class RuleCatalogueTest(unittest.TestCase):
    def test_rules_are_well_formed(self) -> None:
        for rule in rules.ALL.values():
            with self.subTest(rule.id):
                self.assertRegex(rule.id, r"^[A-Z]{2,4}-\d{2}$")
                self.assertRegex(rule.code, r"^\d{4}$")
                self.assertTrue(rule.ref and rule.summary)

    def test_every_rule_is_used(self) -> None:
        source = "\n".join(p.read_text(encoding="utf-8") for p in (ROOT / "demobank").rglob("*.py") if p.name != "rules.py")
        names = [n for n, v in vars(rules).items() if isinstance(v, rules.Rule)]
        syntax = {n for n in names if vars(rules)[n] in rules.SYNTAX_RULES.values()}
        mapped = set(re.findall(r"rules\.([A-Z0-9_]+)", source)) | syntax
        unused = [n for n in names if n not in mapped]
        self.assertEqual(unused, [])

    def test_no_error_code_is_sent_without_a_rule(self) -> None:
        """Error codes (9xxx) are created only through findings, except the 9050/9800 summaries."""
        for path in (ROOT / "demobank").rglob("*.py"):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.Call) and getattr(node.func, "id", "") in ("ok", "Code") and node.args:
                    first = node.args[0]
                    if isinstance(first, ast.Constant) and str(first.value).startswith("9"):
                        self.assertIn(first.value, ("9050", "9800"), f"{path.name}:{node.lineno}")


class IndependenceTest(unittest.TestCase):
    """design §0: the server shares no code with the kontofux-fints client library."""

    def test_no_reference_to_the_client_library(self) -> None:
        pattern = re.compile(r"kontofux[_-]fints")
        for path in [*(ROOT / "demobank").rglob("*.py"), *(ROOT / "tests").rglob("*.py")]:
            if path.name == "test_config_and_rules.py":
                continue
            with self.subTest(path.name):
                self.assertIsNone(pattern.search(path.read_text(encoding="utf-8")))


if __name__ == "__main__":
    unittest.main()
