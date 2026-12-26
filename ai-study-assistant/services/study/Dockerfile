# syntax=docker/dockerfile:1.7
# Build from the repository's ai-study-assistant folder:
#   docker build -f services/study/Dockerfile --target service .
FROM python:3.11-slim AS builder
RUN pip install --no-cache-dir "uv>=0.5,<1" && uv venv /opt/venv
ENV VIRTUAL_ENV=/opt/venv UV_LINK_MODE=copy
COPY services/study/requirements.txt /build/requirements.txt
RUN --mount=type=cache,target=/root/.cache/uv uv pip install -r /build/requirements.txt

FROM builder AS eval-builder
COPY services/study/requirements-eval.txt /build/requirements-eval.txt
RUN --mount=type=cache,target=/root/.cache/uv uv pip install -r /build/requirements.txt -r /build/requirements-eval.txt

FROM python:3.11-slim AS base
# The Hugging Face cache (Whisper) and the evaluation reports are named volumes in docker-compose.yml.
RUN groupadd --gid 10001 app && useradd --uid 10001 --gid app --create-home --shell /usr/sbin/nologin app \
    && mkdir -p /home/app/.cache/huggingface /home/app/eval_results && chown -R app:app /home/app
ENV PATH="/opt/venv/bin:$PATH" PYTHONPATH=/libs PYTHONDONTWRITEBYTECODE=1 HF_HOME=/home/app/.cache/huggingface
COPY libs/asa_common /libs/asa_common
WORKDIR /app
COPY services/study/app app
COPY services/study/migrations migrations
COPY services/study/scripts scripts
COPY services/study/eval eval

# The service plus RAGAS, for the ragas-eval container.
FROM base AS eval
COPY --from=eval-builder /opt/venv /opt/venv
USER app
CMD ["python", "-u", "-m", "app.rag.eval_scheduler"]

FROM base AS service
COPY --from=builder /opt/venv /opt/venv
USER app
EXPOSE 8000
# Only the gateway can reach this port, so its X-Forwarded-For (the browser's address) is trusted.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*"]
