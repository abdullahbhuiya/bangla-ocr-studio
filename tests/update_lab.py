"""A miniature publisher and installed program for the update tests.

It uses the real publisher tools, a real HTTPS server on this computer and the
real update service. Only the files inside the components are small stand-ins.
"""

from __future__ import annotations

import base64
import datetime as dt
import http.server
import importlib.util
import ipaddress
import json
import ssl
import sys
import threading
from pathlib import Path
from typing import Any

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.x509.oid import NameOID

from app.paths import Layout
from app.updates import signing
from app.updates.components import component

ROOT = Path(__file__).resolve().parent.parent


def publisher_tool(name: str) -> Any:
    folder = str(ROOT / "publisher")
    if folder not in sys.path:
        sys.path.insert(0, folder)
    spec = importlib.util.spec_from_file_location(name, ROOT / "publisher" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def make_certificate(folder: Path) -> tuple[Path, Path]:
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Bangla OCR Studio test server")])
    now = dt.datetime.now(dt.UTC)
    certificate = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(days=1))
        .not_valid_after(now + dt.timedelta(days=30))
        .add_extension(
            x509.SubjectAlternativeName([x509.DNSName("localhost"), x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]),
            critical=False,
        )
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .sign(key, hashes.SHA256())
    )
    cert_file, key_file = folder / "server.pem", folder / "server.key"
    cert_file.write_bytes(certificate.public_bytes(serialization.Encoding.PEM))
    key_file.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
        )
    )
    return cert_file, key_file


class Server:
    """HTTPS file server that can misbehave on request."""

    def __init__(self, folder: Path, cert: Path, key: Path) -> None:
        self.folder = folder
        self.requests: list[tuple[str, str]] = []
        self.cut_after: dict[str, list[int]] = {}  # file name -> bytes to send before each hang-up
        self.redirect: dict[str, str] = {}
        lab = self

        class Handler(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args: Any) -> None:
                pass

            def do_GET(self) -> None:
                name = self.path.lstrip("/")
                wanted = self.headers.get("Range", "")
                lab.requests.append((name, wanted))
                if name in lab.redirect:
                    self.send_response(302)
                    self.send_header("Location", lab.redirect[name])
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                path = lab.folder / name
                if not path.is_file():
                    self.send_error(404)
                    return
                data = path.read_bytes()
                start = int(wanted.removeprefix("bytes=").rstrip("-")) if wanted else 0
                self.send_response(206 if start else 200)
                self.send_header("Content-Length", str(len(data) - start))
                if start:
                    self.send_header("Content-Range", f"bytes {start}-{len(data) - 1}/{len(data)}")
                self.end_headers()
                body = data[start:]
                cuts = lab.cut_after.get(name)
                if cuts:
                    self.wfile.write(body[: cuts.pop(0)])
                    self.wfile.flush()
                    self.connection.close()
                    return
                self.wfile.write(body)

        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(cert, key)
        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.httpd.daemon_threads = True
        self.httpd.handle_error = lambda *args: None  # hang-ups are part of the tests
        self.httpd.socket = context.wrap_socket(self.httpd.socket, server_side=True)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    @property
    def url(self) -> str:
        return f"https://localhost:{self.httpd.server_address[1]}/"

    def stop(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()


VERSIONS = {
    "app": "1.0.0",
    "tesseract": "5.5.6",
    "model-ben": "4.1.0",
    "model-eng": "4.1.0",
    "ocr-pipeline": "17.15.1",
    "pdf-engine": "2026.12.1",
    "fonts": "3.11",
}
REQUIRES = {
    "app": {"tesseract": ">=5.5,<6", "ocr-pipeline": ">=17.15,<18", "pdf-engine": ">=2026.12"},
    "ocr-pipeline": {"app": ">=1.0,<2", "tesseract": ">=5.5", "pdf-engine": ">=2026.12"},
}


def write_component(app_dir: Path, name: str, version: str) -> None:
    """Fill the paths a component owns with small, recognisable files."""
    for path in component(name).paths:
        target = app_dir / path
        if "." in target.name and not target.name.startswith("_"):
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(f"{name} {version} {path}\n" * 50, encoding="utf-8")
        else:
            target.mkdir(parents=True, exist_ok=True)
            (target / "version.txt").write_text(version, encoding="utf-8")
            (target / "sub folder").mkdir(exist_ok=True)
            (target / "sub folder" / "বাংলা.dat").write_bytes(f"{name}{version}".encode() * 3000)


def write_registry(app_dir: Path, versions: dict[str, str], requires: dict[str, dict[str, str]]) -> None:
    components = {
        name: {"version": version, "display_version": "", "requires": requires.get(name, {}), "details": {}}
        for name, version in versions.items()
    }
    data = {"schema": 1, "architecture": "win_amd64", "python_abi": "cp312", "components": components}
    (app_dir / "component-registry.json").write_text(json.dumps(data), encoding="utf-8")


class Lab:
    def __init__(self, folder: Path, server: Server) -> None:
        self.folder = folder
        self.server = server
        self.published = server.folder
        self.key = Ed25519PrivateKey.generate()
        raw = signing.public_bytes(self.key.public_key())
        self.trusted = {signing.key_id(raw): base64.b64encode(raw).decode()}
        self.app_dir = folder / "Program প্রোগ্রাম"
        self.layout = Layout(self.app_dir, folder / "config", folder / "data")
        self.layout.ensure_user_dirs()
        for name, version in VERSIONS.items():
            write_component(self.app_dir, name, version)
        write_registry(self.app_dir, VERSIONS, REQUIRES)
        self.previous: dict[str, Any] | None = None
        self.checks: list[str] = []
        self.break_check = False

    def publish(self, versions: dict[str, str], requires: dict[str, dict[str, str]] | None = None, **options: Any):
        """Build, pack, describe and sign a release the way the publisher does."""
        build = self.folder / f"build-{len(list(self.folder.glob('build-*')))}"
        rules = {**REQUIRES, **(requires or {})}
        for name, version in versions.items():
            write_component(build, name, version)
        write_registry(build, versions, rules)
        packer, generator = publisher_tool("package_component"), publisher_tool("generate_update_manifest")
        notes = {"en": "Better.", "bn": "উন্নত হয়েছে।"}
        for name in versions:
            packer.package(build, name, self.published, notes, options.get("channel", "stable"))
        manifest = generator.build_manifest(
            self.published, self.server.url, self.previous, options.get("valid_days", 30)
        )
        manifest.update(options.get("changes", {}))
        self.previous = manifest
        self.write_manifest(manifest)
        return manifest

    def write_manifest(self, manifest: dict[str, Any], key: Ed25519PrivateKey | None = None) -> None:
        raw = json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8")
        (self.published / "updates.json").write_bytes(raw)
        (self.published / "updates.json.sig").write_bytes(signing.sign(raw, key or self.key))

    def service(self, **options: Any):
        from app.updates.service import UpdateService

        def verify(transaction: Any) -> None:
            self.checks.append(transaction.id)
            if self.break_check:
                raise RuntimeError("the new version does not start")

        options.setdefault("verify", verify)
        return UpdateService(self.layout, self.server.url + "updates.json", trusted_keys=self.trusted, **options)

    def installed(self) -> dict[str, str]:
        data = json.loads(self.layout.registry_file.read_text(encoding="utf-8"))
        return {name: entry["version"] for name, entry in data["components"].items()}

    def on_disk(self, name: str) -> str:
        """The version that the files themselves show."""
        found = set()
        for path in component(name).paths:
            target = self.app_dir / path
            if target.is_dir():
                found.add((target / "version.txt").read_text(encoding="utf-8"))
            elif target.exists():
                found.add(target.read_text(encoding="utf-8").split()[1])
        assert len(found) == 1, f"{name} is a mixture of versions: {found}"
        return found.pop()
