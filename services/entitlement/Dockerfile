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
    --mount=type=bind,source=services/entitlement/pyproject.toml,target=services/entitlement/pyproject.toml \
    uv sync --frozen --no-dev --no-editable --no-install-workspace --package entitlement

COPY pyproject.toml uv.lock ./
COPY libs/observability libs/observability
COPY services/entitlement services/entitlement
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-editable --package entitlement


FROM python:3.12-slim

ENV PATH="/srv/.venv/bin:$PATH" \
    UVICORN_HOST=0.0.0.0 \
    UVICORN_PORT=8000 \
    UVICORN_FACTORY=1
RUN useradd --system --uid 10001 --no-create-home app

WORKDIR /srv/services/entitlement
COPY --from=builder /srv/.venv /srv/.venv
COPY services/entitlement .
USER app
EXPOSE 8000
CMD ["uvicorn", "app.main:create_app"]
