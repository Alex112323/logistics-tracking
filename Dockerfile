FROM python:3.12-slim
WORKDIR /app
ARG SERVICE
COPY common/requirements.txt /tmp/common.txt
COPY ${SERVICE}/requirements.txt /tmp/service.txt
RUN pip install --no-cache-dir -r /tmp/common.txt -r /tmp/service.txt
COPY common ./common
COPY ${SERVICE}/app ./app
USER 10001
EXPOSE 8000
CMD ["python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-proxy-headers", "--no-access-log"]
