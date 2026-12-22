"""Вернуть метрики из журналов и сохранить уведомления Alertmanager."""
import json
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.request import Request, urlopen

ELASTIC = "http://elasticsearch:9200"


def fetch(url, query=None):
    data = json.dumps(query).encode() if query else None
    with urlopen(Request(url, data, {"Content-Type": "application/json"}), timeout=2) as response:
        return json.load(response)


def metrics():
    for name, url in {
        "elasticsearch": ELASTIC + "/_cluster/health",
        "logstash": "http://logstash:9600/_node/stats/pipelines",
        "kibana": "http://kibana:5601/api/status",
    }.items():
        try:
            stats = fetch(url)
            if name == "elasticsearch":
                yield f'logistics_elk_nodes {stats["number_of_nodes"]}'
                yield f'logistics_elk_unassigned_shards {stats["unassigned_shards"]}'
            if name == "logstash":
                yield f'logistics_logstash_events_total {stats["pipelines"]["main"]["events"]["out"]}'
            if name == "kibana":
                yield f'logistics_kibana_uptime_ms {stats["metrics"]["process"]["uptime_in_millis"]}'
            up = 1
        except (OSError, KeyError, ValueError):
            up = 0
        yield f'logistics_elk_up{{component="{name}"}} {up}'
    query = {"query": {"bool": {"filter": [
        {"range": {"@timestamp": {"gte": "now-2m"}}},
        {"terms": {"waf.rule.keyword": ["method", "private_path", "media_type", "rate_limit"]}},
    ]}}}
    try:
        count = fetch(ELASTIC + "/logistics-*/_count", query)["count"]
        yield f"logistics_waf_rejections_2m {count}"
    except (OSError, KeyError, ValueError):
        yield "logistics_waf_rejections_2m NaN"


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path != "/metrics":
            return self.send_error(404)
        body = ("\n".join(metrics()) + "\n").encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; version=0.0.4")
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        if self.path != "/alerts":
            return self.send_error(404)
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        for alert in body["alerts"]:
            line = json.dumps({
                "received": datetime.now(timezone.utc).isoformat(),
                "status": alert["status"], "labels": alert["labels"],
                "summary": alert["annotations"].get("summary"),
            }, ensure_ascii=False)
            with open("/history/alerts.jsonl", "a", encoding="utf-8") as file:
                file.write(line + "\n")
            print(line, flush=True)
        self.send_response(200)
        self.end_headers()


ThreadingHTTPServer(("0.0.0.0", 9099), Handler).serve_forever()
