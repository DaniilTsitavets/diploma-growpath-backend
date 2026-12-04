# Build context is the repository root: the uv workspace lock and shared libs live there.
FROM python:3.12-slim AS builder

COPY --from=ghcr.io/astral-sh/uv:0.13.7 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=0

WORKDIR /srv
# Third-party packages first: this layer is rebuilt only when a lock or a pyproject changes.
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    --mount=type=bind,source=libs/observability/pyproject.toml,target=libs/observability/pyproject.toml \
    --mount=type=bind,source=services/expert-consultation/pyproject.toml,target=services/expert-consultation/pyproject.toml \
    uv sync --frozen --no-dev --no-editable --no-install-workspace --package expert-consultation

COPY pyproject.toml uv.lock ./
COPY libs/observability libs/observability
COPY services/expert-consultation services/expert-consultation
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-editable --package expert-consultation

# Debugger: its own stage, so debugpy never reaches the production image (`docker build --target debug`).
FROM builder AS debug-venv
RUN --mount=type=cache,target=/root/.cache/uv \
    uv pip install --python /srv/.venv/bin/python debugpy


# What the production and the debug image share.
FROM python:3.12-slim AS base

ENV PATH="/srv/.venv/bin:$PATH" \
    UVICORN_HOST=0.0.0.0 \
    UVICORN_PORT=8000 \
    UVICORN_FACTORY=1
RUN useradd --system --uid 10001 --no-create-home app

WORKDIR /srv/services/expert-consultation


# Debug image, started by compose.debug.yml. Not built by CI.
FROM base AS debug
COPY --from=debug-venv /srv/.venv /srv/.venv
COPY services/expert-consultation .
USER app
EXPOSE 8000 5678
CMD ["uvicorn", "app.main:create_app"]


# Production image. It is the last stage, so a build without --target produces it.
FROM base AS runtime
COPY --from=builder /srv/.venv /srv/.venv
COPY services/expert-consultation .
USER app
EXPOSE 8000
CMD ["uvicorn", "app.main:create_app"]
