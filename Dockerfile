# syntax=docker/dockerfile:1

# Build: resolve the locked dependencies into a virtualenv with the official uv image. The image is the
# deployable service (`server`: tracing, the live Kubernetes credential check) and can also start and replay the
# experimental systems (`experiments`).
FROM ghcr.io/astral-sh/uv:0.13-python3.13-trixie-slim AS builder
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=0 \
    UV_NO_DEV=1
WORKDIR /app
# Dependencies first, so code changes reuse this layer.
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    uv sync --locked --no-install-project --extra server --extra experiments
COPY pyproject.toml uv.lock README.md LICENSE ./
COPY src ./src
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-editable --extra server --extra experiments

# Run: the same Python, the virtualenv and the data the console serves; no build tools, non-root.
FROM python:3.13-slim-trixie
RUN groupadd --system --gid 10001 app \
 && useradd --system --uid 10001 --gid app --home-dir /app --no-create-home app
WORKDIR /app
COPY --from=builder /app/.venv /app/.venv
# Scenarios, recorded demo runs and the committed results the console's tabs read (paths are relative to /app).
COPY data ./data
COPY docs/eval ./docs/eval
COPY docs/itbench ./docs/itbench
RUN mkdir -p runs && chown app:app runs
ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1
USER app
VOLUME ["/app/runs"]
EXPOSE 8765
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8765/api/status', timeout=4)"]
# 0.0.0.0 so the published port reaches the server. Set CONSOLE_AUTH_TOKEN before exposing it (docs/SELF_HOSTING.md).
CMD ["investigator", "console", "--host", "0.0.0.0", "--port", "8765", "--no-browser"]
