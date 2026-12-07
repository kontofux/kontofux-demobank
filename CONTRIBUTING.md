# Contributing to the Kontofux demo bank

Thank you for helping. The demo bank is a test server: its value is that it
behaves exactly as the FinTS specification says, deterministically, and
never touches anything real. Contributions are licensed under the project
licence, GPL-3.0-or-later ([COPYING](COPYING)); no separate agreement or
sign-off is needed.

## Ground rules

- **The specification is the only source of truth.** Behaviour follows the
  FinTS 3.0 documents of Die Deutsche Kreditwirtschaft; cite the section
  (`[Formals] B.7.4`, see [docs/design.md](docs/design.md) §0). Where the
  specification is silent or contradicts itself, record the decision in
  `docs/design.md` §8.
- **Clean room.** The server shares no code with `kontofux-fints` and must
  not refer to it (`IndependenceTest` checks this). Never copy code, text or
  test data from other FinTS implementations.
- **Fictitious data only.** Names, IBANs, PINs and TANs in the
  configuration and tests are made up; IBANs use bank codes starting with 9
  (`demobank.formats.iban.make_de` computes the check digits). Never add
  real account data, real credentials or traces from a real bank.
- **Loopback only.** The server never talks to another server, and tests
  need no network beyond loopback.
- **Standard library only** at run time.

## Setup

Python ≥ 3.11 and `openssl`. For the XSD checks also `xmllint` (Debian and
Ubuntu: `libxml2-utils`) and the schemas in `tests/xsd/`:
`camt.052.001.08.xsd` and `pain.002.001.10.xsd` from the
[ISO 20022 message catalogue](https://www.iso20022.org/iso-20022-message-definitions),
`pain.001.001.09_GBIC_5.xsd` from the DFÜ-Abkommen Anlage 3 schemas of
Die Deutsche Kreditwirtschaft ([ebics.de](https://www.ebics.de/de/datenformate)).
Tests that need a missing schema are skipped.

The development tools are pinned in `requirements-dev.txt`:

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
```

## Local-only specification examples

The golden segments in `tests/golden/synthetic_*.txt` were written for this
project and always run. The specification's own examples are copyrighted by
Die Deutsche Kreditwirtschaft and are not part of the repository; if you
have the documents (cited as in [docs/design.md](docs/design.md) §0), you
can keep them locally, and the tests that read them run as well. Where a
file is absent, its tests are skipped with the message "local-only spec
vector … is absent" (`tests/golden_util.py`).

| Local file | Examples to transcribe |
|---|---|
| `tests/golden/spec_examples.txt` | the segment examples of [Formals] H.2.2 and H.2.4, [PINTAN] B.8.1 (HIPINS) and F.2.2, F.2.4, F.2.5 |
| `tests/golden/business_examples.txt` | the HKCAZ requests of the examples in [Messages] E.7.1 to E.7.3 |

Both files use the format of the synthetic ones: blocks separated by an empty
line, each with `# ref:` (the section), `# expect:` (`none` or the rule ids
the decoder must report, e.g. `DE-02`) and one segment, `'`-terminated. An
example that contradicts the data dictionary keeps its text and lists the
findings instead of being corrected. Never commit these files;
`git status` must not show them (add them to `.git/info/exclude`).

## Checks

CI runs these; run them before opening a pull request:

```sh
python3 -m unittest discover -s tests -t .   # every supported Python version in CI
.venv/bin/ruff check .
.venv/bin/mypy                                # strict, settings in pyproject.toml
.venv/bin/reuse lint
.venv/bin/python -m build                     # sdist and wheel
```

## Coding standards

- Fit the existing structure: a new segment version is a table in
  `demobank/schema/`, a new business transaction a table plus a handler in
  `demobank/handlers/`; every rejection is a rule in `demobank/rules.py`
  with its return code and specification section.
- Type hints everywhere (mypy strict); no `Any` where a type is known.
- Deterministic behaviour: time through the injected clock, identifiers from
  counters, scenarios from the configuration; no randomness.
- Every change in behaviour comes with a test: a synthetic golden example,
  a conformance case or an end-to-end dialog through
  `tests/fints_client.py`.
- Keep `README.md` (configuration keys, scenarios, supported transactions)
  and `docs/design.md` in step with the code.

## Commits and pull requests

- One concern per pull request; no unrelated reformatting.
- Commit messages: a short imperative subject line (≤ 72 characters), a
  blank line, then what changed and why.
- Add a line to the "Unreleased" section of [CHANGELOG.md](CHANGELOG.md) for
  every user-visible change.
- Fill in the pull request template, including the tests you ran.
- Every commit on `main` is signed. Pull requests are squash-merged, and
  GitHub signs the resulting commit; please sign your own commits too
  ([SSH or GPG signing](https://docs.github.com/en/authentication/managing-commit-signature-verification/signing-commits)).

## Use of AI tools

AI tools are welcome, including as the main author of the code. What we
judge is the result and the evidence of care, not who typed it.

1. **You are the author.** You submit under your name and are responsible
   for correctness, licensing and follow-up fixes.
2. **Understand the change, not every line.** You can explain what it does,
   why it is designed this way, its risks and how you verified it, and you
   answer review questions in your own words, not with pasted tool output.
3. **Verify.** New behaviour has tests, the checks above pass locally, the
   pull request says what you ran, and you have read the whole diff.
4. **Follow the project:** one concern per pull request, the design
   document and conventions, no unrelated rewrites or generated filler.
5. **Disclose** the tools you used, and for what, in one line in the pull
   request.
6. **Higher bar for protocol behaviour:** it must be backed by the FinTS
   specification or documented bank behaviour, never by a tool's guess.
7. **Humans only in the conversation:** no autonomous agents opening issues
   or pull requests or commenting (Dependabot excepted).

Maintainers may close pull requests that show no sign of this verification
without a detailed review. This policy applies to everyone, maintainers
included.
