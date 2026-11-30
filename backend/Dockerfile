# Backend API ve ARQ işçisi için ortak imaj (deploy/docker-compose.prod.yml).
# Bağımlılıklar requirements.lock ile hash denetimli kurulur (CI ile aynı). Uygulama root olmayan kullanıcıyla çalışır.
FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016 AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app
COPY requirements.lock .
RUN pip install --require-hashes -r requirements.lock
COPY alembic.ini .
COPY alembic ./alembic
COPY app ./app
RUN useradd --system --uid 10001 --home /app getaway && mkdir -p /app/var/storage && chown -R getaway /app/var
USER getaway
EXPOSE 8000
# K-83: üretimde JSON log; uvicorn erişim logu kapalı (istek kimliği ve süre uygulama logunda).
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log", "--workers", "2"]
