"""Live health monitoring for the voice stack — the D7-class fix.

The pasted system computed a HealthScore ONCE (at build/startup) and
displayed it forever: five minutes stale, it still showed 100. That is
worse than no health display, because it lies confidently.

This monitor makes staleness impossible to hide:

* Every component status carries the time it was measured.
* A status is only reported as itself while it is FRESH — measured within
  STALENESS_WINDOW_S. Past the window the reported status becomes
  "stale" (with the last known value preserved as `last_known`), never
  the old value presented as current.
* Nothing is measured at import or construction: before the first
  refresh() every component reports "unknown". There is no startup
  default of "ok"/100 anywhere in this design.
* refresh() re-measures through injected probe callables; a host loop is
  expected to call it whenever due_for_refresh() is true
  (REFRESH_INTERVAL_S cadence).

Pure logic: the clock and the probes are injected, so all of this is
unit-tested without any provider (tests/test_health.py).
"""

from __future__ import annotations

import time
from typing import Callable, Dict, Mapping, Optional

REFRESH_INTERVAL_S = 5.0
STALENESS_WINDOW_S = 15.0

COMPONENTS = ("stt", "llm", "tts", "avatar", "transport")

Probe = Callable[[], str]  # returns "ok" | "degraded" | "down" (or raises)


class HealthMonitor:
    """Per-component health with explicit freshness.

    probes: mapping component name -> callable returning a status string.
    clock: monotonic time source (injected for tests).
    """

    def __init__(
        self,
        probes: Optional[Mapping[str, Probe]] = None,
        *,
        clock: Callable[[], float] = time.monotonic,
        refresh_interval_s: float = REFRESH_INTERVAL_S,
        staleness_window_s: float = STALENESS_WINDOW_S,
    ) -> None:
        self._probes: Dict[str, Probe] = dict(probes or {})
        self._clock = clock
        self.refresh_interval_s = float(refresh_interval_s)
        self.staleness_window_s = float(staleness_window_s)
        # component -> (status, measured_at). Empty until first refresh.
        self._measured: Dict[str, tuple] = {}
        self._last_refresh_at: Optional[float] = None

    def _now(self, now: Optional[float]) -> float:
        return self._clock() if now is None else float(now)

    def refresh(self, now: Optional[float] = None) -> Dict[str, dict]:
        """Re-measure every probed component NOW. A probe that raises is
        recorded as status "error" — a failing probe is information, not
        something to swallow."""
        t = self._now(now)
        for name, probe in self._probes.items():
            try:
                status = str(probe())
            except Exception:
                status = "error"
            self._measured[name] = (status, t)
        self._last_refresh_at = t
        return self.snapshot(now=t)

    def due_for_refresh(self, now: Optional[float] = None) -> bool:
        """True when the cadence says a host loop should refresh: never
        refreshed yet, or the last refresh is at least one interval old."""
        if self._last_refresh_at is None:
            return True
        return (self._now(now) - self._last_refresh_at) >= self.refresh_interval_s

    def snapshot(self, now: Optional[float] = None) -> Dict[str, dict]:
        """Current health view. Statuses older than the staleness window
        are reported as "stale" with `last_known` kept; components never
        measured report "unknown"."""
        t = self._now(now)
        out: Dict[str, dict] = {}
        for name in COMPONENTS:
            measured = self._measured.get(name)
            if measured is None:
                out[name] = {"status": "unknown", "age_s": None, "fresh": False}
                continue
            status, at = measured
            age = t - at
            if age > self.staleness_window_s:
                out[name] = {
                    "status": "stale",
                    "last_known": status,
                    "age_s": age,
                    "fresh": False,
                }
            else:
                out[name] = {"status": status, "age_s": age, "fresh": True}
        statuses = [c["status"] for c in out.values()]
        if all(s == "ok" for s in statuses):
            overall = "ok"
        elif any(s in ("stale", "unknown") for s in statuses):
            overall = "stale" if "stale" in statuses else "unknown"
        elif "down" in statuses or "error" in statuses:
            overall = "down"
        else:
            overall = "degraded"
        out["overall"] = {"status": overall}  # type: ignore[assignment]
        return out
