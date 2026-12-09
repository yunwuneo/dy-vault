ARG DOCKER_HUB_LIBRARY=docker.io/library

FROM ${DOCKER_HUB_LIBRARY}/node:22-slim AS frontend
WORKDIR /build
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM ${DOCKER_HUB_LIBRARY}/python:3.12-slim AS backend-builder
ENV UV_NO_CACHE=1
WORKDIR /app
RUN sed -i 's|http://deb.debian.org|https://deb.debian.org|g' /etc/apt/sources.list.d/debian.sources \
    && apt-get update \
    && apt-get install -y --no-install-recommends git ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && pip install --no-cache-dir uv==0.11.30
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project --python /usr/local/bin/python

FROM ${DOCKER_HUB_LIBRARY}/python:3.12-slim
ENV PATH="/app/.venv/bin:${PATH}" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DY_VAULT_FRONTEND_DIST_DIR=/app/frontend/dist \
    FORWARDED_ALLOW_IPS=""

WORKDIR /app
RUN sed -i 's|http://deb.debian.org|https://deb.debian.org|g' /etc/apt/sources.list.d/debian.sources \
    && apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg ca-certificates \
    && rm -rf /var/lib/apt/lists/*

COPY --from=backend-builder /app/.venv /app/.venv
COPY backend/app/ ./app/
COPY backend/alembic.ini ./alembic.ini
COPY backend/alembic/ ./alembic/
COPY --from=frontend /build/dist/ ./frontend/dist/
COPY --chmod=755 docker/entrypoint.sh ./entrypoint.sh

EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD ["python3", "-c", "from urllib.request import ProxyHandler, build_opener; resp = build_opener(ProxyHandler({})).open('http://127.0.0.1:8080/api/v1/system/health', timeout=3); assert resp.status == 200; resp.close()"]
ENTRYPOINT ["/app/entrypoint.sh"]
CMD ["uvicorn", "app.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8080", "--workers", "1"]
