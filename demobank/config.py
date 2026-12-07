"""Loads and validates ``demobank.toml``: server settings, banks, users, accounts,
bookings, payees and fault rules.

Everything the server reacts to comes from this one file, so every value is
checked here and errors name the TOML key path (``bank[0].user[1].pin``).
See README.md "Demo data" for the format.
"""

from __future__ import annotations

import builtins
import datetime as dt
import tomllib
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from .formats import iban as iban_mod

TAN_KINDS = ("text", "decoupled")
# Reserved for later procedures; listed so the error message can say so.
TAN_KINDS_LATER = ("chiptan", "phototan")
SCA_ON_LOGIN = ("first", "always", "never")
DECOUPLED_OUTCOMES = ("approved", "rejected", "expired")
VOP_RESULTS = ("match", "unavailable", "pending", "failed")
VOP_REPORTS = ("deg", "pain002")

# GVs the server implements, with whether HIPINS marks them as needing a TAN by default.
DEFAULT_TAN_REQUIRED: dict[str, bool] = {
    "HKSPA": False, "HKSAL": False, "HKKAZ": False, "HKCAZ": False, "HKTAB": False,
    "HKCCS": True, "HKIPZ": True, "HKIPS": False, "HKCSE": True, "HKCSB": False, "HKCSL": True,
    "HKCDE": True, "HKCDB": False, "HKCDN": True, "HKCDL": True,
    "HKVPP": False, "HKVPA": False,
}


class ConfigError(ValueError):
    def __init__(self, path: str, message: str) -> None:
        super().__init__(f"{path}: {message}")
        self.path = path


@dataclass(frozen=True)
class TanMethod:
    function: str  # Sicherheitsfunktion, kodiert (900-997)
    name: str
    kind: str  # "text" or "decoupled"
    needs_medium: bool = False

    @property
    def decoupled(self) -> bool:
        return self.kind == "decoupled"


@dataclass(frozen=True)
class TanMedium:
    name: str
    kind: str = "M"  # TAN-Medium-Klasse: M mobile, G generator, A all/app ...
    phone_masked: str | None = None


@dataclass(frozen=True)
class BookingConfig:
    day: int
    amount: Decimal
    name: str
    iban: str
    purpose: str
    bic: str | None = None
    gvc: str | None = None
    booked: bool = True


@dataclass(frozen=True)
class AccountConfig:
    number: str
    iban: str
    name: str
    currency: str
    balance: Decimal
    limit: Decimal
    account_type: int
    page_size: int
    bookings: tuple[BookingConfig, ...]


@dataclass(frozen=True)
class UserConfig:
    login: str
    customer_id: str
    name: str
    pin: str
    tan: str
    tan_methods: tuple[str, ...]
    tan_media: tuple[TanMedium, ...]
    sca_on_login: str
    exempt_below: Decimal | None
    decoupled_polls: int
    decoupled_outcome: str
    locked: bool
    expire_after_messages: int | None
    accounts: tuple[AccountConfig, ...]


@dataclass(frozen=True)
class PayeeConfig:
    iban: str
    name: str
    vop: str = "match"
    pending_polls: int = 0


@dataclass(frozen=True)
class FaultConfig:
    """Fires when every given criterion matches; ``occurrence`` 0 = every time."""

    user: str | None
    segment: str | None
    occurrence: int
    code: str | None
    text: str
    http_status: int | None
    close_connection: bool
    delay_ms: int


@dataclass(frozen=True)
class BankConfig:
    id: str
    name: str
    bank_code: str
    bic: str
    bpd_version: int
    upd_version: int
    registered_products: tuple[str, ...]
    sign_responses: bool
    tan_methods: tuple[TanMethod, ...]
    pin_attempts: int
    tan_timeout_s: int
    instant_limit: Decimal
    vop: bool
    vop_required: bool
    vop_report: str
    offer: dict[str, tuple[int, ...]]
    tan_required: dict[str, bool]
    users: tuple[UserConfig, ...]
    payees: tuple[PayeeConfig, ...]
    faults: tuple[FaultConfig, ...]

    def method(self, function: str) -> TanMethod | None:
        return next((m for m in self.tan_methods if m.function == function), None)

    def user(self, login: str) -> UserConfig | None:
        return next((u for u in self.users if u.login == login), None)


@dataclass(frozen=True)
class ServerConfig:
    host: str
    port: int
    state_dir: Path
    today: dt.date | None
    dialog_timeout_s: int
    max_message_bytes: int
    trace_keep: int
    banks: tuple[BankConfig, ...]
    source: Path | None = field(default=None, compare=False)

    def bank(self, bank_id: str) -> BankConfig | None:
        return next((b for b in self.banks if b.id == bank_id), None)


# --------------------------------------------------------------------------


class _Reader:
    """Typed access to a TOML table with key-path error messages.

    The methods ``str`` and ``bool`` shadow the builtins in the class body, so
    annotations after them spell the builtins as ``builtins.str``/``builtins.bool``.
    """

    def __init__(self, data: dict[str, Any], path: str) -> None:
        self.data = data
        self.path = path
        self.used: set[str] = set()

    def _get(self, key: str, default: Any, required: bool) -> Any:
        self.used.add(key)
        if key not in self.data:
            if required:
                raise ConfigError(self._at(key), "missing")
            return default
        return self.data[key]

    def _at(self, key: str) -> str:
        return f"{self.path}.{key}" if self.path else key

    def str(self, key: str, default: str | None = None, *, required: bool = False, choices: tuple[str, ...] = ()) -> str:
        value = self._get(key, default, required)
        if not isinstance(value, str):
            raise ConfigError(self._at(key), f"expected a string, got {value!r}")
        if choices and value not in choices:
            raise ConfigError(self._at(key), f"{value!r} is not one of {', '.join(choices)}")
        return value

    def opt_str(self, key: builtins.str) -> builtins.str | None:
        if key not in self.data:
            self.used.add(key)
            return None
        return self.str(key)

    def int(self, key: builtins.str, default: int | None = None, *, required: bool = False, minimum: int | None = None) -> int:
        value = self._get(key, default, required)
        if isinstance(value, bool) or not isinstance(value, int):
            raise ConfigError(self._at(key), f"expected an integer, got {value!r}")
        if minimum is not None and value < minimum:
            raise ConfigError(self._at(key), f"must be >= {minimum}")
        return value

    def bool(self, key: builtins.str, default: bool) -> bool:
        value = self._get(key, default, False)
        if not isinstance(value, bool):
            raise ConfigError(self._at(key), f"expected true or false, got {value!r}")
        return value

    def decimal(self, key: builtins.str, default: builtins.str | None = None, *, required: builtins.bool = False) -> Decimal:
        value = self._get(key, default, required)
        if isinstance(value, float):
            raise ConfigError(self._at(key), "write amounts as strings, e.g. \"12.50\" (floats are inexact)")
        try:
            amount = Decimal(str(value))
        except InvalidOperation:
            raise ConfigError(self._at(key), f"{value!r} is not an amount") from None
        if amount.as_tuple().exponent < -2:  # type: ignore[operator]
            raise ConfigError(self._at(key), "at most two decimal places")
        return amount

    def tables(self, key: builtins.str) -> list[_Reader]:
        value = self._get(key, [], False)
        if not isinstance(value, list) or not all(isinstance(v, dict) for v in value):
            raise ConfigError(self._at(key), "expected an array of tables ([[...]])")
        return [_Reader(v, f"{self._at(key)}[{i}]") for i, v in enumerate(value)]

    def table(self, key: builtins.str) -> _Reader:
        value = self._get(key, {}, False)
        if not isinstance(value, dict):
            raise ConfigError(self._at(key), "expected a table")
        return _Reader(value, self._at(key))

    def done(self) -> None:
        unknown = sorted(set(self.data) - self.used)
        if unknown:
            raise ConfigError(self.path or "(top level)", f"unknown key(s): {', '.join(unknown)}")


def load(path: Path) -> ServerConfig:
    try:
        with path.open("rb") as handle:
            data = tomllib.load(handle)
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(str(path), f"not valid TOML: {exc}") from None
    config = parse(data, base=path.parent)
    return ServerConfig(**{**config.__dict__, "source": path})


def parse(data: dict[str, Any], base: Path = Path(".")) -> ServerConfig:
    root = _Reader(data, "")
    server = root.table("server")
    listen = server.str("listen", "127.0.0.1:3443")
    host, _, port_text = listen.rpartition(":")
    if not host or not port_text.isdigit() or not 0 <= int(port_text) < 65536:  # 0 = any free port
        raise ConfigError("server.listen", f"expected host:port, got {listen!r}")
    host = host.strip("[]")
    today_text = server.opt_str("today")
    try:
        today = dt.date.fromisoformat(today_text) if today_text else None
    except ValueError:
        raise ConfigError("server.today", f"{today_text!r} is not a date YYYY-MM-DD") from None
    state_dir = Path(server.str("state_dir", "var"))
    config = ServerConfig(
        host=host,
        port=int(port_text),
        state_dir=state_dir if state_dir.is_absolute() else base / state_dir,
        today=today,
        dialog_timeout_s=server.int("dialog_timeout_s", 300, minimum=1),
        max_message_bytes=server.int("max_message_kb", 1024, minimum=1) * 1024,
        trace_keep=server.int("trace_keep", 200, minimum=1),
        banks=tuple(_bank(b) for b in root.tables("bank")),
    )
    server.done()
    root.done()
    if not config.banks:
        raise ConfigError("bank", "at least one [[bank]] is required")
    ids = [b.id for b in config.banks]
    if len(set(ids)) != len(ids):
        raise ConfigError("bank", "bank ids must be unique")
    return config


def _bank(r: _Reader) -> BankConfig:
    bank_code = r.str("bank_code", required=True)
    if not (bank_code.isdigit() and len(bank_code) == 8):
        raise ConfigError(f"{r.path}.bank_code", "a Bankleitzahl has 8 digits")
    methods = tuple(_tan_method(m) for m in r.tables("tan_method"))
    if not methods:
        raise ConfigError(f"{r.path}.tan_method", "at least one [[bank.tan_method]] is required")
    functions = [m.function for m in methods]
    if len(set(functions)) != len(functions):
        raise ConfigError(f"{r.path}.tan_method", "Sicherheitsfunktion values must be unique")
    offer_table = r.table("offer")
    offer: dict[str, tuple[int, ...]] = {}
    for code in list(offer_table.data):
        versions = offer_table.data[code]
        offer_table.used.add(code)
        if not isinstance(versions, list) or not all(isinstance(v, int) for v in versions):
            raise ConfigError(f"{offer_table.path}.{code}", "expected a list of segment versions, e.g. [7, 8]")
        offer[code] = tuple(versions)
    tan_table = r.table("tan_required")
    tan_required = dict(DEFAULT_TAN_REQUIRED)
    for code in list(tan_table.data):
        if code not in DEFAULT_TAN_REQUIRED:
            raise ConfigError(f"{tan_table.path}.{code}", f"unknown business transaction; known: {', '.join(DEFAULT_TAN_REQUIRED)}")
        tan_required[code] = tan_table.bool(code, True)
    bank = BankConfig(
        id=r.str("id", required=True),
        name=r.str("name", "Kontofux Demobank"),
        bank_code=bank_code,
        bic=r.str("bic", required=True),
        bpd_version=r.int("bpd_version", 1, minimum=1),
        upd_version=r.int("upd_version", 1, minimum=1),
        registered_products=tuple(_str_list(r, "registered_products", ["*"])),
        sign_responses=r.bool("sign_responses", False),
        tan_methods=methods,
        pin_attempts=r.int("pin_attempts", 3, minimum=1),
        tan_timeout_s=r.int("tan_timeout_s", 300, minimum=1),
        instant_limit=r.decimal("instant_limit", "100000"),
        vop=r.bool("vop", True),
        vop_required=r.bool("vop_required", False),
        vop_report=r.str("vop_report", "deg", choices=VOP_REPORTS),
        offer=offer,
        tan_required=tan_required,
        users=tuple(_user(u, bank_code, functions) for u in r.tables("user")),
        payees=tuple(_payee(p) for p in r.tables("payee")),
        faults=tuple(_fault(f) for f in r.tables("fault")),
    )
    if not bank.id.isidentifier():
        raise ConfigError(f"{r.path}.id", "use letters, digits and _ only (it is part of the URL)")
    logins = [u.login for u in bank.users]
    if len(set(logins)) != len(logins):
        raise ConfigError(f"{r.path}.user", "logins must be unique per bank")
    r.done()
    return bank


def _tan_method(r: _Reader) -> TanMethod:
    function = r.str("function", required=True)
    if not (function.isdigit() and 900 <= int(function) <= 997):
        raise ConfigError(f"{r.path}.function", "Sicherheitsfunktion must be 900..997 ([PINTAN] B.8.2)")
    kind = r.str("kind", "text")
    if kind in TAN_KINDS_LATER:
        raise ConfigError(f"{r.path}.kind", f"{kind!r} is planned but not implemented yet (needs the HHD/photoTAN specs)")
    if kind not in TAN_KINDS:
        raise ConfigError(f"{r.path}.kind", f"{kind!r} is not one of {', '.join(TAN_KINDS)}")
    method = TanMethod(function, r.str("name", required=True), kind, r.bool("needs_medium", False))
    if len(method.name) > 30:
        raise ConfigError(f"{r.path}.name", "at most 30 characters (an..30)")
    r.done()
    return method


def _user(r: _Reader, bank_code: str, functions: list[str]) -> UserConfig:
    login = r.str("login", required=True)
    methods = tuple(_str_list(r, "tan_methods", functions))
    for function in methods:
        if function not in functions:
            raise ConfigError(f"{r.path}.tan_methods", f"{function!r} is not a [[bank.tan_method]] function")
    media = tuple(
        TanMedium(m.str("name", required=True), m.str("kind", "M", choices=("A", "G", "M", "S")), m.opt_str("phone_masked"))
        for m in r.tables("tan_medium")
    )
    exempt = r.decimal("exempt_below") if "exempt_below" in r.data else None
    r.used.add("exempt_below")
    expire = r.int("expire_after_messages") if "expire_after_messages" in r.data else None
    r.used.add("expire_after_messages")
    decoupled = r.table("decoupled")
    user = UserConfig(
        login=login,
        customer_id=r.str("customer_id", login),
        name=r.str("name", login),
        pin=r.str("pin", required=True),
        tan=r.str("tan", "123456"),
        tan_methods=methods,
        tan_media=media,
        sca_on_login=r.str("sca_on_login", "first", choices=SCA_ON_LOGIN),
        exempt_below=exempt,
        decoupled_polls=decoupled.int("pending_polls", 1, minimum=0),
        decoupled_outcome=decoupled.str("outcome", "approved", choices=DECOUPLED_OUTCOMES),
        locked=r.bool("locked", False),
        expire_after_messages=expire,
        accounts=tuple(_account(a, bank_code) for a in r.tables("account")),
    )
    decoupled.done()
    if not login or len(login) > 30:
        raise ConfigError(f"{r.path}.login", "1 to 30 characters (format id)")
    r.done()
    return user


def _account(r: _Reader, bank_code: str) -> AccountConfig:
    number = r.str("number", required=True)
    if not number.isdigit() or len(number) > 10:
        raise ConfigError(f"{r.path}.number", "up to 10 digits")
    iban = r.str("iban", iban_mod.make_de(bank_code, number))
    if not iban_mod.is_valid(iban):
        raise ConfigError(f"{r.path}.iban", f"{iban!r} has wrong check digits")
    account = AccountConfig(
        number=number,
        iban=iban,
        name=r.str("name", "Girokonto"),
        currency=r.str("currency", "EUR"),
        balance=r.decimal("balance", "0"),
        limit=r.decimal("limit", "0"),
        account_type=r.int("type", 1, minimum=1),
        page_size=r.int("page_size", 50, minimum=1),
        bookings=tuple(_booking(b) for b in r.tables("booking")),
    )
    r.done()
    return account


def _booking(r: _Reader) -> BookingConfig:
    iban = r.str("iban", required=True)
    if not iban_mod.is_valid(iban):
        raise ConfigError(f"{r.path}.iban", f"{iban!r} has wrong check digits")
    booking = BookingConfig(
        day=r.int("day", required=True),
        amount=r.decimal("amount", required=True),
        name=r.str("name", required=True),
        iban=iban,
        purpose=r.str("purpose", ""),
        bic=r.opt_str("bic"),
        gvc=r.opt_str("gvc"),
        booked=r.bool("booked", True),
    )
    if booking.day > 0 and booking.booked:
        raise ConfigError(f"{r.path}.day", "booked entries lie in the past or today (day <= 0)")
    r.done()
    return booking


def _payee(r: _Reader) -> PayeeConfig:
    iban = r.str("iban", required=True)
    if not iban_mod.is_valid(iban):
        raise ConfigError(f"{r.path}.iban", f"{iban!r} has wrong check digits")
    payee = PayeeConfig(iban, r.str("name", required=True), r.str("vop", "match", choices=VOP_RESULTS), r.int("pending_polls", 0, minimum=0))
    r.done()
    return payee


def _fault(r: _Reader) -> FaultConfig:
    code = r.opt_str("code")
    if code is not None and not (code.isdigit() and len(code) == 4):
        raise ConfigError(f"{r.path}.code", "a FinTS return code has 4 digits")
    http_status = r.int("http_status") if "http_status" in r.data else None
    r.used.add("http_status")
    fault = FaultConfig(
        user=r.opt_str("user"),
        segment=r.opt_str("segment"),
        occurrence=r.int("occurrence", 1, minimum=0),
        code=code,
        text=r.str("text", "Fehler simuliert (demobank fault)"),
        http_status=http_status,
        close_connection=r.bool("close_connection", False),
        delay_ms=r.int("delay_ms", 0, minimum=0),
    )
    if fault.code is None and fault.http_status is None and not fault.close_connection and not fault.delay_ms:
        raise ConfigError(r.path, "a fault needs at least one action: code, http_status, close_connection or delay_ms")
    r.done()
    return fault


def _str_list(r: _Reader, key: str, default: list[str]) -> list[str]:
    value = r._get(key, default, False)
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise ConfigError(r._at(key), "expected a list of strings")
    return value
