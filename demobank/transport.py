"""HTTPS transport: one POST per FinTS message, Base64 body in both directions.

The FinTS documents only define https as communication service 3 and the
filter function MIM (MIME Base64) ([Formals] data dictionary
"Kommunikationsdienst", "Filterfunktion"); method, content type and status
codes are convention (design §8). This server follows what clients and banks
do and is tolerant where the specs are silent:

* ``POST /fints/<bank-id>``; any request content type is accepted.
* Request body: Base64 with or without line breaks/whitespace, padding
  optional; an unencoded FinTS message (starting with ``HNHBK:``) is accepted
  with a warning in the trace (rule HTTP-02).
* Response: ``200`` with ``Content-Type: text/plain; charset=US-ASCII`` and
  Base64 without line breaks for every FinTS answer, errors included (the
  FinTS return codes carry the error). Only non-FinTS problems use other
  statuses: 404 unknown bank, 405 not POST, 413 body too large.
* ``Content-Length`` always, ``Connection: close``, TLS ``close_notify`` on close.
"""

from __future__ import annotations

import base64
import binascii
import http.server
import socket
import ssl
import threading
import time
from typing import Any

from . import envelope, rules
from .engine import Outcome, Server
from .rules import Finding, Severity
from .trace import MessageTrace, TraceStore, printable

CONTENT_TYPE = "text/plain; charset=US-ASCII"
PATH_PREFIX = "/fints/"


def decode_body(body: bytes) -> tuple[bytes, Finding | None]:
    """FinTS bytes from the HTTP body; the finding says how it was (mis)encoded."""
    stripped = body.strip()
    if stripped.startswith(b"HNHBK:"):
        return stripped, Finding(rules.HTTP_UNFILTERED, "body is an unencoded FinTS message", "HTTP body", severity=Severity.WARNING)
    compact = b"".join(stripped.split())
    compact += b"=" * (-len(compact) % 4)
    try:
        return base64.b64decode(compact, validate=True), None
    except (binascii.Error, ValueError):
        preview = printable(stripped[:40])
        return b"", Finding(rules.HTTP_NOT_BASE64, f"body is not Base64 (starts with {preview!r})", "HTTP body")


class FinTSHandler(http.server.BaseHTTPRequestHandler):
    server_version = "kontofux-demobank"
    protocol_version = "HTTP/1.1"
    app: Server
    traces: TraceStore

    def do_POST(self) -> None:  # noqa: N802 - http.server API
        bank_id = self.path[len(PATH_PREFIX) :].strip("/") if self.path.startswith(PATH_PREFIX) else ""
        if bank_id not in self.app.banks:
            self._plain(404, f"unknown bank; use {PATH_PREFIX}<bank-id> with one of: {', '.join(self.app.banks)}\n")
            return
        try:
            length = int(self.headers.get("Content-Length", ""))
        except ValueError:
            self._plain(411, "Content-Length required\n")
            return
        limit = self.app.config.max_message_bytes * 4 // 3 + 1024  # Base64 overhead and line breaks
        if length < 0 or length > limit:
            self._plain(413, f"body larger than {limit} bytes\n")
            return
        body = self.rfile.read(length)
        trace = MessageTrace(bank_id, time.strftime("%Y-%m-%d %H:%M:%S"))
        message, problem = decode_body(body)
        if problem is not None and problem.severity is Severity.ERROR:
            abort = envelope.Abort(problem)
            trace.finding(problem)
            trace.lines.insert(0, f"=== {trace.time}  bank {bank_id}  (not a FinTS message, {len(body)} bytes)  ->")
            trace.summary = f"{bank_id} - -> ABORT {problem.rule.code} {problem.rule.id}: {problem.detail}"
            self._send(Outcome(envelope.abort_message(abort, "")))
            self.traces.commit(trace)
            return
        with self.server.lock:  # type: ignore[attr-defined]
            outcome = self.app.handle(bank_id, message, trace)
        if problem is not None:
            trace.finding(problem)
        self.traces.commit(trace)
        self._send(outcome)

    def do_GET(self) -> None:  # noqa: N802
        self._not_allowed()

    do_PUT = do_DELETE = do_GET  # noqa: N815

    def _not_allowed(self) -> None:
        self.send_response(405)
        self.send_header("Allow", "POST")
        self._finish_plain("FinTS expects HTTP POST with a Base64 body\n")

    def _plain(self, status: int, text: str) -> None:
        self.send_response(status)
        self._finish_plain(text)

    def _finish_plain(self, text: str) -> None:
        data = text.encode()
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(data)
        self.close_connection = True

    def _send(self, outcome: Outcome) -> None:
        if outcome.delay_ms:
            time.sleep(outcome.delay_ms / 1000)
        if outcome.close_connection or outcome.body is None:
            self.close_connection = True
            try:
                self.connection.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            return
        data = base64.b64encode(outcome.body)
        self.send_response(outcome.http_status)
        self.send_header("Content-Type", CONTENT_TYPE)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(data)
        self.close_connection = True

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002 - http.server API
        return  # the trace store reports every message


class DemoHTTPServer(http.server.ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address: tuple[str, int], handler: type[FinTSHandler], context: ssl.SSLContext | None) -> None:
        self.lock = threading.Lock()
        self.context = context
        family = socket.AF_INET6 if ":" in address[0] else socket.AF_INET
        self.address_family = family
        super().__init__(address, handler)

    def get_request(self) -> tuple[socket.socket, Any]:
        sock, address = super().get_request()
        if self.context is not None:
            sock.settimeout(30)
            sock = self.context.wrap_socket(sock, server_side=True, do_handshake_on_connect=False)
        return sock, address

    def finish_request(self, request: Any, client_address: Any) -> None:
        if isinstance(request, ssl.SSLSocket):
            try:
                request.do_handshake()
            except (ssl.SSLError, OSError):
                return  # the client rejected the certificate or spoke plain HTTP
        super().finish_request(request, client_address)

    def shutdown_request(self, request: Any) -> None:
        if isinstance(request, ssl.SSLSocket):
            try:
                request.unwrap()  # sends close_notify
            except (ssl.SSLError, OSError, ValueError):
                pass
        super().shutdown_request(request)


def tls_context(cert: str, key: str) -> ssl.SSLContext:
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(cert, key)
    return context


def make_server(app: Server, traces: TraceStore, context: ssl.SSLContext | None, host: str, port: int) -> DemoHTTPServer:
    handler = type("BoundHandler", (FinTSHandler,), {"app": app, "traces": traces})
    return DemoHTTPServer((host, port), handler, context)
