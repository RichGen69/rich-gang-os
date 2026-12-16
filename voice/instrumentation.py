"""Stage timing instrumentation.

Real deployments MEASURE latency. This module only records monotonic
timestamps and emits structured events; it states no achieved latency
anywhere.

Stages (in turn order):
  stt_first_partial, stt_final, llm_first_token, tts_first_audio, turn_end
"""
from __future__ import annotations

import json
import time
import uuid
from typing import Callable, Dict, List, Optional

STAGES = (
    "stt_first_partial",
    "stt_final",
    "llm_first_token",
    "tts_first_audio",
    "turn_end",
)

Emitter = Callable[[Dict], None]


class StageTimer:
    """Monotonic per-stage timer for one voice turn."""

    def __init__(
        self,
        turn_id: Optional[str] = None,
        emitter: Optional[Emitter] = None,
        clock: Callable[[], float] = time.monotonic,
    ):
        self.turn_id = turn_id or uuid.uuid4().hex[:12]
        self._emitter = emitter
        self._clock = clock
        self._start = self._clock()
        self._marks: Dict[str, float] = {}
        self._events: List[Dict] = []

    @property
    def start(self) -> float:
        return self._start

    def mark(self, stage: str) -> Dict:
        """Record `stage` now; return and (if set) emit the event dict."""
        now = self._clock()
        # Monotonic clock guarantees non-decreasing, but clamp defensively
        # if a custom clock goes backwards.
        if self._events and now < self._events[-1]["t_mono"]:
            now = self._events[-1]["t_mono"]
        self._marks[stage] = now
        event = {
            "event": "timing",
            "turn_id": self.turn_id,
            "stage": stage,
            "t_mono": now,
            "t_ms": round((now - self._start) * 1000.0, 3),
            "elapsed_ms": round((now - self._start) * 1000.0, 3),
        }
        self._events.append(event)
        if self._emitter is not None:
            self._emitter(event)
        return event

    # Convenience wrappers
    def stt_first_partial(self) -> Dict:
        return self.mark("stt_first_partial")

    def stt_final(self) -> Dict:
        return self.mark("stt_final")

    def llm_first_token(self) -> Dict:
        return self.mark("llm_first_token")

    def tts_first_audio(self) -> Dict:
        return self.mark("tts_first_audio")

    def turn_end(self) -> Dict:
        return self.mark("turn_end")

    @property
    def marks(self) -> Dict[str, float]:
        return dict(self._marks)

    @property
    def events(self) -> List[Dict]:
        return list(self._events)

    def durations_ms(self) -> Dict[str, float]:
        """Elapsed ms from turn start per marked stage (measured, local)."""
        return {
            stage: round((t - self._start) * 1000.0, 3)
            for stage, t in self._marks.items()
        }

    def to_json(self) -> str:
        return json.dumps(self._events)

    def is_monotonic(self) -> bool:
        ts = [e["t_mono"] for e in self._events]
        return all(b >= a for a, b in zip(ts, ts[1:]))
