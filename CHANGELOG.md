# Changelog

All notable changes to this project are documented in this file. The format
follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the
project uses [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- FinTS 3.0 PIN/TAN server for development: anonymous and personal dialogs,
  BPD/UPD, synchronisation, two-step TAN (text and decoupled), TAN media,
  SEPA accounts, balances, statements (MT940 and camt.052, with touchdown),
  transfers (single, instant, scheduled), standing orders and Verification
  of Payee.
- Scenarios configured in `demobank.toml`: SCA at login, exemptions, PIN
  lock, dialog expiry, payee-check outcomes and injected faults.
- Per-dialog traces with masked PIN/TAN, and a command-line trace viewer.
