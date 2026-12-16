import os, sys, unittest
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..")))
from rich_gang_os.voice.pipeline import CancellationToken, TranscriptPartial, VoiceConfig, voice_turn
from rich_gang_os.voice.instrumentation import StageTimer

async def _audio_in():
    yield b"\x00"

class TestPipeline(unittest.IsolatedAsyncioTestCase):
    async def test_ordering_and_llm_not_before_final(self):
        log = []
        async def fake_stt(audio_in, provider):
            # test double — not a real STT provider
            log.append("stt_partial")
            yield TranscriptPartial("hel", is_final=False)
            log.append("stt_final")
            yield TranscriptPartial("hello", is_final=True)
            yield TranscriptPartial("ignored", is_final=True)
        def fake_llm(text):
            # test double — not a real LLM
            log.append(f"llm_start:{text}")
            async def gen():
                for tok in ["A", "B"]:
                    log.append(f"tok:{tok}")
                    yield tok
            return gen()
        async def fake_tts(tokens, cfg):
            # test double — not a real TTS provider
            async for tok in tokens:
                yield f"audio:{tok}".encode()
        chunks = [c async for c in voice_turn(_audio_in(), fake_llm, VoiceConfig(), stt_stream_fn=fake_stt, tts_stream_fn=fake_tts)]
        self.assertEqual(chunks, [b"audio:A", b"audio:B"])
        # LLM started only after final, with final text
        self.assertLess(log.index("stt_final"), log.index("llm_start:hello"))
        self.assertNotIn("llm_start:hel", log)

    async def test_barge_in_cancel_stops_chunk_stream(self):
        async def fake_stt(audio_in, provider):
            # test double — not a real STT provider
            yield TranscriptPartial("hi", is_final=True)
        def fake_llm(text):
            async def gen():
                for tok in ["1", "2", "3", "4"]:
                    yield tok
            return gen()
        async def fake_tts(tokens, cfg):
            # test double — not a real TTS provider
            async for tok in tokens:
                yield f"chunk{tok}".encode()
        token = CancellationToken()
        agen = voice_turn(_audio_in(), fake_llm, VoiceConfig(), stt_stream_fn=fake_stt, tts_stream_fn=fake_tts, cancel_token=token)
        first = await agen.__anext__()
        self.assertEqual(first, b"chunk1")
        token.cancel()
        rest = [c async for c in agen]
        self.assertEqual(rest, [])

    async def test_empty_transcript_yields_nothing_and_llm_not_called(self):
        called = []
        async def fake_stt(audio_in, provider):
            # test double — not a real STT provider
            yield TranscriptPartial("", is_final=True)
        def fake_llm(text):
            called.append(text)
            async def gen():
                yield "x"
            return gen()
        async def fake_tts(tokens, cfg):
            # test double — not a real TTS provider
            async for tok in tokens:
                yield b"x"
        chunks = [c async for c in voice_turn(_audio_in(), fake_llm, VoiceConfig(), stt_stream_fn=fake_stt, tts_stream_fn=fake_tts)]
        self.assertEqual(chunks, [])
        self.assertEqual(called, [])

    async def test_timer_stages_emitted_in_order(self):
        timer = StageTimer(turn_id="t1")
        async def fake_stt(audio_in, provider):
            # test double — not a real STT provider
            yield TranscriptPartial("h", is_final=False)
            yield TranscriptPartial("hi", is_final=True)
        def fake_llm(text):
            async def gen():
                yield "A"
            return gen()
        async def fake_tts(tokens, cfg):
            # test double — not a real TTS provider
            async for tok in tokens:
                yield b"audio"
        chunks = [c async for c in voice_turn(_audio_in(), fake_llm, VoiceConfig(), stt_stream_fn=fake_stt, tts_stream_fn=fake_tts, timer=timer)]
        self.assertEqual(chunks, [b"audio"])
        stages = [e["stage"] for e in timer.events]
        self.assertEqual(stages, ["stt_first_partial", "stt_final", "llm_first_token", "tts_first_audio", "turn_end"])

if __name__ == "__main__":
    unittest.main()
