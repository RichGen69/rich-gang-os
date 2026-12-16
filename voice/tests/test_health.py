"""D7-class fix tests: health must be LIVE — refreshed on a cadence,
stale-visible after the window, never a frozen startup value.

(The paste-era defect: HealthScore computed once at build time; five
minutes stale it still displayed 100.)
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..")))

from rich_gang_os.voice.health import HealthMonitor  # noqa: E402


class FakeClock:
    def __init__(self, t=1000.0):
        self.t = t

    def __call__(self):
        return self.t


def all_ok_probes(status="ok"):
    return {name: (lambda s=status: s) for name in ("stt", "llm", "tts", "avatar", "transport")}


class TestHealthFreshness(unittest.TestCase):
    def test_fix_d7_health_goes_stale_after_window(self):
        clock = FakeClock()
        mon = HealthMonitor(all_ok_probes(), clock=clock)
        mon.refresh()
        snap = mon.snapshot()
        self.assertEqual(snap["stt"]["status"], "ok")
        self.assertTrue(snap["stt"]["fresh"])
        # Inside the window (15s): still the measured value.
        clock.t += 10.0
        self.assertEqual(mon.snapshot()["stt"]["status"], "ok")
        # Past the window: reported STALE — the old "ok" is only last_known.
        clock.t += 6.0  # age 16s > 15s window
        snap = mon.snapshot()
        self.assertEqual(snap["stt"]["status"], "stale")
        self.assertEqual(snap["stt"]["last_known"], "ok")
        self.assertFalse(snap["stt"]["fresh"])
        self.assertEqual(snap["overall"]["status"], "stale")

    def test_fix_d7_refresh_updates_status(self):
        clock = FakeClock()
        state = {"s": "down"}
        probes = all_ok_probes()
        probes["tts"] = lambda: state["s"]
        mon = HealthMonitor(probes, clock=clock)
        mon.refresh()
        self.assertEqual(mon.snapshot()["tts"]["status"], "down")
        state["s"] = "ok"
        clock.t += 30.0  # long past the window: stale until refreshed
        self.assertEqual(mon.snapshot()["tts"]["status"], "stale")
        mon.refresh()
        snap = mon.snapshot()
        self.assertEqual(snap["tts"]["status"], "ok")
        self.assertTrue(snap["tts"]["fresh"])
        self.assertEqual(snap["tts"]["age_s"], 0.0)

    def test_fix_d7_health_not_frozen_at_startup_value(self):
        clock = FakeClock()
        mon = HealthMonitor(all_ok_probes(), clock=clock)
        # Before ANY measurement there is no health value at all — the
        # paste's bug was a confident number manufactured at build time.
        snap = mon.snapshot()
        self.assertEqual(snap["stt"]["status"], "unknown")
        self.assertEqual(snap["overall"]["status"], "unknown")
        mon.refresh()
        fresh = mon.snapshot()
        self.assertEqual(fresh["stt"]["status"], "ok")
        # Same stored status, different time, different verdict.
        clock.t += 60.0
        later = mon.snapshot()
        self.assertEqual(later["stt"]["status"], "stale")
        self.assertNotEqual(fresh["stt"]["status"], later["stt"]["status"])

    def test_refresh_cadence_predicate(self):
        clock = FakeClock()
        mon = HealthMonitor(all_ok_probes(), clock=clock)
        self.assertTrue(mon.due_for_refresh())  # never refreshed
        mon.refresh()
        self.assertFalse(mon.due_for_refresh())
        clock.t += 4.9  # < 5s interval
        self.assertFalse(mon.due_for_refresh())
        clock.t += 0.2  # past the interval
        self.assertTrue(mon.due_for_refresh())

    def test_probe_exception_is_recorded_not_swallowed(self):
        def boom():
            raise RuntimeError("provider unreachable")

        probes = all_ok_probes()
        probes["stt"] = boom
        mon = HealthMonitor(probes, clock=FakeClock())
        mon.refresh()
        self.assertEqual(mon.snapshot()["stt"]["status"], "error")


if __name__ == "__main__":
    unittest.main()
