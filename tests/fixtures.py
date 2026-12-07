"""Test configuration (independent of the user-editable demobank.toml)."""

from __future__ import annotations

import datetime as dt
import tomllib

from demobank.clock import FixedClock
from demobank.config import parse
from demobank.engine import Server

NOW = dt.datetime(2026, 12, 4, 12, 0, 0)
ALICE_GIRO = "DE14999123450001234567"
ALICE_SAVINGS = "DE84999123450001234568"
ERIKA = "DE40999543210001000002"
PENDING_PAYEE = "DE13999543210001000003"
UNAVAILABLE_PAYEE = "DE83999543210001000004"
UNKNOWN_PAYEE = "DE02999543210001000007"
BOB_GIRO = "DE80999123450002345678"
CAROL_GIRO = "DE49999123450003456789"

CONFIG = """
[server]
listen = "127.0.0.1:0"
dialog_timeout_s = 300

[[bank]]
id = "demo"
bank_code = "99912345"
bic = "DEMODEFFXXX"
registered_products = ["DemoTestClient"]
instant_limit = "1000"

  [[bank.tan_method]]
  function = "921"
  name = "Demo-TAN (Text)"
  kind = "text"

  [[bank.tan_method]]
  function = "946"
  name = "Demo-App (decoupled)"
  kind = "decoupled"

  [[bank.payee]]
  iban = "DE40999543210001000002"
  name = "Erika Mustermann"

  [[bank.payee]]
  iban = "DE13999543210001000003"
  name = "Max Mustermann GmbH"
  vop = "pending"
  pending_polls = 1

  [[bank.payee]]
  iban = "DE56999543210001000005"
  name = "Kaputt GmbH"
  vop = "failed"

  [[bank.payee]]
  iban = "DE83999543210001000004"
  name = "Unerreichbar AG"
  vop = "unavailable"

  [[bank.user]]
  login = "alice"
  name = "Alice Demo"
  pin = "12345"
  tan = "123456"
  tan_methods = ["921", "946"]

    [[bank.user.tan_medium]]
    name = "Alice Handy"
    phone_masked = "+49 *** ****123"

    [[bank.user.account]]
    number = "1234567"
    balance = "1000.00"
    limit = "500"
    page_size = 2

      [[bank.user.account.booking]]
      day = -9
      amount = "100.00"
      name = "Erika Mustermann"
      iban = "DE40999543210001000002"
      purpose = "Eins"

      [[bank.user.account.booking]]
      day = -7
      amount = "-20.00"
      name = "Erika Mustermann"
      iban = "DE40999543210001000002"
      purpose = "Zwei"

      [[bank.user.account.booking]]
      day = -5
      amount = "-30.00"
      name = "Erika Mustermann"
      iban = "DE40999543210001000002"
      purpose = "Drei"

      [[bank.user.account.booking]]
      day = -3
      amount = "50.00"
      name = "Erika Mustermann"
      iban = "DE40999543210001000002"
      purpose = "Vier"

      [[bank.user.account.booking]]
      day = -1
      amount = "-10.00"
      name = "Erika Mustermann"
      iban = "DE40999543210001000002"
      purpose = "Fünf & Sechs"

      [[bank.user.account.booking]]
      day = 1
      amount = "-5.00"
      name = "Erika Mustermann"
      iban = "DE40999543210001000002"
      purpose = "Vorgemerkt"
      booked = false

    [[bank.user.account]]
    number = "1234568"
    name = "Tagesgeld"
    type = 10
    balance = "50.00"

  [[bank.user]]
  login = "bob"
  name = "Bob Demo"
  pin = "12345"
  tan_methods = ["946"]
  decoupled = { pending_polls = 2, outcome = "approved" }

    [[bank.user.account]]
    number = "2345678"
    balance = "300.00"

  [[bank.user]]
  login = "carol"
  name = "Carol Demo"
  pin = "12345"
  tan_methods = ["921"]
  sca_on_login = "always"
  exempt_below = "30"

    [[bank.user.account]]
    number = "3456789"
    balance = "800.00"

  [[bank.user]]
  login = "dave"
  pin = "12345"
  locked = true

  [[bank.user]]
  login = "erin"
  pin = "12345"
  tan_methods = ["921", "946"]
  sca_on_login = "never"
  decoupled = { pending_polls = 0, outcome = "rejected" }

    [[bank.user.account]]
    number = "4567890"
    balance = "100.00"

  [[bank.user]]
  login = "gina"
  pin = "12345"
  tan_methods = ["921"]
  sca_on_login = "never"
  expire_after_messages = 2

  [[bank.user]]
  login = "frank"
  pin = "12345"
  tan_methods = ["921"]
  sca_on_login = "never"

    [[bank.user.account]]
    number = "5678901"
    balance = "100.00"

  [[bank.fault]]
  user = "frank"
  segment = "HKSAL"
  occurrence = 2
  code = "9010"
  text = "Saldo derzeit nicht abrufbar"

[[bank]]
id = "legacy"
bank_code = "99987654"
bic = "DEMODEKLXXX"
vop = false
vop_required = false
sign_responses = true
offer = { HKTAN = [6], HKSAL = [7], HKKAZ = [7], HKCCS = [1] }

  [[bank.tan_method]]
  function = "912"
  name = "Demo-TAN klassisch"

  [[bank.user]]
  login = "kim"
  pin = "12345"
  tan_methods = ["912"]
  sca_on_login = "never"

    [[bank.user.account]]
    number = "1234567"
    balance = "250.00"
"""


def make_server(**overrides: object) -> tuple[Server, FixedClock]:
    data = tomllib.loads(CONFIG)
    for key, value in overrides.items():
        data["bank"][0][key] = value
    clock = FixedClock(NOW)
    return Server(parse(data), clock), clock
