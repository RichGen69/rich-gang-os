# Latency Budgets — UNVERIFIED TARGETS ONLY

> Every number in this document is an **UNVERIFIED TARGET — never measured**.
> No measurement, benchmark, or live run of this stack exists in this
> workspace. Do not quote any figure here as an achieved latency, a
> benchmark result, or a production statistic, in any pitch, listing,
> or report.

The paste supplied **three mutually inconsistent** latency budget
tables. They cannot all be the budget: their end-to-end figures are
~650–850 ms, ~550–750 ms, and ≤570 ms, with different p95 targets and
different per-stage splits. That inconsistency is recorded here
explicitly, not reconciled by picking a favourite.

---

## Table A — first pasted table

All values: **UNVERIFIED TARGET — never measured**

| Stage | Target | Provider |
|---|---|---|
| Media Transport | < 20 ms — UNVERIFIED TARGET — never measured | LiveKit SFU (shared with avatar) |
| STT (First Token) | 150–300 ms — UNVERIFIED TARGET — never measured | Deepgram Nova-3 |
| LLM (First Token) | 200–300 ms — UNVERIFIED TARGET — never measured | GPT-6 Astra / Grok 4.7 |
| TTS (First Audio) | 75–120 ms — UNVERIFIED TARGET — never measured | Cartesia Sonic-2 |
| Avatar First Frame | < 300 ms — UNVERIFIED TARGET — never measured | HeyGen LiveAvatar (LITE) |
| End-to-End (E2E) | ~650–850 ms — UNVERIFIED TARGET — never measured; stated target: < 800 ms p95 — UNVERIFIED TARGET — never measured | — |

## Table B — "Production Latency Budget (LiveKit + Deepgram + Cartesia)"

All values: **UNVERIFIED TARGET — never measured**

| Stage | Target Latency | Implementation / Provider |
|---|---|---|
| Media Transport | < 20 ms — UNVERIFIED TARGET — never measured | LiveKit WebRTC SFU (TURN/TCP fallback) |
| STT (First Token) | 150–300 ms — UNVERIFIED TARGET — never measured | Deepgram Nova-3 (interim_results=True) |
| LLM (First Token) | 200–300 ms — UNVERIFIED TARGET — never measured | Claude/GPT streaming (preemptive_generation=True) |
| TTS (First Audio) | 75–120 ms — UNVERIFIED TARGET — never measured | Cartesia Sonic-2 / ElevenLabs Flash v2.5 |
| End-to-End (E2E) | ~550–750 ms — UNVERIFIED TARGET — never measured; stated target: < 650 ms p95 — UNVERIFIED TARGET — never measured | — |

## Table C — third pasted table (critical-path sum)

All values: **UNVERIFIED TARGET — never measured**

| Stage | Budget | Technology |
|---|---|---|
| Mic capture → VAD → first STT byte | 80 ms — UNVERIFIED TARGET — never measured | WebRTC audio track, Silero VAD |
| STT (streaming, partial → final) | 150 ms — UNVERIFIED TARGET — never measured | Deepgram Nova-3 or Whisper large-v3-turbo |
| LLM first token | 200 ms — UNVERIFIED TARGET — never measured | GPT-6 Astra stream, Grok 4.7 fast lane |
| TTS first audio chunk | 120 ms — UNVERIFIED TARGET — never measured | Cartesia Sonic-2 or ElevenLabs Turbo v3 |
| Audio playback start | 20 ms — UNVERIFIED TARGET — never measured | WebAudio API |
| End-to-end (user stops speaking → Danny starts responding) | ≤ 570 ms — UNVERIFIED TARGET — never measured | Sum of critical path |
| Viseme/lip-sync offset | + 40 ms — UNVERIFIED TARGET — never measured | Per-token phoneme → blend shapes |

---

## Why these disagree

- Table A E2E (~650–850 ms) vs Table B E2E (~550–750 ms) vs Table C
  E2E (≤570 ms): three different ranges for the same turn.
- Table B says p95 target < 650 ms; Table A says < 800 ms p95.
- Stage splits differ: TTS is 75–120 ms in A/B but a flat 120 ms in C;
  STT is 150–300 ms in A/B but a flat 150 ms in C; Table C adds mic/VAD
  (80 ms) and playback (20 ms) stages absent from A/B, and a +40 ms
  viseme offset absent from both.
- Provider names differ per table (LLM and TTS alternates change).

No source in the paste explains which table supersedes the others.
Treat all three as unreconciled draft targets from supplied material.

## How the first real measurements would be produced

`instrumentation.py` (`StageTimer`) is the measurement path — it
states no latency itself:

1. Create a `StageTimer` per turn (optionally with an emitter that
   forwards structured events to a log / the room data channel).
2. The pipeline (`pipeline.voice_turn(..., timer=timer)`) marks, on a
   monotonic clock: `stt_first_partial` at the first STT partial,
   `stt_final` at the first final transcript, `llm_first_token` at the
   first LLM token, `tts_first_audio` at the first TTS audio chunk,
   and `turn_end` at stream end.
3. Each mark emits a JSON-serializable dict
   `{event, turn_id, stage, t_mono, t_ms, elapsed_ms}`.
4. In a real deployment (with the operator's own provider keys, a live
   LiveKit room, and real audio — none of which exist in this sandbox),
   collect those events over many turns, then compute per-stage and
   end-to-end distributions (e.g. p50/p95) from the recorded
   `elapsed_ms` values. Only numbers computed that way, from those
   recorded events, would be measurements. Until then, there are none.
