FROM python:3.12.12-slim-bookworm@sha256:593bd06efe90efa80dc4eee3948be7c0fde4134606dd40d8dd8dbcade98e669c AS base

WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir --no-deps -r requirements.txt && pip check
COPY app ./app
COPY data ./data
# Ingestion at build time: notes -> /srv/index.json (read-only at runtime).
RUN python -m app.ingest --data data --out index.json

# Tests: docker build --target test -t l402-agent-market/seller-api:test seller-api
FROM base AS test
COPY requirements-dev.txt .
RUN pip install --no-cache-dir --no-deps -r requirements-dev.txt && pip check
COPY tests ./tests
CMD ["python", "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests"]

# Runtime (default target, last stage).
FROM base AS runtime
ENV INDEX_PATH=/srv/index.json
USER nobody
EXPOSE 8000
CMD ["uvicorn", "--factory", "app.main:create_app", "--host", "0.0.0.0", "--port", "8000"]
