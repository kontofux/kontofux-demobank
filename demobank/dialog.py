"""Dialog state ([Formals] C.1): one object per open dialog, with expiry."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .config import UserConfig
from .sca import PendingOrder


@dataclass
class Touchdown:
    """An Aufsetzpunkt handed out in this dialog ([Formals] B.6.3)."""

    request: tuple[Any, ...]  # what was asked: segment code + parameters
    position: int


@dataclass
class Dialog:
    id: str
    user: UserConfig | None  # None = anonymous dialog ([Formals] C.5)
    system_id: str
    security_function: str  # "999" one-step, else the chosen two-step method
    product: str
    last_message: int = 1
    last_activity: float = 0.0
    authenticated: bool = False  # login SCA done or not needed
    pending: PendingOrder | None = None
    touchdowns: dict[str, Touchdown] = field(default_factory=dict)
    messages: int = 1
    vop_checks: dict[bytes, Any] = field(default_factory=dict)

    @property
    def anonymous(self) -> bool:
        return self.user is None

    @property
    def two_step(self) -> bool:
        return self.security_function != "999"


class DialogStore:
    """Open dialogs of one bank; IDs are deterministic counters, not secrets (demo only)."""

    MAX_OPEN = 1000
    MAX_EXPIRED = 10000  # remembered only to tell "expired" from "unknown" in traces

    def __init__(self, prefix: str, timeout_s: int) -> None:
        self.prefix = prefix
        self.timeout_s = timeout_s
        self._dialogs: dict[str, Dialog] = {}
        self._counter = 0
        self._expired: set[str] = set()

    def new_id(self) -> str:
        self._counter += 1
        return f"{self.prefix}{self._counter:06d}"

    def add(self, dialog: Dialog) -> None:
        if len(self._dialogs) >= self.MAX_OPEN:
            oldest = min(self._dialogs.values(), key=lambda d: d.last_activity)
            self.remove(oldest.id)
        self._dialogs[dialog.id] = dialog

    def get(self, dialog_id: str, now: float) -> tuple[Dialog | None, bool]:
        """Returns (dialog, expired). Expired dialogs are removed."""
        dialog = self._dialogs.get(dialog_id)
        if dialog is None:
            return None, dialog_id in self._expired
        if now - dialog.last_activity > self.timeout_s:
            self.remove(dialog_id)
            if len(self._expired) >= self.MAX_EXPIRED:
                self._expired.clear()
            self._expired.add(dialog_id)
            return None, True
        return dialog, False

    def remove(self, dialog_id: str) -> None:
        self._dialogs.pop(dialog_id, None)
