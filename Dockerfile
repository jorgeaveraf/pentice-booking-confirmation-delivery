FROM ghcr.io/astral-sh/uv:0.9.18 AS uv
FROM python:3.12-slim AS runtime-deps
COPY --from=uv /uv /usr/local/bin/uv
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 UV_PROJECT_ENVIRONMENT=/app/.venv PATH="/app/.venv/bin:$PATH" DATA_DIR=/app/data
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-cache && groupadd --gid 10001 app && useradd --uid 10001 --gid app --no-create-home app && mkdir /app/data && chown app:app /app/data

FROM runtime-deps AS test-deps
RUN uv sync --frozen --no-cache

FROM test-deps AS browser-deps
ENV PLAYWRIGHT_BROWSERS_PATH=/opt/playwright
RUN apt-get update && apt-get install -y --no-install-recommends libatomic1 && playwright install --with-deps chromium && chmod -R a+rX /opt/playwright && rm -rf /var/lib/apt/lists/*

FROM runtime-deps AS base
COPY app ./app
USER app
EXPOSE 8000
HEALTHCHECK --interval=5s --timeout=3s --start-period=60s --retries=3 CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=2)"
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]

FROM test-deps AS test
COPY app ./app
COPY tests ./tests
COPY scripts ./scripts
ENV PYTEST_ADDOPTS="-p no:cacheprovider"
USER app
CMD ["pytest", "-q"]

FROM browser-deps AS browser
COPY app ./app
COPY scripts ./scripts
USER app
CMD ["python", "scripts/browser_e2e.py"]

# Plain docker build also defaults to the small application, not browser tooling.
FROM base AS runtime
