# Stage 1: Build React/Vite frontend bundle (web/dist)
FROM node:20-slim AS web-builder
WORKDIR /app/web
ENV PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD=1
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web/ ./
RUN npm run build

# Stage 2: Slim Python 3.11 runtime serving FastAPI + WebSockets + SPA bundle
FROM python:3.11-slim AS runtime
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    CITY_PACK=mumbai

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY backend/ ./backend/
COPY simulator/ ./simulator/
COPY config/ ./config/
COPY citypacks/ ./citypacks/
COPY --from=web-builder /app/web/dist ./web/dist

EXPOSE 8000
CMD ["sh", "-c", "uvicorn backend.api.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
