# syntax=docker/dockerfile:1.7
# Build from the repository's ai-study-assistant folder:  docker build -f services/document_index/Dockerfile .
FROM python:3.11-slim AS builder
RUN apt-get update && apt-get install -y --no-install-recommends build-essential && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir "uv>=0.5,<1" && uv venv /opt/venv
ENV VIRTUAL_ENV=/opt/venv UV_LINK_MODE=copy

# CPU build of torch (~200 MB) instead of the CUDA one from PyPI (2-3 GB of nvidia packages). For an NVIDIA GPU:
# --build-arg TORCH_INDEX_URL=
ARG TORCH_VERSION=2.4.0
ARG TORCH_INDEX_URL=https://download.pytorch.org/whl/cpu
RUN --mount=type=cache,target=/root/.cache/uv \
    if [ -n "$TORCH_INDEX_URL" ]; then uv pip install "torch==${TORCH_VERSION}" --index-url "$TORCH_INDEX_URL"; fi
COPY services/document_index/requirements.txt /build/requirements.txt
RUN grep -qE "^torch==${TORCH_VERSION}[[:space:]]*$" /build/requirements.txt \
    || { echo "TORCH_VERSION does not match requirements.txt" >&2; exit 1; }
RUN --mount=type=cache,target=/root/.cache/uv uv pip install -r /build/requirements.txt

FROM python:3.11-slim
RUN apt-get update && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-vie tesseract-ocr-eng \
    && rm -rf /var/lib/apt/lists/*
# Unprivileged user. The model folders are the only writable ones and are named volumes in docker-compose.yml.
RUN groupadd --gid 10001 app && useradd --uid 10001 --gid app --create-home --shell /usr/sbin/nologin app \
    && mkdir -p /home/app/models /home/app/.cache/huggingface && chown -R app:app /home/app
COPY --from=builder /opt/venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH" PYTHONPATH=/libs PYTHONDONTWRITEBYTECODE=1 \
    HF_HOME=/home/app/.cache/huggingface RAG_ONNX_DIR=/home/app/models/onnx
COPY libs/asa_common /libs/asa_common
WORKDIR /app
COPY services/document_index/app app
COPY services/document_index/migrations migrations
COPY services/document_index/scripts scripts
USER app
EXPOSE 8000
CMD ["uvicorn", "app.api:app", "--host", "0.0.0.0", "--port", "8000", "--limit-concurrency", "16"]
