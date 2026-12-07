"""Command line: ``python3 -m demobank serve | init-tls | check-config | trace``."""

from __future__ import annotations

import argparse
import io
import json
import sys
from pathlib import Path

from . import config as config_mod
from . import tls
from .config import ConfigError
from .engine import Server
from .trace import TraceStore, list_traces
from .transport import make_server, tls_context

DEFAULT_CONFIG = Path("demobank.toml")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="demobank", description="Kontofux FinTS 3.0 demo bank (PIN/TAN, demo data only)")
    parser.add_argument("-c", "--config", type=Path, default=DEFAULT_CONFIG, help="configuration file (default: demobank.toml)")
    commands = parser.add_subparsers(dest="command", required=True)
    serve = commands.add_parser("serve", help="run the server")
    serve.add_argument("--insecure-http", action="store_true", help="plain HTTP instead of HTTPS (loopback only, for curl debugging)")
    serve.add_argument("-q", "--quiet", action="store_true", help="no per-message console lines")
    commands.add_parser("init-tls", help="create a new demo CA and server certificate")
    commands.add_parser("check-config", help="validate the configuration and print a summary")
    trace = commands.add_parser("trace", help="inspect dialog traces")
    trace_commands = trace.add_subparsers(dest="trace_command", required=True)
    trace_commands.add_parser("list", help="list traces, newest first")
    show = trace_commands.add_parser("show", help="print one dialog trace")
    show.add_argument("id", help="trace id from 'trace list' (e.g. demo-DEMO000001), or a unique prefix/suffix")
    show.add_argument("--json", action="store_true", help="print the machine-readable JSON lines")
    args = parser.parse_args(argv)

    try:
        cfg = config_mod.load(args.config)
    except (ConfigError, OSError) as error:
        print(f"configuration error: {error}", file=sys.stderr)
        return 2
    if args.command == "check-config":
        return _check(cfg)
    if args.command == "init-tls":
        files = tls.create(cfg.state_dir / "tls")
        print(f"created {files.ca_pem}, {files.ca_der}, {files.cert}, {files.key}")
        return 0
    if args.command == "trace":
        return _trace(cfg.state_dir / "traces", args)
    return _serve(cfg, args.insecure_http, args.quiet)


def _check(cfg: config_mod.ServerConfig) -> int:
    try:
        server = Server(cfg)
    except ConfigError as error:
        print(f"configuration error: {error}", file=sys.stderr)
        return 2
    for bank_id, runtime in server.banks.items():
        bank = runtime.bank
        print(f"bank {bank_id}: {bank.name}, BLZ {bank.bank_code}, URL {runtime.url}")
        offers = ", ".join(f"{code}:{'/'.join(map(str, versions))}" for code, versions in runtime.offered.items())
        print(f"  offers: {offers}")
        for user in bank.users:
            accounts = ", ".join(f"{a.iban} ({len(a.bookings)} bookings)" for a in user.accounts)
            print(f"  user {user.login}: methods {', '.join(user.tan_methods)}; sca_on_login={user.sca_on_login}; accounts: {accounts or 'none'}")
    return 0


def _trace(directory: Path, args: argparse.Namespace) -> int:
    if not directory.is_dir():
        print(f"no traces yet in {directory}", file=sys.stderr)
        return 1
    if args.trace_command == "list":
        for trace_id, first in list_traces(directory):
            print(f"{trace_id:28} {first[4:]}")
        return 0
    matches = [p for p in directory.glob("*.log") if p.stem == args.id] or [
        p for p in directory.glob("*.log") if p.stem.startswith(args.id) or p.stem.endswith(args.id)
    ]
    if len(matches) != 1:
        print(f"{len(matches)} traces match {args.id!r}; use 'trace list'", file=sys.stderr)
        return 1
    path = matches[0].with_suffix(".jsonl") if args.json else matches[0]
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            if args.json:
                print(json.dumps(json.loads(line), ensure_ascii=False, indent=2))
            else:
                print(line, end="")
    return 0


def _serve(cfg: config_mod.ServerConfig, insecure_http: bool, quiet: bool) -> int:
    if insecure_http and cfg.host not in ("127.0.0.1", "::1", "localhost"):
        print("--insecure-http is only allowed on a loopback address", file=sys.stderr)
        return 2
    try:
        app = Server(cfg)
    except ConfigError as error:
        print(f"configuration error: {error}", file=sys.stderr)
        return 2
    context = None
    scheme = "http"
    if not insecure_http:
        files = tls.TlsFiles(cfg.state_dir / "tls")
        if not files.exist():
            files = tls.create(files.directory)
            print(f"created demo certificates in {files.directory}")
        context = tls_context(str(files.cert), str(files.key))
        scheme = "https"
        print(f"clients must trust {files.ca_der} (DER) or {files.ca_pem} (PEM)")
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(line_buffering=True)  # console lines appear immediately
    traces = TraceStore(cfg.state_dir / "traces", cfg.trace_keep, None if quiet else print)
    httpd = make_server(app, traces, context, cfg.host, cfg.port)
    for bank_id in app.banks:
        print(f"bank {bank_id}: {scheme}://{_display(cfg.host)}:{httpd.server_address[1]}/fints/{bank_id}")
    print(f"traces: {cfg.state_dir / 'traces'}   (python3 -m demobank trace list)")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("stopped")
    finally:
        httpd.server_close()
    return 0


def _display(host: str) -> str:
    return f"[{host}]" if ":" in host else host
