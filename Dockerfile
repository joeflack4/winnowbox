# syntax=docker/dockerfile:1

# ---- stage 1: build the React app
FROM node:22-slim AS web
WORKDIR /build/web
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-fund --no-audit
COPY web/ ./
RUN npm run build

# ---- stage 2: install Python dependencies into a virtualenv
FROM python:3.13-slim AS deps
ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
RUN python -m venv /opt/venv
COPY requirements.txt ./
RUN /opt/venv/bin/pip install -r requirements.txt

# ---- stage 3: runtime, non-root
FROM python:3.13-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PORT=8080 \
    PATH="/opt/venv/bin:$PATH" WEB_DIST=/srv/web/dist
RUN groupadd --system --gid 10001 app && useradd --system --uid 10001 --gid app --no-create-home app
WORKDIR /srv
COPY --from=deps /opt/venv /opt/venv
COPY app ./app
COPY migrations ./migrations
# The documentation the help assistant answers from (app/help/pages.py): only pages for users, and their pictures.
COPY README.md ./
COPY docs/SETUP.md docs/PRIVACY.md docs/TERMS.md docs/help-assistant.md ./docs/
COPY docs/media/*.webp ./docs/media/
COPY apps/desktop/README.md ./apps/desktop/
COPY apps/mobile/README.md ./apps/mobile/
COPY --from=web /build/web/dist ./web/dist
USER 10001:10001
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=3s --start-period=10s --retries=3 \
  CMD ["python", "-c", "import os,urllib.request as u; u.urlopen(f'http://127.0.0.1:{os.environ[\"PORT\"]}/api/health', timeout=2)"]
# No access log (it would hold URLs) and no server header. The app reads X-Forwarded-For itself.
CMD ["sh", "-c", "exec uvicorn app.main:create_app --factory --host 0.0.0.0 --port ${PORT} --no-server-header --no-access-log"]
