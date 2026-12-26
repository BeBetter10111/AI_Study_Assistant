# syntax=docker/dockerfile:1.7
# Build from the repository's ai-study-assistant folder:  docker build -f services/practice/Dockerfile .
FROM python:3.11-slim AS builder
RUN pip install --no-cache-dir "uv>=0.5,<1" && uv venv /opt/venv
ENV VIRTUAL_ENV=/opt/venv UV_LINK_MODE=copy
COPY services/practice/requirements.txt /build/requirements.txt
RUN --mount=type=cache,target=/root/.cache/uv uv pip install -r /build/requirements.txt

FROM python:3.11-slim
RUN groupadd --gid 10001 app && useradd --uid 10001 --gid app --create-home --shell /usr/sbin/nologin app
COPY --from=builder /opt/venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH" PYTHONPATH=/libs PYTHONDONTWRITEBYTECODE=1
COPY libs/asa_common /libs/asa_common
WORKDIR /app
COPY services/practice/app app
COPY services/practice/migrations migrations
COPY services/practice/scripts scripts
COPY services/practice/problems problems
USER app
EXPOSE 8000
# Only the gateway can reach this port, so its X-Forwarded-For (the browser's address) is trusted.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*"]
