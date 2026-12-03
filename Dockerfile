FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    WIZ_DB_PATH=/data/wiz_devices.db \
    UVICORN_HOST=0.0.0.0 \
    UVICORN_PORT=8000

WORKDIR /app/wiz_controller
COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt
COPY wiz_controller/ ./
RUN mkdir -p static /data && chown 1000:1000 /data

USER 1000:1000
CMD ["python", "-m", "uvicorn", "main:app"]
