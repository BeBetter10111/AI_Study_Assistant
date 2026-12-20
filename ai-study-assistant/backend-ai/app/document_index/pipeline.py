import os
import tempfile

from app.config import settings
from app.core.database import minio_client
from app.kids import library
from app.rag import ingestion


def extract_chunks(storage_path, mime_type, library_meta=None, *, storage_client=minio_client):
    suffix = os.path.splitext(storage_path)[1]
    with tempfile.TemporaryDirectory(prefix="asa-index-") as directory:
        filename = os.path.join(directory, f"original{suffix}")
        storage_client.fget_object(settings.minio_bucket, storage_path, filename)
        chunks = ingestion.extract_and_chunk(filename, mime_type)
    if not chunks:
        raise ValueError("No valid chunks created after processing the document.")
    if library_meta:
        chunks = library.tag_lessons(chunks)
        payload = library.payload_for(library_meta["grade"], library_meta["subject"], library_meta.get("series"))
        for chunk in chunks:
            chunk.extra.update(payload)
    return chunks
