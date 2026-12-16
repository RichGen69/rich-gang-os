# Voice stack

One canonical Python worker + LiveAvatar bridge + WebRTC transport
(`livekit_worker.py`, `liveavatar_bridge.py`, `session_orchestrator.py`,
`webrtc_transport.py`, `pipeline.py`, `config.py`, `health.py`,
`instrumentation.py`), plus the null-safe Flutter `LiveAvatarView`
rewrite in `flutter/`.

State: **TESTS-PASS, CODE-COMPLETE-NOT-RUN for live stages.**
`python3 -m unittest discover -s tests` runs 26/26 with zero env and
zero provider SDKs. No live provider has been called from this tree.

## Getting it live — start here

**`KEY_SETUP.md`** is the complete provider-key onboarding kit: the
exact env var names the code reads, the order to create them, and what
each one unlocks. **`check_keys.py`** is the checker — shape checks
only, no values printed, no provider calls:

```bash
python3 voice/check_keys.py   # exit 1 until every required key is PRESENT
```

Baseline 2026-10-30: all keys MISSING, both voice IDs at PLACEHOLDER
defaults (`danny-v1-male-us-mid`, `danny-male-us-mid` — invented
placeholders from the paste, never real IDs). Creating accounts and
keys is Richard's step, in his own provider accounts; this kit only
makes that step exact.

Latency budgets from the paste live in `LATENCY_BUDGETS.md` and are
labelled **UNVERIFIED TARGETS — never measured** (three inconsistent
tables, zero provider runs). The stack measures its own stage timings
via `instrumentation.py` once it runs live.
