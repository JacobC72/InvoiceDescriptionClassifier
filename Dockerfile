# syntax=docker/dockerfile:1
# The resolver service (FastAPI + reviewer page), CPU only.
#
#   docker compose up          # http://localhost:8000/  (see docker-compose.yml)
#
# Only src/, the catalogue and the lock file go in (.dockerignore is an allowlist), so no
# invoice data can reach the image. The project is installed editable from /app/src, so
# the paths the code derives from its own location (catalogue/, .cache/llm, data/feedback,
# data/monitoring) resolve under /app.

FROM python:3.13-slim AS builder
COPY --from=ghcr.io/astral-sh/uv:0.10.6 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/app/.venv
WORKDIR /app
# Dependencies first (a cached layer until uv.lock changes), then the project itself.
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --no-install-project
COPY README.md ./
COPY src ./src
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev

FROM python:3.13-slim
RUN useradd --create-home --uid 1000 resolver
WORKDIR /app
COPY --from=builder /app/.venv ./.venv
COPY --from=builder /app/src ./src
COPY pyproject.toml ./
COPY catalogue ./catalogue
# Mount points for the LLM cache + spend ledger, reviewer feedback and monitoring records
# (bind-mounted by docker-compose.yml so the project's $4 cap sees every run).
RUN mkdir -p .cache/llm data/feedback data/monitoring && chown -R resolver:resolver .cache data
ENV PATH=/app/.venv/bin:$PATH \
    PYTHONUNBUFFERED=1
USER resolver
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=4)"]
CMD ["uvicorn", "resolver.serve.app:app", "--host", "0.0.0.0", "--port", "8000"]
