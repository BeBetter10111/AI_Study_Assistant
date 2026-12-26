"""Is an uploaded file actually readable? Checked at upload time, before the file is stored and queued.

The magic-byte check in the upload endpoint only looks at the first bytes, so a PDF whose download was cut off
(no page tree, no ``%%EOF``) used to pass, sit in the queue, and fail in the worker with "No valid chunks". This
opens the file the way ingestion will and rejects it right away with a message the uploader can act on.

``UnreadableDocument`` carries that message; the document index raises it too when it reads the file so the same reason is
stored on a document that fails later (``documents.error_message``).
"""
from __future__ import annotations

import zipfile
from typing import BinaryIO


class UnreadableDocument(ValueError):
    """The file cannot be read; ``str(exc)`` is a message for the person who uploaded it."""


PDF_DAMAGED = ("The PDF is damaged or incomplete (no readable pages) — the download was probably cut off. "
               "Please download it again and re-upload.")
PDF_PASSWORD = "The PDF is password-protected. Please upload a copy without a password."
OFFICE_DAMAGED = "The {kind} file is damaged or incomplete. Please save or download it again and re-upload."


def pdf_page_count(data: bytes) -> int:
    """Readable pages of a PDF given as bytes; raises ``UnreadableDocument`` when there are none."""
    import fitz  # PyMuPDF — imported lazily like the rest of ingestion

    try:
        with fitz.open(stream=data, filetype="pdf") as doc:
            if doc.needs_pass:
                raise UnreadableDocument(PDF_PASSWORD)
            pages = doc.page_count
    except UnreadableDocument:
        raise
    except Exception as exc:  # noqa: BLE001 - any parser error means "cannot be read"
        raise UnreadableDocument(PDF_DAMAGED) from exc
    if pages <= 0:
        raise UnreadableDocument(PDF_DAMAGED)
    return pages


def _check_office(fileobj: BinaryIO, extension: str) -> None:
    kind = extension.lstrip(".").upper()
    try:
        with zipfile.ZipFile(fileobj) as archive:
            if "[Content_Types].xml" not in archive.namelist():
                raise UnreadableDocument(OFFICE_DAMAGED.format(kind=kind))
    except zipfile.BadZipFile as exc:
        raise UnreadableDocument(OFFICE_DAMAGED.format(kind=kind)) from exc


def check_readable(fileobj: BinaryIO, extension: str) -> None:
    """Raise ``UnreadableDocument`` if the file cannot be read. Leaves ``fileobj`` at position 0."""
    try:
        fileobj.seek(0)
        if extension == ".pdf":
            pdf_page_count(fileobj.read())
        elif extension in (".docx", ".pptx"):
            _check_office(fileobj, extension)
    finally:
        fileobj.seek(0)
