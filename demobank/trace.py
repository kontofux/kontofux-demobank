"""Per-dialog structured traces (docs/design.md §5).

For every message the trace records the raw bytes (secrets masked), the
decoded segments with element names, every finding with its rule and spec
reference, state transitions, and the response. Each dialog gets a
human-readable ``.log`` and a machine-readable ``.jsonl`` file in
``<state_dir>/traces``; only the newest ``keep`` dialogs are kept.

Masking: PIN, TAN and new PIN are replaced by ``*`` of the same length in
the raw bytes (so binary lengths stay valid) and by ``<PIN len=5 ok>`` in
the decoded view.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .rules import Finding

SECRET_FIELDS = frozenset({"PIN", "TAN", "Neue PIN"})


def mask_ranges(raw: bytes, ranges: list[tuple[int, int]]) -> bytes:
    data = bytearray(raw)
    for start, length in ranges:
        data[start : start + length] = b"*" * length
    return bytes(data)


def printable(raw: bytes, limit: int = 20000) -> str:
    """Latin-1 text with control bytes escaped; long dumps are cut."""
    text = "".join(chr(b) if 32 <= b < 127 or b >= 160 else f"\\x{b:02x}" for b in raw[:limit])
    return text + (f"... ({len(raw) - limit} more bytes)" if len(raw) > limit else "")


def render_value(value: Any, name: str = "", secret_note: Callable[[str, str], str] | None = None) -> str:
    if name in SECRET_FIELDS and isinstance(value, str):
        return secret_note(name, value) if secret_note else f"<{name} len={len(value)}>"
    if value is None:
        return "-"
    if isinstance(value, bool):
        return "J" if value else "N"
    if isinstance(value, bytes):
        head = value[:40]
        kind = "xml" if head.lstrip().startswith(b"<?xml") or head.lstrip().startswith(b"<") else "bin"
        return f"<{kind} {len(value)} bytes>"
    if isinstance(value, dict):
        inner = ", ".join(f"{k}={render_value(v, k, secret_note)}" for k, v in value.items() if v not in (None, []))
        return "{" + inner + "}"
    if isinstance(value, list):
        return "[" + "; ".join(render_value(v, name, secret_note) for v in value) + "]"
    return str(value)


def json_value(value: Any, name: str = "") -> Any:
    if name in SECRET_FIELDS and isinstance(value, str):
        return f"<{name} len={len(value)}>"
    if isinstance(value, bytes):
        return {"bin": len(value), "preview": value[:80].decode("latin-1")}
    if isinstance(value, dict):
        return {k: json_value(v, k) for k, v in value.items() if v not in (None, [])}
    if isinstance(value, list):
        return [json_value(v, name) for v in value]
    return value


@dataclass
class MessageTrace:
    """Everything recorded about one request/response pair."""

    bank: str
    time: str
    direction_in: dict[str, Any] = field(default_factory=dict)
    direction_out: dict[str, Any] = field(default_factory=dict)
    lines: list[str] = field(default_factory=list)
    events: list[str] = field(default_factory=list)
    findings: list[Finding] = field(default_factory=list)
    dialog: str = "0"
    number: int = 0
    summary: str = ""

    def line(self, text: str) -> None:
        self.lines.append(text)

    def event(self, text: str) -> None:
        self.events.append(text)
        self.lines.append(f"  state: {text}")

    def finding(self, finding: Finding) -> None:
        self.findings.append(finding)
        self.lines.append(f"  {finding.describe()}")

    def as_json(self) -> dict[str, Any]:
        return {
            "time": self.time,
            "bank": self.bank,
            "dialog": self.dialog,
            "message": self.number,
            "in": self.direction_in,
            "out": self.direction_out,
            "events": self.events,
            "findings": [
                {
                    "rule": f.rule.id,
                    "code": f.rule.code,
                    "ref": f.rule.ref,
                    "severity": f.severity.value,
                    "location": f.location,
                    "element": f.element,
                    "detail": f.detail,
                }
                for f in self.findings
            ],
        }


class TraceStore:
    """Writes message traces into per-dialog files and prunes old dialogs."""

    def __init__(self, directory: Path | None, keep: int = 200, echo: Callable[[str], None] | None = None) -> None:
        self.directory = directory
        self.keep = keep
        self.echo = echo
        self._lock = threading.Lock()
        if directory is not None:
            directory.mkdir(parents=True, exist_ok=True, mode=0o700)

    def commit(self, trace: MessageTrace) -> None:
        if self.echo:
            self.echo(trace.summary)
        if self.directory is None:
            return
        name = f"{trace.bank}-{_safe(trace.dialog)}"
        with self._lock:
            log = self.directory / f"{name}.log"
            new = not log.exists()
            with log.open("a", encoding="utf-8") as handle:
                handle.write("\n".join(trace.lines) + "\n\n")
            with (self.directory / f"{name}.jsonl").open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(trace.as_json(), ensure_ascii=False) + "\n")
            if new:
                self._prune()

    def _prune(self) -> None:
        assert self.directory is not None
        logs = sorted(self.directory.glob("*.log"), key=lambda p: p.stat().st_mtime, reverse=True)
        for old in logs[self.keep :]:
            old.unlink(missing_ok=True)
            old.with_suffix(".jsonl").unlink(missing_ok=True)


def _safe(text: str) -> str:
    return "".join(c if c.isalnum() or c in "-_" else "_" for c in text) or "0"


def list_traces(directory: Path) -> list[tuple[str, str]]:
    """(trace id, first line) of every dialog trace, newest first."""
    logs = sorted(directory.glob("*.log"), key=lambda p: p.stat().st_mtime, reverse=True)
    result = []
    for log in logs:
        with log.open(encoding="utf-8") as handle:
            first = handle.readline().rstrip("\n")
        result.append((log.stem, first))
    return result
