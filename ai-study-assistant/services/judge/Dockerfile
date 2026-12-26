# syntax=docker/dockerfile:1.7
# Judge service: runs untrusted code (student submissions, AI-written solutions/generators) inside nsjail.
# The image contains ONLY the `judge/` package — no code of the other services, no DB credentials, no AI models.
#
#   docker build -f services/judge/Dockerfile -t asa_judge services/judge
#
# Both stages use the same Debian release so the nsjail binary links against matching shared libraries.

# ---- Stage 1: build nsjail from a pinned release tag ----------------------------------------------------------
FROM python:3.11-slim-bookworm AS nsjail-build
RUN apt-get update && apt-get install -y --no-install-recommends \
        git make g++ pkg-config ca-certificates \
        protobuf-compiler libprotobuf-dev libnl-route-3-dev bison flex \
    && rm -rf /var/lib/apt/lists/*
ARG NSJAIL_VERSION=3.4
RUN git clone --depth 1 --branch "${NSJAIL_VERSION}" https://github.com/google/nsjail.git /nsjail \
    && make -C /nsjail -j"$(nproc)"

# ---- Stage 2: runtime ------------------------------------------------------------------------------------------
# The sandbox bind-mounts /usr and /lib* read-only, so the student's interpreter is this image's
# /usr/local/bin/python3 with the standard library only (no pip packages are visible: -I -S).
FROM python:3.11-slim-bookworm AS runtime
RUN apt-get update && apt-get install -y --no-install-recommends \
        libprotobuf32 libnl-route-3-200 \
    && rm -rf /var/lib/apt/lists/*
COPY --from=nsjail-build /nsjail/nsjail /usr/local/bin/nsjail

# The server's own dependencies live in a venv OUTSIDE /usr so sandboxed programs cannot import them.
RUN python -m venv /opt/judge-venv \
    && /opt/judge-venv/bin/pip install --no-cache-dir "fastapi==0.115.0" "uvicorn==0.30.6" "pydantic==2.9.2"

WORKDIR /srv
COPY judge/ /srv/judge/
ENV PATH="/opt/judge-venv/bin:$PATH" \
    PYTHONDONTWRITEBYTECODE=1 \
    JUDGE_RUNNER=nsjail \
    JUDGE_WORK_DIR=/tmp/judge
RUN mkdir -p /tmp/judge

EXPOSE 8080
# nsjail must be able to create namespaces and map uid 99999 => the container runs privileged (see docker-compose.yml).
# Sandboxed programs never run as root: they run as uid 99999 in their own user/PID/mount/network namespaces.
CMD ["sh", "-c", "mkdir -p /tmp/judge && exec uvicorn judge.server:app --host 0.0.0.0 --port 8080 --workers 1"]
