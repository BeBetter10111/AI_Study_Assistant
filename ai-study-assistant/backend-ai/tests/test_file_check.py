"""Unreadable uploads are rejected at once, and a document that fails later keeps a readable reason."""
import io
import uuid
import zipfile

import fitz
import pytest

import app.api.endpoints.documents as docs_module
import app.core.database as coredb
from app.api.security.rate_limiter import limiter
from app.config import settings
from app.models.models import Document
from app.rag import file_check, ingestion
from app.worker.tasks import failure_reason

PW = "firstpassword1"


def _pdf(pages=2) -> bytes:
    doc = fitz.open()
    for i in range(pages):
        doc.new_page().insert_text((72, 72), f"Trang {i + 1}: Bài 1. Phép cộng")
    data = doc.tobytes()
    doc.close()
    return data


def _cut_off_pdf(pages=5) -> bytes:
    """Like the real failure: a long download stopped part-way, so the end of the file — with the document root and
    the page tree — is missing; page objects and content streams are still there, the last one cut mid-stream."""
    data = _pdf(pages)
    start, end = data.index(b"1 0 obj"), data.index(b"3 0 obj")   # catalog (1) and page tree (2)
    body = data[:start] + data[end:]
    return body[: data.index(b"xref") - (end - start) - 40]


def _docx_like(with_types=True) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        if with_types:
            z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr("word/document.xml", "<w:document/>")
    return buf.getvalue()


# --- the check itself (real PyMuPDF) ---------------------------------------------------------------------------------
def test_good_pdf_passes():
    assert file_check.pdf_page_count(_pdf(3)) == 3
    file_check.check_readable(io.BytesIO(_pdf()), ".pdf")


def test_cut_off_pdf_is_rejected():
    cut = _cut_off_pdf()
    assert b"%%EOF" not in cut and b"/Type/Pages" not in cut
    with pytest.raises(file_check.UnreadableDocument, match="damaged or incomplete"):
        file_check.check_readable(io.BytesIO(cut), ".pdf")


def test_garbage_after_header_is_rejected():
    with pytest.raises(file_check.UnreadableDocument):
        file_check.check_readable(io.BytesIO(b"%PDF-1.4\n" + b"x" * 1000), ".pdf")


def test_password_pdf_is_rejected_with_its_own_message():
    doc = fitz.open()
    doc.new_page()
    data = doc.tobytes(encryption=fitz.PDF_ENCRYPT_AES_256, user_pw="secret", owner_pw="owner")
    with pytest.raises(file_check.UnreadableDocument, match="password"):
        file_check.check_readable(io.BytesIO(data), ".pdf")


def test_office_files():
    file_check.check_readable(io.BytesIO(_docx_like()), ".docx")
    with pytest.raises(file_check.UnreadableDocument, match="DOCX"):
        file_check.check_readable(io.BytesIO(b"PK\x03\x04 truncated"), ".docx")
    with pytest.raises(file_check.UnreadableDocument, match="PPTX"):
        file_check.check_readable(io.BytesIO(_docx_like(with_types=False)), ".pptx")


def test_markdown_is_not_checked():
    file_check.check_readable(io.BytesIO(b"# notes"), ".md")


def test_check_rewinds_the_file():
    f = io.BytesIO(_pdf())
    file_check.check_readable(f, ".pdf")
    assert f.tell() == 0


def test_worker_extraction_raises_the_same_reason(tmp_path):
    path = tmp_path / "cut.pdf"
    path.write_bytes(_cut_off_pdf())
    with pytest.raises(file_check.UnreadableDocument, match="damaged or incomplete"):
        ingestion.extract_and_chunk(str(path), "application/pdf")


# --- failure reasons -------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("exc,expected", [
    (file_check.UnreadableDocument(file_check.PDF_DAMAGED), file_check.PDF_DAMAGED),
    (ValueError("No valid chunks created after processing the document."), "No text could be extracted"),
    (ValueError("Unsupported file format: x"), "not supported"),
    (TimeoutError("timed out"), "timed out"),
    (RuntimeError("Qdrant upsert: timed out"), "timed out"),
    (KeyError("boom"), "Processing failed (KeyError)"),
])
def test_failure_reason(exc, expected):
    assert expected in failure_reason(exc)


# --- upload endpoint + document list ---------------------------------------------------------------------------------
@pytest.fixture
def uploads(monkeypatch):
    monkeypatch.setattr(limiter, "enabled", False)
    monkeypatch.setattr(settings, "upload_check_readable", True)
    queued = []

    class FakeMinio:
        def bucket_exists(self, *a, **k):
            return True

        def make_bucket(self, *a, **k):
            pass

        def put_object(self, *a, **k):
            pass

    monkeypatch.setattr(docs_module, "minio_client", FakeMinio())
    monkeypatch.setattr(docs_module.task_process_document, "apply_async",
                        lambda *a, **k: queued.append((a, k)), raising=False)
    return queued


async def _user(client):
    res = await client.post("/api/auth/register",
                            json={"username": "uploader", "email": "uploader@example.com", "password": PW})
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


async def test_cut_off_pdf_upload_is_rejected_before_queueing(app_client, uploads):
    headers = await _user(app_client)
    res = await app_client.post("/api/documents/upload", headers=headers,
                                files={"file": ("sach.pdf", _cut_off_pdf(), "application/pdf")})
    assert res.status_code == 422 and "damaged or incomplete" in res.json()["detail"]
    assert uploads == []
    assert (await app_client.get("/api/documents", headers=headers)).json() == []

    ok = await app_client.post("/api/documents/upload", headers=headers,
                               files={"file": ("sach.pdf", _pdf(4), "application/pdf")})
    assert ok.status_code == 201, ok.text
    assert len(uploads) == 1


async def test_failed_document_shows_its_reason(app_client, uploads):
    headers = await _user(app_client)
    res = await app_client.post("/api/documents/upload", headers=headers,
                                files={"file": ("sach.pdf", _pdf(), "application/pdf")})
    doc_id = res.json()["document_id"]
    async with coredb.async_session() as s:
        doc = await s.get(Document, uuid.UUID(doc_id))
        doc.status, doc.error_message = "failed", file_check.PDF_DAMAGED
        await s.commit()

    listed = (await app_client.get("/api/documents", headers=headers)).json()
    assert listed[0]["status"] == "failed" and listed[0]["error"] == file_check.PDF_DAMAGED
    status = (await app_client.get(f"/api/documents/{doc_id}/status", headers=headers)).json()
    assert status["error"] == file_check.PDF_DAMAGED
