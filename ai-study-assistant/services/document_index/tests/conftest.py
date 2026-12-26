"""torch, sentence-transformers, qdrant-client and the text splitter are replaced by stubs: they are large, and the
tests check this service's own logic. PyMuPDF, python-docx, python-pptx and pytesseract are real."""
import os
import sys
import types

os.environ.setdefault("REDIS_URL", "redis://127.0.0.1:1/0")
os.environ.setdefault("OLLAMA_BASE_URL", "http://127.0.0.1:1")
os.environ.setdefault("INDEX_SERVICE_TOKEN", "test-index-token")


def _install_stub(name: str, **attrs) -> types.ModuleType:
    module = types.ModuleType(name)
    for key, value in attrs.items():
        setattr(module, key, value)
    sys.modules[name] = module
    return module


def _install_heavy_stubs() -> None:
    if "torch" in sys.modules:
        return  # Already stubbed (e.g. by another test module).

    class _Cuda:
        @staticmethod
        def is_available():
            return False

    _install_stub("torch", cuda=_Cuda)

    class _QdrantClient:
        def __init__(self, *a, **k):
            pass

        def get_collections(self):
            class _R:
                collections = []

            return _R()

        def create_collection(self, *a, **k):
            pass

        def upsert(self, *a, **k):
            pass

        def search(self, *a, **k):
            return []

    qdrant_client = _install_stub("qdrant_client", QdrantClient=_QdrantClient)
    qdrant_http = _install_stub("qdrant_client.http")
    _install_stub(
        "qdrant_client.http.models",
        VectorParams=lambda *a, **k: None,
        Distance=types.SimpleNamespace(COSINE="Cosine"),
        PointStruct=lambda *a, **k: None,
        Filter=lambda *a, **k: None,
        FieldCondition=lambda *a, **k: None,
        MatchValue=lambda *a, **k: None,
        MatchAny=lambda *a, **k: None,
    )
    qdrant_client.http = qdrant_http

    class _SentenceTransformer:
        def __init__(self, *a, **k):
            pass

        def encode(self, *a, **k):
            return []

    _install_stub("sentence_transformers", SentenceTransformer=_SentenceTransformer)

    class _Splitter:
        def __init__(self, *a, **k):
            pass

        @classmethod
        def from_tiktoken_encoder(cls, *a, **k):
            return cls()

        def split_text(self, text):
            return [text]

    _install_stub("langchain_text_splitters", RecursiveCharacterTextSplitter=_Splitter)

    # Note: fitz (PyMuPDF), docx, pptx, and pytesseract are NOT stubbed here —
    # these lightweight packages (no GPU required) are installed through
    # tests/requirements-dev.txt so test_ingestion_ocr.py checks REAL extraction/OCR behavior
    # instead of mocked behavior.


_install_heavy_stubs()


