# Paralax image: one image runs the dashboard, the worker, the scheduler and migrations (the command differs per
# service in deploy/server/docker-compose.yml). Python 3.14 as in CI; dependencies from uv.lock only.
# Chromium is installed for Scrapling's browser step (adapters/impl/web_fetch_scrapling.py; owner, 5 Dec 2026).
FROM python:3.14-slim

COPY --from=ghcr.io/astral-sh/uv:0.13.7 /uv /usr/local/bin/uv

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/app/.venv \
    PATH=/app/.venv/bin:$PATH \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright

WORKDIR /app

# dependencies first (cached until uv.lock changes)
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --locked --no-dev --no-install-project

# Chromium plus its system libraries for Scrapling (cached with the dependencies)
RUN /app/.venv/bin/python -m patchright install --with-deps chromium \
    && chmod -R a+rX /ms-playwright

# the app (agents' knowledge bases live under src/, so they ship with it)
COPY alembic.ini ./
COPY src ./src
RUN uv sync --locked --no-dev \
    && useradd --system --uid 10001 --home-dir /app paralax \
    && mkdir -p /app/var/blobs && chown -R paralax /app/var

USER paralax
EXPOSE 8000
CMD ["paralax", "web", "--host", "0.0.0.0", "--port", "8000"]
