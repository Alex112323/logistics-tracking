FROM python:3.12-slim

WORKDIR /app

COPY worker/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY worker ./worker

USER 10001
CMD ["python", "-m", "worker.main"]