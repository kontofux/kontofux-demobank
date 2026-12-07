"""Loader for golden example files: blocks of '# ref:', '# expect:' and one segment.

The golden files whose name starts with ``synthetic_`` were written for this
project and are part of the repository. The others hold examples transcribed
from the FinTS specification; they are copyrighted by Die Deutsche
Kreditwirtschaft, kept only on a developer's machine and never published
(CONTRIBUTING.md, "Local-only specification examples"). Tests read them
through ``load_local_spec_examples``, which skips the test where the file is
absent.
"""

from __future__ import annotations

import unittest
from dataclasses import dataclass
from pathlib import Path

GOLDEN = Path(__file__).parent / "golden"


@dataclass(frozen=True)
class Example:
    ref: str
    expect: frozenset[str]
    data: bytes


def load_examples(path: Path) -> list[Example]:
    examples = []
    for block in path.read_text(encoding="utf-8").split("\n\n"):
        lines = [line for line in block.strip().splitlines() if line]
        if not lines:
            continue
        ref = next(line.removeprefix("# ref:").strip() for line in lines if line.startswith("# ref:"))
        expect_text = next(line.removeprefix("# expect:").strip() for line in lines if line.startswith("# expect:"))
        data = "".join(line for line in lines if not line.startswith("#"))
        expect = frozenset() if expect_text == "none" else frozenset(r.strip() for r in expect_text.split(","))
        examples.append(Example(ref, expect, data.encode("latin-1")))
    return examples


def load_local_spec_examples(name: str) -> list[Example]:
    """The examples of the local-only golden file ``name``; skips the calling test where it is absent."""
    path = GOLDEN / name
    if not path.is_file():
        raise unittest.SkipTest(f"local-only spec vector {path} is absent")
    return load_examples(path)
