"""Segment definitions and the registry of every segment version the server knows."""

from __future__ import annotations

from .core import SegmentDef


class Registry:
    """All segment versions, keyed by (code, version)."""

    def __init__(self, *groups: tuple[SegmentDef, ...]) -> None:
        self._defs: dict[tuple[str, int], SegmentDef] = {}
        for defs in groups:
            for definition in defs:
                if definition.key in self._defs:
                    raise ValueError(f"segment {definition.code}:{definition.version} defined twice")
                self._defs[definition.key] = definition

    def find(self, code: str, version: int) -> SegmentDef | None:
        return self._defs.get((code, version))

    def versions(self, code: str) -> list[int]:
        return sorted(v for c, v in self._defs if c == code)

    def __iter__(self):  # type: ignore[no-untyped-def]
        return iter(self._defs.values())


def default_registry() -> Registry:
    from . import admin, business, pintan

    return Registry(admin.SEGMENTS, pintan.SEGMENTS, business.SEGMENTS)
