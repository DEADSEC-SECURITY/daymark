FROM node:24-bookworm-slim AS frontend-build
WORKDIR /app
COPY package.json package-lock.json ./
COPY frontend/package.json ./frontend/
RUN npm ci
COPY frontend/ ./frontend/
RUN npm run build

FROM nginx:stable-alpine AS frontend
COPY deploy/nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=frontend-build /app/frontend/dist/daymark/browser/ /usr/share/nginx/html/

FROM ghcr.io/astral-sh/uv:0.13.8 AS uv
FROM python:3.13-slim AS backend
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-eng \
    && rm -rf /var/lib/apt/lists/*
COPY --from=uv /uv /usr/local/bin/uv
ENV PATH="/app/.venv/bin:${PATH}" PYTHONDONTWRITEBYTECODE=1 UV_PYTHON_DOWNLOADS=never
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --locked --no-dev
COPY backend/daymark/ ./daymark/
COPY backend/alembic.ini ./
COPY backend/migrations/ ./migrations/
USER 10001:10001
EXPOSE 8000
CMD ["uvicorn", "daymark.app:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
