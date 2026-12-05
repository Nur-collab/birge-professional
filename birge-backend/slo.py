"""Bounded in-process SLI/SLO metrics collector for availability and latency."""
from __future__ import annotations

from collections import Counter, deque
from dataclasses import dataclass
import math
import threading
import time

_WINDOW_SECONDS = 900.0  # 15-minute rolling evaluation window
_MAX_SAMPLES = 4096
_PROBE_PATHS = {"/health", "/ready"}

SLO_AVAILABILITY_TARGET_PCT = 99.5
SLO_P95_TARGET_MS = 800.0
SLO_DEGRADED_AVAILABILITY_PCT = 99.0


@dataclass(frozen=True, slots=True)
class _Sample:
    ts: float
    route: str
    status_code: int
    duration_ms: float


class SloCollector:
    """Thread-safe rolling SLI tracker with bounded memory footprint."""

    def __init__(
        self,
        *,
        window_seconds: float = _WINDOW_SECONDS,
        max_samples: int = _MAX_SAMPLES,
    ) -> None:
        self._window_seconds = float(window_seconds)
        self._samples: deque[_Sample] = deque(maxlen=max_samples)
        self._lock = threading.Lock()
        self._started_at = time.monotonic()
        self._total_requests = 0
        self._total_5xx = 0
        self._probe_requests = 0

    def reset(self) -> None:
        with self._lock:
            self._samples.clear()
            self._started_at = time.monotonic()
            self._total_requests = 0
            self._total_5xx = 0
            self._probe_requests = 0

    def record(self, route: str, status_code: int, duration_ms: float) -> None:
        now = time.monotonic()
        clean_route = route or "/"
        with self._lock:
            if clean_route in _PROBE_PATHS:
                self._probe_requests += 1
                return
            self._total_requests += 1
            if status_code >= 500:
                self._total_5xx += 1
            self._samples.append(
                _Sample(
                    ts=now,
                    route=clean_route,
                    status_code=int(status_code),
                    duration_ms=max(0.0, float(duration_ms)),
                )
            )
            self._prune_locked(now)

    def _prune_locked(self, now: float) -> None:
        cutoff = now - self._window_seconds
        while self._samples and self._samples[0].ts < cutoff:
            self._samples.popleft()

    @staticmethod
    def _percentile(sorted_vals: list[float], pct: float) -> float:
        if not sorted_vals:
            return 0.0
        idx = min(
            len(sorted_vals) - 1,
            max(0, math.ceil((pct / 100.0) * len(sorted_vals)) - 1),
        )
        return round(sorted_vals[idx], 2)

    def snapshot(self) -> dict[str, object]:
        now = time.monotonic()
        with self._lock:
            self._prune_locked(now)
            samples = list(self._samples)
            total_all = self._total_requests
            total_5xx_all = self._total_5xx
            probes_all = self._probe_requests
            uptime_seconds = max(0, int(now - self._started_at))

        req_count = len(samples)
        count_2xx_3xx = sum(1 for s in samples if s.status_code < 400)
        count_4xx = sum(1 for s in samples if 400 <= s.status_code < 500)
        count_5xx = sum(1 for s in samples if s.status_code >= 500)

        durations = sorted(s.duration_ms for s in samples)
        p50 = self._percentile(durations, 50.0)
        p95 = self._percentile(durations, 95.0)
        p99 = self._percentile(durations, 99.0)

        if req_count == 0:
            availability_pct = 100.0
            error_budget_remaining_pct = 100.0
        else:
            availability_pct = round(((req_count - count_5xx) / req_count) * 100.0, 3)
            allowed_error_rate = 100.0 - SLO_AVAILABILITY_TARGET_PCT
            actual_error_rate = (count_5xx / req_count) * 100.0
            burn_ratio = actual_error_rate / allowed_error_rate
            error_budget_remaining_pct = round(max(0.0, (1.0 - burn_ratio) * 100.0), 2)

        error_routes = Counter(s.route for s in samples if s.status_code >= 500)
        top_5xx_routes = [
            {"route": route, "count": cnt} for route, cnt in error_routes.most_common(5)
        ]

        if availability_pct < SLO_DEGRADED_AVAILABILITY_PCT:
            status = "breached"
        elif (
            availability_pct < SLO_AVAILABILITY_TARGET_PCT
            or (req_count > 0 and p95 > SLO_P95_TARGET_MS)
        ):
            status = "degraded"
        else:
            status = "healthy"

        return {
            "slo_status": status,
            "window_seconds": int(self._window_seconds),
            "uptime_seconds": uptime_seconds,
            "targets": {
                "availability_pct": SLO_AVAILABILITY_TARGET_PCT,
                "p95_ms": SLO_P95_TARGET_MS,
            },
            "window": {
                "requests": req_count,
                "status_2xx_3xx": count_2xx_3xx,
                "status_4xx": count_4xx,
                "status_5xx": count_5xx,
                "availability_pct": availability_pct,
                "error_budget_remaining_pct": error_budget_remaining_pct,
                "latency_p50_ms": p50,
                "latency_p95_ms": p95,
                "latency_p99_ms": p99,
                "top_5xx_routes": top_5xx_routes,
            },
            "cumulative": {
                "requests": total_all,
                "status_5xx": total_5xx_all,
                "probe_requests": probes_all,
            },
        }


_collector = SloCollector()


def record_request(route: str, status_code: int, duration_ms: float) -> None:
    _collector.record(route, status_code, duration_ms)


def get_slo_snapshot() -> dict[str, object]:
    return _collector.snapshot()


def reset_slo_metrics() -> None:
    _collector.reset()
