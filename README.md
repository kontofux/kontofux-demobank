# Kontofux demo bank

[![CI](https://github.com/kontofux/kontofux-demobank/actions/workflows/ci.yml/badge.svg)](https://github.com/kontofux/kontofux-demobank/actions/workflows/ci.yml)
[![Licence: GPL-3.0-or-later](https://img.shields.io/badge/licence-GPL--3.0--or--later-blue)](COPYING)
[![REUSE status](https://api.reuse.software/badge/github.com/kontofux/kontofux-demobank)](https://api.reuse.software/info/github.com/kontofux/kontofux-demobank)

A small local FinTS 3.0 server (PIN/TAN) with demo data, so that the
[Kontofux](https://github.com/kontofux/kontofux) app and the
[kontofux-fints](https://github.com/kontofux/kontofux-fints) library can be
tested end to end without a real bank.

**This is a test server for development only.** It holds no real money and
no real accounts, it listens on loopback by default, and it uses a private,
self-signed demo certificate authority that nothing trusts by default. Never
expose it to a network, and never use real names, account numbers or
credentials in its configuration.

- The FinTS specification of Die Deutsche Kreditwirtschaft is its only
  source of truth. It shares no code with `kontofux-fints`, so that client
  and server cannot agree on the same mistake ([design](docs/design.md)).
- Python ≥ 3.11, standard library only. The `openssl` command-line tool
  creates the demo certificates.
- Every name, IBAN, PIN and TAN in the data is fictitious; the bank codes
  start with 9, which no real bank uses.
- All state (TLS files, traces) lives in `var/` inside the checkout, which
  is git-ignored. Account changes live in memory only: a restart resets
  everything to `demobank.toml`.

Status: unreleased; used by the Kontofux developers. Changes are listed in
[CHANGELOG.md](CHANGELOG.md).

## Quick start

```sh
python3 -m demobank check-config    # validate demobank.toml, print banks, users, accounts
python3 -m demobank serve           # HTTPS on https://127.0.0.1:3443/fints/<bank-id>
```

On its first start, `serve` creates a demo CA and a server certificate in
`var/tls/`. To replace them, run `python3 -m demobank init-tls`. Every
message prints one console line, and the full trace goes to `var/traces/`.
Stop the server with Ctrl+C.

Logins in the shipped `demobank.toml` (every PIN is `12345`, and the text TAN
is `123456`):

| Bank (URL path) | Login | What it shows |
|---|---|---|
| `demo` | `alice` | Standard user: text TAN (`921`) or decoupled (`946`), SCA at the first login per system ID, Girokonto with bookings in pages of 5, Tagesgeld |
| `demo` | `bob` | Decoupled approval that stays pending for 2 status queries |
| `demo` | `carol` | SCA at every login; payments below 30 EUR need no TAN (3076) |
| `demo` | `dave` | Locked PIN (9930) |
| `demo` | `erin` | Dialogs expire after 2 messages, decoupled approvals are rejected, and the first balance query fails with an injected 9010 |
| `legacy` | `kim` | Conservative bank: HKTAN #6 only, MT940 only, no Verification of Payee, signed responses |

The bank code is `99912345` for `demo` and `99987654` for `legacy`. Bank codes
starting with 9 lie outside the Bundesbank clearing areas 1–8, so no real bank
uses them. Payees for Verification of Payee are listed under
`[[bank.payee]]`: "Erika Mustermann" matches, a pending payee, and an
unavailable one.

## Trusting the demo CA

The server uses a private CA that nothing trusts by default. Trust it
explicitly in the client; never install it into a system trust store.

| Client | How |
|---|---|
| Kontofux app | Only in dev mode: start the demo bank, then the app with `KONTOFUX_DEMOBANK_CA=<absolute path to var/tls/ca.der> kontofux --dev`. The app pins that CA instead of the system roots, connects only to loopback servers, and knows the demo bank codes `99912345` (`…/fints/demo`) and `99987654` (`…/fints/legacy`). See the app's `docs/development.md`. |
| `kontofux-fints` | `kontofux-fints-http`: `Builder::root_certificate(std::fs::read("var/tls/ca.der")?)` and `.without_platform_roots()` (pins the demo CA). The URL must be `https://…`, because the library refuses plain HTTP by design. The library's `CONTRIBUTING.md` describes the manual interoperability run. |
| curl | `curl --cacert var/tls/ca.pem -X POST --data-binary @message.b64 https://localhost:3443/fints/demo` |
| Python | `ssl.create_default_context(cafile="var/tls/ca.pem")` |

The certificate is valid for `localhost`, `127.0.0.1` and `::1`.
`serve --insecure-http` serves plain HTTP on loopback, for debugging with
tools that cannot use TLS.

## HTTP binding

The FinTS documents only define https as "Kommunikationsdienst 3" and the
Base64 filter `MIM` ([Formals] data dictionary). Everything else follows what
clients actually do ([design](docs/design.md) §8):

- Requests are `POST /fints/<bank-id>`, with any `Content-Type`. The body is
  Base64, with or without line breaks, and padding is optional. An unencoded
  message that starts with `HNHBK:` is accepted with a warning in the trace.
- Responses are `200 OK` with `text/plain; charset=US-ASCII` and Base64
  without line breaks, for every FinTS answer including errors. Other
  statuses are used only for non-FinTS problems: `404` unknown bank, `405`
  not POST, `413` body too large.

## Demo data and scenarios

Everything the server reacts to is in **`demobank.toml`**. Edit it, or copy
it and start with `python3 -m demobank -c my.toml serve`.
`check-config` reports every mistake with its key path (for example
`bank[0].user[1].account[0].iban: … has wrong check digits`). Write amounts
as strings (`"12.50"`). Booking `day`s are relative to the server's date: `0`
is today, `-3` is three days ago. Set `[server] today = "2026-12-04"` to make
runs reproducible.

| Table | Keys (default) |
|---|---|
| `[server]` | `listen` ("127.0.0.1:3443"), `state_dir` ("var"), `today`, `dialog_timeout_s` (300), `max_message_kb` (1024), `trace_keep` (200 dialogs) |
| `[[bank]]` | `id` (URL path), `name`, `bank_code` (8 digits), `bic`, `bpd_version`/`upd_version` (1; raise them to make clients refetch), `registered_products` (["*"]), `sign_responses` (false), `pin_attempts` (3), `tan_timeout_s` (300), `instant_limit` ("100000"), `vop` (true), `vop_required` (false), `vop_report` ("deg" or "pain002"), `offer` (see below), `tan_required` (map GV → bool; overrides HIPINS) |
| `[[bank.tan_method]]` | `function` (900–997), `name` (≤ 30), `kind` ("text" or "decoupled"), `needs_medium` (false) |
| `[[bank.user]]` | `login`, `customer_id` (= login), `name`, `pin`, `tan` ("123456"), `tan_methods` (all), `sca_on_login` ("first", "always" or "never"), `exempt_below` (amount), `decoupled = { pending_polls = 1, outcome = "approved", "rejected" or "expired" }`, `locked`, `expire_after_messages` |
| `[[bank.user.tan_medium]]` | `name`, `kind` ("M", "G", "A" or "S"), `phone_masked` |
| `[[bank.user.account]]` | `number` (≤ 10 digits), `iban` (derived from bank code and number), `name`, `currency` ("EUR"), `balance` (booked balance today), `limit` (overdraft), `type` (1), `page_size` (50, entries per statement page) |
| `[[bank.user.account.booking]]` | `day`, `amount` (negative = debit), `name`, `iban`, `purpose`, `bic`, `gvc` (DK transaction code), `booked` (true; false = pending) |
| `[[bank.payee]]` | `iban`, `name` (the registered account holder), `vop` ("match", "unavailable", "pending" or "failed"), `pending_polls` |
| `[[bank.fault]]` | criteria `user`, `segment`, `occurrence` (1 = first match, 0 = every time); actions `code` + `text`, `http_status`, `close_connection`, `delay_ms` |

`offer = { HKTAN = [7], HKSAL = [8], … }` restricts the bank to the listed
transactions and versions. Without it, a bank offers everything the server
implements. Use it to test version negotiation and conservative banks.

How each scenario is triggered (deterministic, with no randomness):

| Scenario | How |
|---|---|
| Wrong PIN, then a lock after `pin_attempts` tries | Use a wrong PIN: 9942, then 9931 (with the attempt count), then 9930 |
| Locked PIN | `locked = true` |
| SCA at login or not | `sca_on_login`: 0030 with a challenge, or 3076 with a dummy HITAN ("noref"/"nochallenge") |
| TAN needed or not | HIPINS per business transaction (`tan_required`) and `exempt_below` |
| Wrong TAN, or a TAN used twice | Send another TAN (9941), or repeat the TAN step (9943) |
| Decoupled pending, then approved, rejected or expired | `decoupled` on the user; poll with HKTAN TAN-Prozess S (3956 while pending) |
| Touchdown with N pages | `page_size` on the account; 3040 carries the Aufsetzpunkt |
| Unsupported segment version | `offer`, or send an old or unknown version: 9180 or 9110 |
| Dialog timeout | `dialog_timeout_s`, or `expire_after_messages` on the user: 9800 |
| Verification of Payee | The payee name against `[[bank.payee]]` or an own account holder: exact → RCVC, same words ignoring case, umlauts, punctuation and order → RVMC with the registered name, otherwise RVNM. An unknown IBAN → RVNA (AG03); `vop = "unavailable"` → RVNA (AB11); `"pending"` → PDNG with polling; `"failed"` → 9250 |
| Unregistered product | `registered_products`: 9078 + 9800, and 3078/3079 |
| Anything else | `[[bank.fault]]` (return codes, HTTP status, dropped connection, delay) |

## Reading traces

```sh
python3 -m demobank trace list                  # dialogs, newest first
python3 -m demobank trace show DEMO000007       # one dialog: every message in and out
python3 -m demobank trace show DEMO000007 --json
```

For each message, a trace shows the following:

1. The raw bytes.
2. Every segment decoded with the spec's element names.
3. Every finding as `ERROR <rule id> <segment › element>: <what was expected and found> [<spec section>]`.
4. The state changes (dialog opened, SCA required, VoP result, fault fired, …).
5. The response, both decoded and raw.

Every rejection the client receives names its rule in the return text, for
example `Inhalt zu lang (DE-03, DEMO000007#3)`. Use that rule id and the
dialog/message pointer to find the full explanation in the trace. All rules,
their return codes and spec references are in `demobank/rules.py`.

PIN and TAN are masked in the raw bytes with `*` of the same length, so that
binary lengths stay valid. The decoded view shows `<PIN len=5 ok>`. The
trace directory is readable only by its owner, and only the newest
`trace_keep` dialogs are kept.

## Supported business transactions

| Area | Segments (versions) |
|---|---|
| Dialog | anonymous dialog, HKIDN 2, HKVVB 3, HKSYN 3 (mode 0), HKEND 1, BPD/UPD (HIBPA 3, HIKOM 4, HISHV 3, HIPINS 1, HITANS 6/7, HIUPA 4, HIUPD 6) |
| Security | HNVSK 3 / HNVSD 1 (PIN/TAN plain-text envelope), HNSHK 4 / HNSHA 2, profiles PIN:1 and PIN:2 |
| Strong customer authentication | HKTAN 6/7, process variant 2: TAN-Prozess 4 → 2, decoupled with S; SCA at login (HKIDN) |
| TAN media | HKTAB 5 |
| Accounts and balances | HKSPA 1/2/3, HKSAL 7/8 |
| Statements | HKKAZ 7 (MT940), HKCAZ 1 (camt.052.001.08), both with touchdown |
| Transfers | HKCCS 1 (pain.001.001.09), HKIPZ 1/2 + HKIPS 1 (instant), HKCSE 1 / HKCSB 1/2 / HKCSL 1 (scheduled) |
| Standing orders | HKCDE 1, HKCDB 1, HKCDN 1, HKCDL 1 |
| Verification of Payee | HKVPP 1 (with polling), HKVPA 1; results as a DEG or as pain.002.001.10 |

Limits: pending entries are only delivered through HKCAZ (MT942 for HKKAZ is
not implemented). Not implemented either:

- batch transfers, VoP opt-out, PDF statements, the status log, PIN
  management;
- multi-signature;
- process variant 1;
- chipTAN and photoTAN (the TAN procedure abstraction in `demobank/sca.py`
  already has the `Challenge HHD_UC` slot for them);
- HBCI key files and chip cards, FinTS 4.1.

Repeated elements that are not last must be padded, as [Formals] H.1.5
requires.

## Tests

```sh
python3 -m unittest discover -s tests -t .
```

The suite needs no network beyond loopback. It contains:

- golden segments written for this project (`tests/golden/synthetic_*.txt`),
  and the specification's own examples where a developer keeps them
  locally (skipped otherwise, see [CONTRIBUTING.md](CONTRIBUTING.md));
- conformance tests generated for every segment version;
- end-to-end dialogs for every scenario;
- HTTPS with real certificates (needs `openssl`);
- XSD validation of the camt.052, pain.001 and pain.002 documents (needs
  `xmllint` and the schemas in `tests/xsd/`, see
  [CONTRIBUTING.md](CONTRIBUTING.md); skipped otherwise);
- invariants: every rule is used, no error code is sent without a rule, and
  the code never refers to the client library.

[CONTRIBUTING.md](CONTRIBUTING.md) lists the checks CI runs (ruff, mypy,
REUSE) and how to contribute.

## Layout

```
demobank/
  syntax.py        wire syntax ([Formals] H.1)
  schema/          declarative segment tables (core DSL, admin, PIN/TAN, business)
  envelope.py      message frame, HNVSK/HNVSD, abort message
  engine.py        message pipeline: dialog, security, faults, SCA, VoP, handlers, reply
  handlers/        one module per business-transaction family
  formats/         MT940, camt.052, pain.001 reader, pain.002 (VoP), IBAN
  sca.py vop.py    TAN procedures and pending orders; name matching
  params.py        BPD/UPD generation
  rules.py         every rule: id, return code, spec section
  config.py        demobank.toml loader
  trace.py         per-dialog traces
  transport.py tls.py cli.py
docs/design.md     how the server is built and why
tests/             unittest suite, golden files
```

## Contributing, security, licence

Contributions are welcome; see [CONTRIBUTING.md](CONTRIBUTING.md). AI tools
may be used, under the verification and disclosure rules in
[CONTRIBUTING.md, "Use of AI tools"](CONTRIBUTING.md#use-of-ai-tools).
Report vulnerabilities privately as described in [SECURITY.md](SECURITY.md).
Everyone taking part follows the [Code of Conduct](CODE_OF_CONDUCT.md).

Kontofux demo bank is free software under the GNU General Public License,
version 3 or later ([COPYING](COPYING)). The repository follows the
[REUSE](https://reuse.software) specification; `REUSE.toml` records the
licence of every file.
