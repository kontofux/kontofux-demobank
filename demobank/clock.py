"""Time source. Injectable so tests and demo runs are deterministic (docs/design.md §0)."""

from __future__ import annotations

import datetime as dt
import time


class Clock:
    """Local wall-clock time; ``today`` overrides the date (the time of day stays real)."""

    def __init__(self, today: dt.date | None = None) -> None:
        self._today = today

    def now(self) -> dt.datetime:
        current = dt.datetime.now().replace(microsecond=0)
        if self._today is None:
            return current
        return dt.datetime.combine(self._today, current.time())

    def today(self) -> dt.date:
        return self.now().date()

    def monotonic(self) -> float:
        return time.monotonic()


class FixedClock(Clock):
    """A clock that only moves when told to (tests)."""

    def __init__(self, moment: dt.datetime) -> None:
        super().__init__(moment.date())
        self.moment = moment
        self.elapsed = 0.0

    def now(self) -> dt.datetime:
        return self.moment + dt.timedelta(seconds=self.elapsed)

    def monotonic(self) -> float:
        return self.elapsed

    def advance(self, seconds: float) -> None:
        self.elapsed += seconds
