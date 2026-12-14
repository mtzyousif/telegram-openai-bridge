# Small image, non-root, healthcheck.  The session lives on a volume so a
# restart does not log the Telegram account out.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PYTHONPATH=/app/src \
    SESSION_PATH=/data/session \
    PORT=8788

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY src/ ./src/

RUN useradd --create-home --uid 10001 bridge \
    && mkdir -p /data \
    && chown -R bridge:bridge /data /app

USER bridge
VOLUME ["/data"]
EXPOSE 8788

HEALTHCHECK --interval=30s --timeout=4s --start-period=25s --retries=3 \
    CMD python -c "import os,urllib.request;urllib.request.urlopen('http://127.0.0.1:%s/healthz' % os.environ.get('PORT','8788'), timeout=3)"

CMD ["python", "-m", "tgbridge", "serve"]
