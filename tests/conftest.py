from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.pop("GITHUB_OUTPUT", None)  # the tests must not report results of the weekly update


@pytest.fixture(scope="session")
def certificate(tmp_path_factory):
    from tests.update_lab import make_certificate

    return make_certificate(tmp_path_factory.mktemp("certificate"))


@pytest.fixture
def lab(tmp_path, certificate, monkeypatch):
    from tests.update_lab import Lab, Server

    cert, key = certificate
    monkeypatch.setenv("SSL_CERT_FILE", str(cert))
    for name in ("HTTPS_PROXY", "https_proxy", "ALL_PROXY", "all_proxy"):
        monkeypatch.delenv(name, raising=False)
    published = tmp_path / "published"
    published.mkdir()
    server = Server(published, cert, key)
    yield Lab(tmp_path, server)
    server.stop()


@pytest.fixture(scope="session")
def components():
    """Make Tesseract, OCRmyPDF and the PDF libraries available."""
    from app.bootstrap import activate_components

    return activate_components()
