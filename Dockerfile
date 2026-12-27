FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HOST=0.0.0.0 \
    PORT=8080 \
    DATA_DIR=/data

WORKDIR /app

RUN groupadd --system appuser \
    && useradd --system --gid appuser --home-dir /app --shell /usr/sbin/nologin appuser \
    && mkdir -p /data /app/scripts \
    && chown -R appuser:appuser /data

COPY server.py db.py i18n.py excel_importer.py integrations.py LICENSE THIRD_PARTY_NOTICES.md ./
COPY backend/ ./backend/
COPY public/ ./public/
COPY scripts/backup_sqlite.py ./scripts/backup_sqlite.py

RUN chmod -R a+rX /app

USER appuser

EXPOSE 8080

VOLUME ["/data"]

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD ["python", "-c", "import sys, urllib.request; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8080/api/health', timeout=3).status == 200 else 1)"]

CMD ["python", "server.py"]
