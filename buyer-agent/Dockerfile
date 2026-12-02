FROM python:3.12.12-slim-bookworm@sha256:593bd06efe90efa80dc4eee3948be7c0fde4134606dd40d8dd8dbcade98e669c AS base

WORKDIR /srv
# Every package is pinned with hashes (requirements.txt is a full lock made
# by lock.sh; l402sdk's hashes match requirements-l402.txt).
COPY requirements.txt .
RUN pip install --no-cache-dir --require-hashes --no-deps -r requirements.txt && pip check
COPY agent ./agent

# Tests: docker build --target test -t l402-agent-market/buyer-agent:test buyer-agent
FROM base AS test
COPY requirements-dev.txt .
RUN pip install --no-cache-dir --require-hashes --no-deps -r requirements-dev.txt && pip check
COPY tests ./tests
CMD ["python", "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests"]

# Runtime (default target, last stage).
FROM base AS runtime
USER nobody
EXPOSE 8000
CMD ["uvicorn", "--factory", "agent.server:create_app_from_env", "--host", "0.0.0.0", "--port", "8000"]
