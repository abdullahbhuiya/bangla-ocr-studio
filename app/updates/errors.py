"""Everything that can stop an update, each with its own explanation."""

from __future__ import annotations

from typing import Any


class UpdateError(Exception):
    code = "update.error.unexpected"

    def __init__(self, detail: str = "", **params: Any) -> None:
        super().__init__(detail or self.code)
        self.detail = detail
        self.params = params


class NotConfigured(UpdateError):
    code = "update.error.not_configured"


class Offline(UpdateError):
    code = "update.error.offline"


class ServerProblem(UpdateError):
    code = "update.error.server"


class InsecureAddress(UpdateError):
    code = "update.error.insecure"


class ManifestInvalid(UpdateError):
    code = "update.error.manifest"


class SignatureInvalid(UpdateError):
    code = "update.error.signature"


class ManifestExpired(UpdateError):
    code = "update.error.expired"


class ManifestOutdated(UpdateError):
    """Older than one already accepted: possibly a replayed copy."""

    code = "update.error.replayed"


class DownloadFailed(UpdateError):
    code = "update.error.download"


class ChecksumMismatch(UpdateError):
    code = "update.error.checksum"


class UnsafeArchive(UpdateError):
    code = "update.error.archive"


class Incompatible(UpdateError):
    code = "update.error.incompatible"


class NoSpace(UpdateError):
    code = "update.error.space"


class Busy(UpdateError):
    code = "update.error.busy"


class InstallFailed(UpdateError):
    code = "update.error.install"


class RollbackFailed(UpdateError):
    code = "update.error.rollback"


class UpdateCancelled(Exception):
    """The user stopped the download."""
