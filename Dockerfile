# syntax=docker/dockerfile:1

# --- build: resolve the locked runtime dependencies into a virtualenv with uv ------------
FROM python:3.12-slim-trixie AS build

COPY --from=ghcr.io/astral-sh/uv:0.13.8 /uv /bin/uv

# Compile bytecode at build time (faster cold starts on Render Free); copy files out of
# uv's cache; use the image's Python, never a downloaded one.
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/app/.venv

WORKDIR /app

# Dependencies first, so code changes do not invalidate this layer. No dev group.
COPY pyproject.toml uv.lock .python-version ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --no-install-project

# --- runtime: same Python, no uv, no build tools, non-root -------------------------------
FROM python:3.12-slim-trixie AS runtime

ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PORT=8000

RUN groupadd --system --gid 10001 app \
    && useradd --system --uid 10001 --gid app --no-create-home app

WORKDIR /app
COPY --from=build /app/.venv /app/.venv
COPY alembic.ini ./
COPY alembic ./alembic
# Domain tables (mermas, futures contracts, price ranges): read at startup, each entry
# with its source. data/ stays out: ingestion never runs here, the data lives in Neon.
COPY config ./config
COPY app ./app
RUN python -m compileall -q app alembic

# Code stays owned by root and read-only for the process.
USER app
EXPOSE 8000

# Migrations (under an advisory lock), then uvicorn with one worker. See ADR-015.
CMD ["python", "-m", "app.scripts.start"]
