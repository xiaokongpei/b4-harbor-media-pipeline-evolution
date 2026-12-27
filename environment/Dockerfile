FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    MEDIA_DATA_DIR=/tmp/media_data

WORKDIR /workspace

COPY requirements.txt /workspace/requirements.txt
RUN pip install --no-cache-dir -r /workspace/requirements.txt \
    && mkdir -p /logs/verifier /logs/agent /tmp/media_data

COPY app /workspace/app
COPY tests_baseline /workspace/tests_baseline

CMD ["pytest", "-q", "tests_baseline"]
