import json, os, sys, unittest
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..")))
from rich_gang_os.voice.instrumentation import StageTimer

class TestInstrumentation(unittest.TestCase):
    def test_timing_events_monotonic_non_decreasing(self):
        timer = StageTimer(turn_id="abc")
        for stage in ["stt_first_partial", "stt_final", "llm_first_token", "tts_first_audio", "turn_end"]:
            timer.mark(stage)
        ts = [e["t_mono"] for e in timer.events]
        self.assertEqual(ts, sorted(ts))
        self.assertTrue(timer.is_monotonic())
        elapsed = [e["elapsed_ms"] for e in timer.events]
        self.assertEqual(elapsed, sorted(elapsed))

    def test_events_are_json_serializable_with_expected_keys(self):
        timer = StageTimer()
        ev = timer.mark("stt_final")
        for key in ("event", "turn_id", "stage", "t_mono", "t_ms", "elapsed_ms"):
            self.assertIn(key, ev)
        json.dumps(timer.events)  # must not raise
        json.loads(timer.to_json())

    def test_emitter_receives_events(self):
        seen = []
        timer = StageTimer(emitter=seen.append)
        timer.mark("llm_first_token")
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0]["stage"], "llm_first_token")

if __name__ == "__main__":
    unittest.main()
