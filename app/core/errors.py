"""Failures that have a clear explanation for the person using the program.

``code`` selects the translated message; ``params`` fill its blanks.
"""

from __future__ import annotations

from typing import Any


class OcrStudioError(Exception):
    code = "error.unexpected"

    def __init__(self, detail: str = "", **params: Any) -> None:
        super().__init__(detail or self.code)
        self.detail = detail
        self.params = params


class FileMissing(OcrStudioError):
    code = "error.file_missing"


class UnsupportedFile(OcrStudioError):
    code = "error.unsupported"


class DamagedFile(OcrStudioError):
    code = "error.damaged"


class ProtectedPdf(OcrStudioError):
    code = "error.protected"


class FormPdf(OcrStudioError):
    code = "error.dynamic_form"


class OutputNotWritable(OcrStudioError):
    code = "error.output"


class DiskFull(OcrStudioError):
    code = "error.disk_full"


class LanguageMissing(OcrStudioError):
    code = "error.language"


class EngineFailed(OcrStudioError):
    code = "error.engine"


class Cancelled(Exception):
    """Processing stopped because the user asked for it."""
