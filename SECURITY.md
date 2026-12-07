# Security policy

The demo bank is a test server for development. It is meant to run on
loopback with fictitious data and a private demo certificate authority, and
it is not hardened for any other use.

## Reporting a vulnerability

Report vulnerabilities privately through GitHub:
<https://github.com/kontofux/kontofux-demobank/security/advisories/new>.
Please do not open a public issue for them. The maintainers will
acknowledge the report and coordinate the fix and its disclosure with you.

## Scope

In scope, for example:

- the server reading or writing files outside its state directory, or
  executing anything supplied by a client;
- the server accepting connections from other hosts although it is
  configured for loopback, or serving plain HTTP on a non-loopback address;
- PINs or TANs appearing unmasked in traces or console output;
- generated TLS keys or the trace directory being readable by other users.

Out of scope: denial of service by a local client, and anything that
requires the operator to configure a non-loopback `listen` address (the
server must never be exposed to a network).

## What never to post publicly

Never post credentials, real IBANs or other account data, or unredacted
traces of a real bank dialog, in issues, pull requests or advisories. The
demo bank never needs them: reproduce a problem with the fictitious data in
`demobank.toml`.
