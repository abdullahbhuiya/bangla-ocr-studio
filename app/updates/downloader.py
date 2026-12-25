"""Fetch files over HTTPS, with progress, resuming and cancelling."""

from __future__ import annotations

import hashlib
import http.client
import logging
import shutil
import socket
import ssl
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path
from urllib.parse import urlsplit

from app.updates import errors
from app.version import APP_ID, APP_VERSION

log = logging.getLogger("app.updates")

TIMEOUT = 30
ATTEMPTS = 4
_CHUNK = 1 << 18
_AGENT = f"{APP_ID}/{APP_VERSION}"

Progress = Callable[[int, int], None]


class _HttpsOnly(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[no-untyped-def]
        require_https(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def require_https(url: str) -> None:
    address = urlsplit(url)
    if address.scheme != "https" or not address.hostname:
        raise errors.InsecureAddress(url)


def _context() -> ssl.SSLContext:
    """Trust Windows' own certificates and the current Mozilla list.

    A new Windows installation downloads root certificates only when its own
    programs need them, so its store alone can be missing the right one.
    """
    context = ssl.create_default_context()
    try:
        import certifi

        context.load_verify_locations(certifi.where())
    except (ImportError, OSError):
        log.warning("The bundled certificate list is not available")
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    return context


def _open(url: str, headers: dict[str, str] | None = None) -> http.client.HTTPResponse:
    require_https(url)
    opener = urllib.request.build_opener(_HttpsOnly(), urllib.request.HTTPSHandler(context=_context()))
    request = urllib.request.Request(url, headers={"User-Agent": _AGENT, **(headers or {})})
    return opener.open(request, timeout=TIMEOUT)


def _explain(exc: Exception) -> errors.UpdateError:
    """Tell being offline apart from a server that answers badly."""
    if isinstance(exc, errors.UpdateError):
        return exc
    if isinstance(exc, urllib.error.HTTPError):
        return errors.ServerProblem(f"HTTP {exc.code}", status=exc.code)
    reason = exc.reason if isinstance(exc, urllib.error.URLError) else exc
    if isinstance(reason, ssl.SSLCertVerificationError):
        return errors.ServerProblem(f"The server's certificate is not trusted: {reason.verify_message}")
    if isinstance(reason, socket.gaierror | ConnectionError | TimeoutError | OSError):
        return errors.Offline(str(reason))
    return errors.ServerProblem(str(exc))


def fetch_small(url: str, limit: int) -> bytes:
    """Download a small file into memory."""
    try:
        with _open(url, {"Cache-Control": "no-cache"}) as response:
            data = response.read(limit + 1)
    except (OSError, http.client.HTTPException, ValueError) as exc:
        raise _explain(exc) from exc
    if len(data) > limit:
        raise errors.ManifestInvalid("the file is larger than allowed")
    return data


def download(
    url: str, target: Path, size: int, sha256: str, progress: Progress, check_cancelled: Callable[[], None]
) -> None:
    """Download to ``target`` and verify it.

    An interrupted download continues where it stopped. The checksum always
    covers the whole file.
    """
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_name(target.name + ".part")
    if shutil.disk_usage(target.parent).free < size * 1.1:
        raise errors.NoSpace(needed=size)
    fresh_start_used = False
    attempt = 0
    while True:
        attempt += 1
        try:
            _receive(url, part, size, progress, check_cancelled)
        except (OSError, http.client.HTTPException) as exc:
            problem = _explain(exc)
            retry = isinstance(problem, errors.Offline) or getattr(exc, "code", 0) in (429, 500, 502, 503, 504)
            if not retry or attempt >= ATTEMPTS:
                raise errors.DownloadFailed(problem.detail or str(problem)) from exc
            log.info("Download interrupted (%s); trying again", exc)
            _pause(min(2**attempt, 10), check_cancelled)
            continue
        digest = _checksum(part, check_cancelled)
        if digest == sha256:
            part.replace(target)
            return
        part.unlink(missing_ok=True)
        log.error("Checksum of %s is %s instead of %s", url, digest, sha256)
        if fresh_start_used:
            raise errors.ChecksumMismatch(target.name)
        fresh_start_used = True  # a resumed file may have been joined badly, so try once from zero


def _receive(url: str, part: Path, size: int, progress: Progress, check_cancelled: Callable[[], None]) -> None:
    have = part.stat().st_size if part.exists() else 0
    if have > size:
        part.unlink()
        have = 0
    progress(have, size)
    if have == size:
        return
    with _open(url, {"Range": f"bytes={have}-"} if have else {}) as response:
        if have and response.status != 206:  # the server sent the whole file again
            have = 0
        with part.open("ab" if have else "wb") as output:
            while chunk := response.read(_CHUNK):
                check_cancelled()
                have += len(chunk)
                if have > size:
                    raise errors.ChecksumMismatch("larger than announced")
                output.write(chunk)
                progress(have, size)
    if have < size:
        raise ConnectionError(f"the connection closed after {have} of {size} bytes")


def _checksum(path: Path, check_cancelled: Callable[[], None]) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(1 << 20):
            check_cancelled()
            digest.update(chunk)
    return digest.hexdigest()


def _pause(seconds: float, check_cancelled: Callable[[], None]) -> None:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        check_cancelled()
        time.sleep(0.1)
