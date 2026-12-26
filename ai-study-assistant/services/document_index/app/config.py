from asa_common.config import CommonSettings, configure


class Settings(CommonSettings):
    database_url: str = "postgresql+asyncpg://asa_index:asa_index@postgres:5432/asa_index"
    index_read_concurrency: int = 4
    index_soft_timeout_s: int = 2400
    index_hard_timeout_s: int = 2460

    qdrant_url: str = "http://qdrant:6333"
    qdrant_collection: str = "asa_documents"
    # The client default (5 s) is too short while the worker saturates the CPU during ingestion -> upserts timed out.
    qdrant_timeout_s: int = 60
    qdrant_upsert_batch_size: int = 64

    # Read-only access to the study service's bucket of original files.
    minio_endpoint: str = "minio:9000"
    minio_root_user: str = "minioadmin"
    minio_root_password: str = "minioadmin"
    minio_bucket: str = "asa-documents"

    # Knowledge graph / GraphRAG
    kg_enabled: bool = True
    kg_use_llm: bool = False
    kg_backend: str = "postgres"
    kg_hops: int = 1
    kg_max_facts: int = 12
    kg_max_chunks_per_doc: int = 20
    kg_batch_size: int = 4
    neo4j_uri: str = ""
    neo4j_user: str = "neo4j"
    neo4j_password: str = ""

    # RAG retrieval tuning
    # Candidates fetched PER LEG (dense and BM25) before fusion.
    rag_fetch_k: int = 20
    # Weight of the dense leg in the RRF fusion: 1.0 = pure dense, 0.0 = pure BM25.
    rag_hybrid_alpha: float = 0.7
    # RRF constant (higher = flatter contribution of lower ranks).
    rag_rrf_k: int = 60
    # Index/search word bigrams in the BM25 leg (helps multi-syllable Vietnamese words).
    # Changing this requires re-ingesting documents.
    rag_sparse_bigrams: bool = True
    # Set to false to skip the cross-encoder re-ranker (faster but lower quality).
    rag_rerank_enabled: bool = True
    # Multilingual cross-encoder (covers Vietnamese); ms-marco models are English-only.
    rag_reranker_model: str = "cross-encoder/mmarco-mMiniLMv2-L12-H384-v1"
    # How many fused candidates are sent to the cross-encoder.
    rag_rerank_top_n: int = 20
    # Final score = w * rerank + (1 - w) * fusion (both min-max normalised).
    rag_rerank_weight: float = 0.7

    # --- Model embedding / re-ranker: ONNX Runtime INT8 
    rag_embedding_model: str = "sentence-transformers/paraphrase-multilingual-mpnet-base-v2"
    rag_onnx_enabled: bool = True
    rag_onnx_dir: str = "models/onnx"         # relative to /app
    rag_onnx_precision: str = "int8"          # "int8" (faster, smaller) or "fp32" (unquantized ONNX).
    rag_onnx_threads: int = 0                 # 0 = let ONNX Runtime choose based on the number of CPU cores.
    # LRU cache for query embeddings (repeated questions do not need to be recomputed).
    rag_query_embed_cache_size: int = 256

    # --- STEM: formula-aware PDF extraction (Markdown + LaTeX) ---
    # "none" (PyMuPDF text, current behaviour) | "marker" | "nougat" | "vlm".
    stem_extraction_backend: str = "none"
    # Pages whose math score is >= this threshold are sent to the extractor (0..1).
    stem_math_score_threshold: float = 0.15
    # Send EVERY page to the extractor (slow); otherwise only math-looking pages.
    stem_extract_all_pages: bool = False
    vlm_max_pages: int = 60                 # cap per document (cost / latency guard)
    vlm_dpi: int = 150
    # "vlm" backend only: also send pages with pictures/diagrams (not only math pages) so the model
    # describes the figures ("[Hình: ...]") — essential for textbooks/worksheets ("Quan sát hình bên...").
    stem_include_image_pages: bool = True
    # A page counts as "has a figure" when its images cover at least this share of the page (0..1).
    stem_image_area_threshold: float = 0.05
    nougat_cmd: str = "nougat"
    nougat_timeout_s: float = 900.0

    # --- Law / administration: hierarchical chunking (Part > Chapter > Section > Article > Clause) ---
    legal_chunking_mode: str = "auto"       # "auto" (detect) | "on" | "off"
    legal_min_articles: int = 3             # auto-detect: minimum number of "Điều N." (Article N.) headings
    # At query time, pull sibling clauses of every retrieved article (keeps exceptions/conditions).
    rag_legal_expand_article: bool = True
    rag_legal_expand_max_chunks: int = 6    # extra chunks added per answer (token budget guard)
    rag_library_expand_next_chunks: int = 2  # textbooks: add the next chunk of the best hits (0 = off)

settings = configure(Settings())
