"""Operator metrics package: recorder, timing, retention, maintenance /stats.

Boundaries:
- ``recorder`` — non-blocking writes (queue → Postgres samples)
- ``timing`` — ``span`` / ``timed`` helpers (SampleSink only)
- ``retention`` — age TTL + minute/hour downsample
- ``stats`` — maintenance gate + load the display window
- ``render`` — Telegram HTML table for that window
"""

from yuko.services.metrics.recorder import MetricsRecorder, SampleSink
from yuko.services.metrics.render import StatsRenderer
from yuko.services.metrics.retention import MetricsRetentionService
from yuko.services.metrics.stats import StatsService
from yuko.services.metrics.timing import span, timed, wrap_async

__all__ = [
    "MetricsRecorder",
    "MetricsRetentionService",
    "SampleSink",
    "StatsRenderer",
    "StatsService",
    "span",
    "timed",
    "wrap_async",
]
