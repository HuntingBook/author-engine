FROM python:3.12-slim

WORKDIR /app
RUN apt-get update \
    && apt-get install -y --no-install-recommends fonts-noto-cjk fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*
COPY apps/orchestrator/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir --upgrade pip && pip install --no-cache-dir -r /app/requirements.txt
COPY apps/orchestrator/app /app/app
COPY apps/worker/scheduler.py /app/scheduler.py
ENV PYTHONPATH=/app

CMD ["rq", "worker", "generation", "export", "--url", "redis://redis:6379/0"]
