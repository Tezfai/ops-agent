FROM node:22.19.0-bookworm-slim@sha256:4a4884e8a44826194dff92ba316264f392056cbe243dcc9fd3551e71cea02b90 AS console
WORKDIR /ui
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web/ ./
RUN npm run build

FROM python:3.13.5-slim-bookworm@sha256:4c2cf9917bd1cbacc5e9b07320025bdb7cdf2df7b0ceaccb55e9dd7e30987419 AS dependencies
WORKDIR /build
COPY pyproject.toml .github/backend-constraints.txt ./
RUN python -c "import tomllib; print(*tomllib.load(open('pyproject.toml','rb'))['project']['dependencies'],sep='\n')" > runtime.txt \
    && python -m venv /opt/venv \
    && /opt/venv/bin/pip install --no-cache-dir --only-binary=:all: -c backend-constraints.txt -r runtime.txt \
    && /opt/venv/bin/pip check

FROM python:3.13.5-slim-bookworm@sha256:4c2cf9917bd1cbacc5e9b07320025bdb7cdf2df7b0ceaccb55e9dd7e30987419
ENV PATH="/opt/venv/bin:${PATH}" PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    APP_ENV=shared MODEL_PROVIDER=mock ALLOW_HOSTED_CALLS=false
WORKDIR /app
COPY --from=dependencies /opt/venv /opt/venv
COPY ops_agent/ ./ops_agent/
COPY alembic.ini small-dev.json small-dev-1024-no-think-schema.json ./
COPY alembic/ ./alembic/
COPY data/evaluations/ ./data/evaluations/
COPY scripts/ ./scripts/
COPY --from=console /ui/dist/ ./web/dist/
USER 10001:10001
EXPOSE 8000
CMD ["python", "-m", "uvicorn", "ops_agent.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-proxy-headers", "--no-access-log"]
