import os
import tempfile

from app import lessons
from app.config import settings
from app.rag import ingestion
from app.state import minio_client


def extract_chunks(storage_path, mime_type, library_meta=None):
    suffix = os.path.splitext(storage_path)[1]
    with tempfile.TemporaryDirectory(prefix="asa-index-") as directory:
        filename = os.path.join(directory, f"original{suffix}")
        minio_client.fget_object(settings.minio_bucket, storage_path, filename)
        chunks = ingestion.extract_and_chunk(filename, mime_type)
    if not chunks:
        raise ValueError("No valid chunks created after processing the document.")
    if library_meta:
        chunks = lessons.tag_lessons(chunks)
        payload = lessons.payload_for(library_meta["grade"], library_meta["subject"], library_meta.get("series"))
        for chunk in chunks:
            chunk.extra.update(payload)
    return chunks
