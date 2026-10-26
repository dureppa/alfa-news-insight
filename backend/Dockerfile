# Образ API. Сборка из корня репозитория, чтобы в образ попали agent и recommendations:
# docker build -f backend/Dockerfile -t alfa-news-insight-backend .
#
# В compose этот сервис нужно назвать backend:
# nginx во фронтенде пересылает /api на backend:8000.

FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app

WORKDIR /app

COPY backend/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt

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
