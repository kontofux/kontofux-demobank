"""Registry of the business transactions the server implements."""

from __future__ import annotations

from . import accounts, standing, statements, tan_media, transfers
from .base import Transaction

TRANSACTIONS: dict[str, Transaction] = {
    t.code: t
    for module in (accounts, statements, transfers, standing, tan_media)
    for t in module.TRANSACTIONS
}
