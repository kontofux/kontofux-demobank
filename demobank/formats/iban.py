"""IBAN check digits and German IBAN construction (ISO 13616).

The check is the ISO 13616 / ISO 7064 MOD 97-10 procedure: move the country
code and check digits to the end, replace letters by ``A=10 … Z=35`` and the
remainder modulo 97 must be 1. Lengths come from the SWIFT IBAN registry for
the countries of the SEPA scheme's geographical scope; IBANs of any other
country are rejected (the demo bank only takes part in SEPA).
"""

from __future__ import annotations

import re

# Total IBAN length per country (SWIFT IBAN registry), SEPA countries only.
IBAN_LENGTHS: dict[str, int] = {
    "AD": 24, "AL": 28, "AT": 20, "BE": 16, "BG": 22, "CH": 21, "CY": 28,
    "CZ": 24, "DE": 22, "DK": 18, "EE": 20, "ES": 24, "FI": 18, "FR": 27,
    "GB": 22, "GI": 23, "GR": 27, "HR": 21, "HU": 28, "IE": 22, "IS": 26,
    "IT": 27, "LI": 21, "LT": 20, "LU": 20, "LV": 21, "MC": 27, "MD": 24,
    "ME": 22, "MK": 19, "MT": 31, "NL": 18, "NO": 15, "PL": 28, "PT": 25,
    "RO": 24, "SE": 24, "SI": 19, "SK": 24, "SM": 27, "VA": 22,
}  # fmt: skip

# Electronic format (ISO 13616-1): no spaces, upper-case letters only.
_ELECTRONIC_FORMAT = re.compile(r"[A-Z]{2}[0-9]{2}[A-Z0-9]{11,30}")
_BANK_CODE = re.compile(r"[0-9]{8}")
_ACCOUNT_NUMBER = re.compile(r"[0-9]{1,10}")


def _mod97(text: str) -> int:
    """ISO 7064 MOD 97-10 remainder of an alphanumeric string (A=10 … Z=35)."""
    return int("".join(str(int(char, 36)) for char in text)) % 97


def is_valid(iban: str) -> bool:
    """True if ``iban`` is in electronic format, has its country's length
    and correct MOD 97-10 check digits."""
    if not _ELECTRONIC_FORMAT.fullmatch(iban):
        return False
    if IBAN_LENGTHS.get(iban[:2]) != len(iban):
        return False
    return _mod97(iban[4:] + iban[:4]) == 1


def make_de(bank_code: str, account: str) -> str:
    """German IBAN from an 8-digit Bankleitzahl and an account number of up to
    10 digits (left-padded with zeros to the 10-digit BBAN account part)."""
    if not _BANK_CODE.fullmatch(bank_code):
        raise ValueError(f"bank code must be 8 digits, got {bank_code!r}")
    if not _ACCOUNT_NUMBER.fullmatch(account):
        raise ValueError(f"account number must be 1 to 10 digits, got {account!r}")
    bban = bank_code + account.zfill(10)
    check = 98 - _mod97(bban + "DE00")
    return f"DE{check:02d}{bban}"
