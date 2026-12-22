"""Создать представление Kibana и проверить Grafana и цели Prometheus."""
import base64
import http.cookiejar
import json
import ssl
import subprocess
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import HTTPCookieProcessor, HTTPSHandler, Request, build_opener

config = dict(line.split("=", 1) for line in Path(".exam/env").read_text().splitlines()
              if line and not line.startswith("#"))
password = config["OPS_PASSWORD"]
auth = base64.b64encode(f"admin:{password}".encode()).decode()
tls = ssl.create_default_context(cafile=".exam/ca/ca.crt")
client = build_opener(HTTPSHandler(context=tls), HTTPCookieProcessor(http.cookiejar.CookieJar()))


def call(port, path, body=None):
    headers = {"Content-Type": "application/json"}
    if port == 5601:
        headers.update({"Authorization": "Basic " + auth, "kbn-xsrf": "setup"})
    req = Request(f"https://localhost:{port}{path}", json.dumps(body).encode() if body else None, headers)
    with client.open(req, timeout=6) as response:
        return json.load(response)


def wait(check, title):
    for _ in range(60):
        try:
            if check():
                print(title, "OK")
                return
        except (OSError, ValueError, KeyError, subprocess.CalledProcessError):
            pass
        time.sleep(3)
    raise RuntimeError(f"Check failed: {title}")


def targets():
    result = subprocess.check_output([
        "./scripts/compose", "exec", "-T", "prometheus", "wget", "-qO-",
        "http://localhost:9090/api/v1/targets",
    ])
    items = json.loads(result)["data"]["activeTargets"]
    failed = [item["labels"]["instance"] for item in items if item["health"] != "up"]
    if failed:
        print(f"Prometheus: {len(items) - len(failed)}/{len(items)}", ", ".join(failed[:5]))
    return len(items) >= 32 and not failed


def frontend_metrics():
    # Доступность экспортёра и успешное чтение статистики Nginx проверяем отдельно.
    for exporter in ("frontend-exporter", "frontend-exporter-2"):
        result = subprocess.check_output([
            "./scripts/compose", "exec", "-T", "prometheus", "wget", "-qO-",
            f"http://{exporter}:9113/metrics",
        ])
        if b"nginx_up 1" not in result.splitlines():
            return False
    return True


wait(lambda: call(3000, "/api/health")["database"] == "ok", "Grafana")
call(3000, "/login", {"user": "admin", "password": password})
wait(lambda: call(3000, "/api/dashboards/uid/logistics")["dashboard"]["panels"], "Dashboard")
wait(lambda: call(5601, "/api/status")["status"]["overall"]["level"] == "available", "Kibana")
try:
    call(5601, "/api/data_views/data_view/logistics")
except HTTPError as exc:
    if exc.code != 404:
        raise
    call(5601, "/api/data_views/data_view", {
        "data_view": {"id": "logistics", "title": "logistics-*", "timeFieldName": "@timestamp"},
    })
wait(targets, "Prometheus")
wait(frontend_metrics, "Frontend Nginx")
