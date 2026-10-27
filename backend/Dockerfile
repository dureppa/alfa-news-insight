# Образ API. Сборка из корня репозитория, чтобы в образ попали agent и recommendations:
# docker build -f backend/Dockerfile -t alfa-news-insight-backend .
#
# В compose этот сервис нужно назвать backend:
# nginx во фронтенде пересылает /api на backend:8000.

FROM python:3.12.7-slim@sha256:60d9996b6a8a3689d36db740b49f4327be3be09a21122bd02fb8895abb38b50d

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app

WORKDIR /app

COPY backend/requirements-runtime.lock /tmp/requirements-runtime.lock
RUN pip install --no-cache-dir --require-hashes -r /tmp/requirements-runtime.lock

ARG VCS_REF=development
LABEL org.opencontainers.image.source="https://github.com/dureppa/alfa-news-insight" \
    org.opencontainers.image.revision=$VCS_REF

COPY agent /app/agent
COPY recommendations /app/recommendations
COPY backend /app/backend
COPY pdf_ingestion/src/alfa_pdf_ingestion/sql /app/pdf_ingestion/src/alfa_pdf_ingestion/sql

RUN useradd --create-home --uid 10001 appuser \
    && mkdir -p /var/lib/alfa-agent /var/lib/alfa-news/models \
    && chown -R appuser:appuser /var/lib/alfa-agent /var/lib/alfa-news

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=3s --start-period=5s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/options')"

USER appuser

CMD ["uvicorn", "backend.app:app", "--host", "0.0.0.0", "--port", "8000"]
