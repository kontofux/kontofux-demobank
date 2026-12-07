"""HTTPS transport with generated demo certificates (needs the openssl command)."""

from __future__ import annotations

import base64
import http.client
import shutil
import ssl
import tempfile
import threading
import unittest
from pathlib import Path

from demobank import tls
from demobank.trace import TraceStore
from demobank.transport import decode_body, make_server, tls_context
from tests.fints_client import Client, Response
from tests.fixtures import make_server as make_app


class DecodeBodyTest(unittest.TestCase):
    def test_base64_with_line_breaks_and_missing_padding(self) -> None:
        encoded = base64.b64encode(b"HNHBK:1:3+x'").rstrip(b"=")
        wrapped = encoded[:8] + b"\r\n" + encoded[8:]
        self.assertEqual(decode_body(wrapped), (b"HNHBK:1:3+x'", None))

    def test_unencoded_message_is_accepted_with_warning(self) -> None:
        data, finding = decode_body(b"HNHBK:1:3+x'")
        self.assertEqual(data, b"HNHBK:1:3+x'")
        self.assertEqual(finding.rule.id, "HTTP-02")

    def test_garbage_is_rejected(self) -> None:
        _, finding = decode_body(b"<html>hello</html>")
        self.assertEqual(finding.rule.id, "HTTP-01")


@unittest.skipIf(shutil.which("openssl") is None, "openssl not installed")
class HttpsServerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.directory = tempfile.TemporaryDirectory()
        base = Path(cls.directory.name)
        cls.files = tls.create(base / "tls")
        cls.app, _ = make_app()
        cls.traces = base / "traces"
        cls.httpd = make_server(cls.app, TraceStore(cls.traces), tls_context(str(cls.files.cert), str(cls.files.key)), "127.0.0.1", 0)
        cls.port = cls.httpd.server_address[1]
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.directory.cleanup()

    def request(self, method: str, path: str, body: bytes = b"", host: str = "localhost") -> http.client.HTTPResponse:
        context = ssl.create_default_context(cafile=str(self.files.ca_pem))
        connection = http.client.HTTPSConnection(host, self.port, context=context, timeout=10)
        connection.request(method, path, body, {"Content-Type": "application/octet-stream"})
        response = connection.getresponse()
        response.body = response.read()  # type: ignore[attr-defined]
        connection.close()
        return response

    def message(self) -> bytes:
        client = Client(self.app, anonymous=True)
        return client.message(["HKIDN:2+280:99912345+9999999999+0+0", "HKVVB:3+0+0+0+DemoTestClient+1.0"], number=1)

    def test_post_base64_message(self) -> None:
        response = self.request("POST", "/fints/demo", base64.b64encode(self.message()))
        self.assertEqual(response.status, 200)
        self.assertEqual(response.getheader("Content-Type"), "text/plain; charset=US-ASCII")
        decoded = Response.of(base64.b64decode(response.body), None)  # type: ignore[attr-defined]
        self.assertIn("0020", decoded.codes())

    def test_certificate_is_valid_for_ip_and_name(self) -> None:
        for host in ("localhost", "127.0.0.1"):
            self.assertEqual(self.request("POST", "/fints/demo", base64.b64encode(self.message()), host).status, 200)

    def test_unencoded_message(self) -> None:
        response = self.request("POST", "/fints/demo", self.message())
        self.assertEqual(response.status, 200)
        self.assertTrue(base64.b64decode(response.body).startswith(b"HNHBK"))  # type: ignore[attr-defined]

    def test_garbage_gets_a_fints_abort_message(self) -> None:
        response = self.request("POST", "/fints/demo", b"<<not fints>>")
        decoded = Response.of(base64.b64decode(response.body), None)  # type: ignore[attr-defined]
        self.assertEqual(decoded.codes(), ["9110", "9800"])

    def test_wrong_method_and_unknown_bank(self) -> None:
        response = self.request("GET", "/fints/demo")
        self.assertEqual((response.status, response.getheader("Allow")), (405, "POST"))
        self.assertEqual(self.request("POST", "/fints/nope", b"x").status, 404)

    def test_untrusted_client_fails_the_handshake(self) -> None:
        connection = http.client.HTTPSConnection("localhost", self.port, context=ssl.create_default_context(), timeout=10)
        with self.assertRaises(ssl.SSLError):
            connection.request("POST", "/fints/demo", b"x")
        connection.close()

    def test_traces_are_written(self) -> None:
        self.request("POST", "/fints/demo", base64.b64encode(self.message()))
        self.assertTrue(list(self.traces.glob("demo-*.log")))


if __name__ == "__main__":
    unittest.main()
