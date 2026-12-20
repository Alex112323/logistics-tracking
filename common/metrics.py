from prometheus_client import Counter, Histogram

requests = Counter("tracking_requests", "API requests", ("route", "method", "status"))
latency = Histogram("tracking_request_seconds", "API request latency", ("route",))
cache = Counter("tracking_cache", "Redis operations", ("result",))
auth = Counter("tracking_auth", "Login attempts", ("result",))
