"""运行可观测性：JSON 日志格式（带 traceId）与进程内 HTTP 指标注册表。

无外部依赖（不引入 prometheus-client）：
- `configure_logging()` 按 `settings.log_format`（`json` / `text`）配置 root 日志格式，
  JSON 模式每条日志携带当前请求 `reqctx.current().trace_id` 便于跨接口串联审计链。
- `registry` 记录请求总数、状态类别计数、慢请求数（阈值 `settings.slow_request_ms`）、
  平均/最大耗时、按路由模板聚合的平均/最大耗时 Top 15 与连接池占用。
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import MutableMapping
from typing import Any

from app.core import reqctx
from app.core.config import settings


class JsonLogFormatter(logging.Formatter):
    """结构化 JSON 日志：ts / level / logger / msg / traceId（可选 exception）。"""

    def format(self, record: logging.LogRecord) -> str:
        import json

        payload: MutableMapping[str, Any] = {
            "ts": self.formatTime(record, "%Y-%m-%dT%H:%M:%S%z"),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
            "traceId": reqctx.current().trace_id,
        }
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False)


def configure_logging() -> None:
    level = logging.DEBUG if settings.debug else logging.INFO
    if settings.log_format.strip().lower() == "json":
        handler = logging.StreamHandler()
        handler.setFormatter(JsonLogFormatter())
        root = logging.getLogger()
        root.setLevel(level)
        root.handlers[:] = [handler]
        root.filters[:] = []
    else:
        logging.basicConfig(
            level=level,
            format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
            force=True,
        )


class MetricsRegistry:
    """线程安全的轻量运行指标聚合器（单进程粒度，重启归零，配合外部 Prometheus/抓取做长期存储）。"""

    def __init__(self, slow_threshold_ms: int | None = None) -> None:
        self._lock = threading.Lock()
        self._started = time.monotonic()
        self._threshold_ms = slow_threshold_ms
        self.total = 0
        self.by_class: dict[str, int] = {}
        self.slow_count = 0
        self.duration_sum_ms = 0.0
        self.duration_max_ms = 0.0
        self.in_flight = 0
        # label "METHOD /path/template" -> [count, sum_ms, max_ms, slow_count]
        self.routes: dict[str, list[float]] = {}

    def inc_in_flight(self, delta: int) -> None:
        with self._lock:
            self.in_flight += delta

    def _slow_threshold(self) -> int:
        return self._threshold_ms if self._threshold_ms is not None else settings.slow_request_ms

    def record(self, method: str, route_label: str, status_code: int, duration_ms: float) -> None:
        cls = f"{status_code // 100}xx"
        threshold = self._slow_threshold()
        slow = duration_ms >= threshold
        label = f"{method} {route_label}"[:120]
        with self._lock:
            self.total += 1
            self.by_class[cls] = self.by_class.get(cls, 0) + 1
            if slow:
                self.slow_count += 1
            self.duration_sum_ms += duration_ms
            if duration_ms > self.duration_max_ms:
                self.duration_max_ms = duration_ms
            agg = self.routes.setdefault(label, [0, 0.0, 0.0, 0])
            agg[0] += 1
            agg[1] += duration_ms
            if duration_ms > agg[2]:
                agg[2] = duration_ms
            if slow:
                agg[3] += 1

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            total = self.total
            avg_ms = round(self.duration_sum_ms / total, 2) if total else 0.0
            top_slow = sorted(
                self.routes.items(),
                key=lambda kv: (kv[1][1] / kv[1][0] if kv[1][0] else 0, kv[1][2]),
                reverse=True,
            )[:15]
            top_list = [
                {
                    "route": k,
                    "count": int(v[0]),
                    "avgMs": round(v[1] / v[0], 2) if v[0] else 0.0,
                    "maxMs": round(v[2], 2),
                    "slowCount": int(v[3]),
                }
                for k, v in top_slow
            ]
            snap = {
                "version": settings.app_version,
                "uptimeSec": round(time.monotonic() - self._started, 1),
                "totalRequests": total,
                "byClass": dict(self.by_class),
                "slowRequests": self.slow_count,
                "slowThresholdMs": self._slow_threshold(),
                "avgDurationMs": avg_ms,
                "maxDurationMs": round(self.duration_max_ms, 2),
                "inFlight": self.in_flight,
                "topSlowRoutes": top_list,
            }

        pool = {}
        try:
            from app.core.db import engine

            pool = {
                "size": engine.pool.size(),
                "checkedOut": engine.pool.checkedout(),
                "checkedIn": engine.pool.checkedin(),
            }
        except Exception:  # noqa: BLE001 —— 连接池状态只读尽力获取
            pool = {}
        snap["dbPool"] = pool
        return snap

    def prometheus_text(self) -> str:
        s = self.snapshot()
        lines = [
            "# TYPE bizsys_uptime_seconds gauge",
            f"bizsys_uptime_seconds {s['uptimeSec']}",
            "# TYPE bizsys_http_requests_total counter",
            f"bizsys_http_requests_total {s['totalRequests']}",
            "# TYPE bizsys_http_slow_requests_total counter",
            f"bizsys_http_slow_requests_total {s['slowRequests']}",
            "# TYPE bizsys_http_in_flight gauge",
            f"bizsys_http_in_flight {s['inFlight']}",
            "# TYPE bizsys_http_request_duration_ms_avg gauge",
            f"bizsys_http_request_duration_ms_avg {s['avgDurationMs']}",
        ]
        for cls, n in sorted(s["byClass"].items()):
            lines.append(f'bizsys_http_requests_by_class_total{{class="{cls}"}} {n}')
        if s["dbPool"]:
            lines.append(f'bizsys_db_pool_checked_out {s["dbPool"].get("checkedOut", 0)}')
        return "\n".join(lines) + "\n"


registry = MetricsRegistry()
