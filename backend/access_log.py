"""
Per-request access log + "where are requests coming from" metric.

Replaces uvicorn's access log (disabled in the Dockerfile), which can only see
the cloudflared pod IP. Each request emits one JSON line on stdout — promtail
ships it to Loki, where the Grafana dashboard parses it with ``| json`` — and
increments a low-cardinality counter labelled by country for Prometheus.
"""

import json
import logging
import sys
import time
from datetime import datetime, timezone

from fastapi import FastAPI, Request
from opentelemetry import trace

from client_ip import client_info
from otel import get_meter

# Paths too noisy / uninteresting to log (kubelet probes every 10s).
_SKIP_PATHS = {"/health"}

_meter = get_meter("vfr-outlook.access")
_requests_by_country = _meter.create_counter(
    "vfr.client.requests",
    description="HTTP requests by client country (CF-IPCountry); 'LAN' = not via Cloudflare",
)


class _JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        return json.dumps(record.msg, separators=(",", ":"))


# Dedicated logger: INFO to stdout regardless of the root logger (WARNING),
# and not propagated so these lines don't also go to the OTel log exporter.
access_logger = logging.getLogger("vfr.access")
access_logger.setLevel(logging.INFO)
access_logger.propagate = False
_handler = logging.StreamHandler(sys.stdout)
_handler.setFormatter(_JsonFormatter())
access_logger.addHandler(_handler)


def install(app: FastAPI) -> None:
    @app.middleware("http")
    async def access_log_middleware(request: Request, call_next):
        if request.url.path in _SKIP_PATHS:
            return await call_next(request)

        start = time.perf_counter()
        client = client_info(request)
        country = client.country or ("unknown" if client.via_cloudflare else "LAN")

        # Correct the trace's client address (the instrumentor records the
        # cloudflared pod) and attach location for trace search in Tempo.
        span = trace.get_current_span()
        if span.is_recording():
            span.set_attribute("client.address", client.ip)
            span.set_attribute("client.geo.country", country)
            if client.city:
                span.set_attribute("client.geo.city", client.city)

        status = 500
        try:
            response = await call_next(request)
            status = response.status_code
            return response
        finally:
            route = request.scope.get("route")
            entry = {
                "ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
                "event": "http_request",
                "client_ip": client.ip,
                "via": "cloudflare" if client.via_cloudflare else "direct",
                "country": country,
                "region": client.region,
                "city": client.city,
                "lat": client.latitude,
                "lon": client.longitude,
                "method": request.method,
                "path": request.url.path,
                "route": getattr(route, "path", None),
                "status": status,
                "duration_ms": round((time.perf_counter() - start) * 1000, 1),
                "user_agent": request.headers.get("user-agent"),
                "referer": request.headers.get("referer"),
            }
            access_logger.info(entry)
            _requests_by_country.add(
                1, {"country": country, "via": entry["via"], "status_class": f"{status // 100}xx"}
            )
