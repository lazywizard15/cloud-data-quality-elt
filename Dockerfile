FROM node:22-bookworm-slim AS frontend
WORKDIR /app
COPY frontend/package*.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
COPY requirements-platform.txt .
RUN pip install --no-cache-dir -r requirements-platform.txt && useradd -m -u 10001 app && mkdir -p /app/data && chown app:app /app/data
COPY src/ src/
COPY platform_service/ platform_service/
COPY --from=frontend /app/dist frontend/dist
USER app
EXPOSE 8000
CMD ["uvicorn","platform_service.asgi:app","--host","0.0.0.0","--port","8000"]
