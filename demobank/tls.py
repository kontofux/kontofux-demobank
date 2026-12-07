"""Demo TLS certificates, created with the ``openssl`` command-line tool.

A private demo CA (EC P-256) signs a server certificate for ``localhost``,
``127.0.0.1`` and ``::1``. Clients trust ``ca.der`` / ``ca.pem`` explicitly
(README "Trusting the demo CA"); nothing is installed into a system trust
store. Keys are written with mode 0600 into ``<state_dir>/tls``.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

VALID_DAYS = "365"


@dataclass(frozen=True)
class TlsFiles:
    directory: Path

    @property
    def ca_pem(self) -> Path:
        return self.directory / "ca.pem"

    @property
    def ca_der(self) -> Path:
        return self.directory / "ca.der"

    @property
    def cert(self) -> Path:
        return self.directory / "server.pem"

    @property
    def key(self) -> Path:
        return self.directory / "server.key"

    def exist(self) -> bool:
        return all(p.exists() for p in (self.ca_pem, self.ca_der, self.cert, self.key))


class TlsError(RuntimeError):
    pass


def _openssl(*args: str) -> None:
    binary = shutil.which("openssl")
    if binary is None:
        raise TlsError("the 'openssl' command is needed to create the demo certificates")
    result = subprocess.run([binary, *args], capture_output=True, text=True, check=False)
    if result.returncode != 0:
        raise TlsError(f"openssl {args[0]} failed: {result.stderr.strip()}")


def create(directory: Path, hosts: tuple[str, ...] = ("localhost", "127.0.0.1", "::1")) -> TlsFiles:
    """Creates a new demo CA and server certificate (replacing older ones atomically)."""
    files = TlsFiles(directory)
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.TemporaryDirectory(dir=directory) as scratch:
        tmp = Path(scratch)
        ca_key, ca_pem, ca_der = tmp / "ca.key", tmp / "ca.pem", tmp / "ca.der"
        key, csr, cert, ext = tmp / "server.key", tmp / "server.csr", tmp / "server.pem", tmp / "server.ext"
        old_umask = os.umask(0o077)
        try:
            _openssl("ecparam", "-name", "prime256v1", "-genkey", "-noout", "-out", str(ca_key))
            _openssl(
                "req", "-x509", "-new", "-key", str(ca_key), "-sha256", "-days", VALID_DAYS,
                "-subj", "/CN=Kontofux Demobank CA (demo only)",
                "-addext", "basicConstraints=critical,CA:TRUE,pathlen:0",
                "-addext", "keyUsage=critical,keyCertSign,cRLSign",
                "-out", str(ca_pem),
            )
            _openssl("x509", "-in", str(ca_pem), "-outform", "DER", "-out", str(ca_der))
            _openssl("ecparam", "-name", "prime256v1", "-genkey", "-noout", "-out", str(key))
            _openssl("req", "-new", "-key", str(key), "-subj", "/CN=localhost", "-out", str(csr))
            names = ",".join(f"IP:{h}" if h[0].isdigit() or ":" in h else f"DNS:{h}" for h in hosts)
            ext.write_text(
                "basicConstraints=critical,CA:FALSE\n"
                "keyUsage=critical,digitalSignature\n"
                "extendedKeyUsage=serverAuth\n"
                f"subjectAltName={names}\n"
            )
            _openssl(
                "x509", "-req", "-in", str(csr), "-CA", str(ca_pem), "-CAkey", str(ca_key), "-CAcreateserial",
                "-sha256", "-days", VALID_DAYS, "-extfile", str(ext), "-out", str(cert),
            )
        finally:
            os.umask(old_umask)
        for source, target in ((ca_pem, files.ca_pem), (ca_der, files.ca_der), (cert, files.cert), (key, files.key)):
            os.replace(source, target)
        # The CA key is not kept: a new CA is created when certificates are renewed.
    files.key.chmod(0o600)
    return files
