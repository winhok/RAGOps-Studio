FROM node:22-alpine AS web-build
WORKDIR /build/frontend
COPY frontend/package.json ./
RUN npm install --no-audit --no-fund
COPY frontend/index.html frontend/tsconfig.json frontend/vite.config.ts ./
COPY frontend/src ./src
RUN npm run build

FROM python:3.13-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 HOST=0.0.0.0 PORT=8000
ARG RAGOPS_INSTALL_INTEGRATIONS=false
COPY backend/requirements.txt backend/requirements-integrations.txt /app/backend/
RUN pip install --no-cache-dir -r backend/requirements.txt \
    && if [ "$RAGOPS_INSTALL_INTEGRATIONS" = "true" ]; then pip install --no-cache-dir -r backend/requirements-integrations.txt; fi \
    && useradd --create-home --uid 10001 ragops
COPY backend /app/backend
COPY scripts /app/scripts
COPY data /app/data
COPY examples /app/examples
COPY --from=web-build /build/frontend/dist /app/frontend/dist
RUN mkdir -p /app/.state /app/.secrets && chown -R ragops:ragops /app
USER ragops
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3)"
CMD ["python", "scripts/serve.py"]
