# syntax=docker/dockerfile:1
FROM python:3.12-slim

# uv, copied from the official image (no pip install needed).
COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:$PATH"

# Non-root user that owns /app (so the mounted profiles can be written to).
RUN groupadd --system --gid 1000 scout \
    && useradd --system --uid 1000 --gid scout --create-home scout \
    && mkdir -p /app/profiles \
    && chown -R scout:scout /app

WORKDIR /app
USER scout

# Layer 1: third-party dependencies only. Cached until the lock file changes.
COPY --chown=scout:scout pyproject.toml uv.lock LICENSE ./
RUN uv sync --frozen --all-extras --no-dev --no-install-project

# Layer 2: the project itself.
COPY --chown=scout:scout src ./src
RUN uv sync --frozen --all-extras --no-dev

# The example profile is baked in so `run --profile _example --dry-run` works
# out of the box. Real profiles are mounted at /app/profiles at run time.
COPY --chown=scout:scout profiles/_example ./profiles/_example

ENTRYPOINT ["job-scout"]
CMD ["--help"]
