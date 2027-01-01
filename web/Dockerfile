FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app
COPY web/requirements.txt ./requirements.txt
COPY phoenix3/requirements.txt ./phoenix3-requirements.txt
RUN pip install --no-cache-dir -r requirements.txt -r phoenix3-requirements.txt
COPY web/ ./
COPY phoenix3/ ./phoenix3/
RUN mkdir -p /data
CMD ["sh", "-c", "uvicorn control_api:app --host 0.0.0.0 --port ${PORT:-8000}"]
