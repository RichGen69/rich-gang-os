"""Provider-key checker for the Rich Gang OS voice stack.

Reports, per key, PRESENT / MISSING / MALFORMED / PLACEHOLDER, plus
which voice-stack stage each missing key gates. Shape checks only:

- No live provider call is ever made.
- No key VALUE is ever printed (not even partially). Only statuses
  and the names of missing variables are shown.
- A value equal to one of the code's known placeholder voice IDs is
  reported as PLACEHOLDER, not PRESENT — a placeholder is not a voice.

Exit code: 0 when every required key is PRESENT, 1 otherwise, so
scripts can gate on it. Usage: python3 voice/check_keys.py
"""
from __future__ import annotations

import os
import sys

CARTESIA_VOICE_ID_PLACEHOLDER = "danny-v1-male-us-mid"
PIPELINE_VOICE_ID_PLACEHOLDER = "danny-male-us-mid"

# (env var, stage gated, shape rule)
# shape: "nonempty" | "nonempty_nowhitespace" | "url" | "voice_id_cartesia" | "voice_id_elevenlabs"
CHECKS = [
    ("LIVEKIT_URL", "LiveKit room transport", "url"),
    ("LIVEKIT_API_KEY", "LiveKit room transport", "nonempty_nowhitespace"),
    ("LIVEKIT_API_SECRET", "LiveKit room transport", "nonempty_nowhitespace"),
    ("DEEPGRAM_API_KEY", "STT stage (Deepgram)", "nonempty_nowhitespace"),
    ("TTS_PROVIDER", "TTS provider selection", "tts_provider"),
    ("CARTESIA_API_KEY", "TTS stage (Cartesia)", "nonempty_nowhitespace"),
    ("ELEVENLABS_API_KEY", "TTS stage (ElevenLabs)", "nonempty_nowhitespace"),
    ("CARTESIA_VOICE_ID", "Danny's Cartesia voice", "voice_id_cartesia"),
    ("VOICE_ID", "Danny's ElevenLabs voice", "voice_id_elevenlabs"),
    ("LIVEAVATAR_API_KEY", "LiveAvatar session", "nonempty_nowhitespace"),
    ("HEYGEN_LIVEAVATAR_ID", "LiveAvatar avatar", "nonempty_nowhitespace"),
    ("OPENAI_API_KEY", "LLM stage", "nonempty_nowhitespace"),
]


def check(name: str, value: str | None, rule: str) -> str:
    if value is None or value == "":
        return "MISSING"
    if rule == "url":
        if value.startswith(("wss://", "https://")) and len(value) > 8:
            return "PRESENT"
        return "MALFORMED"
    if rule == "tts_provider":
        return "PRESENT" if value in ("cartesia", "elevenlabs") else "MALFORMED"
    if rule == "voice_id_cartesia":
        if value == CARTESIA_VOICE_ID_PLACEHOLDER:
            return "PLACEHOLDER"
        return "PRESENT" if not any(c.isspace() for c in value) else "MALFORMED"
    if rule == "voice_id_elevenlabs":
        if value == PIPELINE_VOICE_ID_PLACEHOLDER:
            return "PLACEHOLDER"
        return "PRESENT" if not any(c.isspace() for c in value) else "MALFORMED"
    # nonempty_nowhitespace
    if any(c.isspace() for c in value) or len(value) < 8:
        return "MALFORMED"
    return "PRESENT"


def main() -> int:
    env = os.environ
    provider = (env.get("TTS_PROVIDER") or "cartesia").lower()
    print("Rich Gang OS voice key check (shape only — no values shown, no provider calls)")
    if env.get("TTS_PROVIDER"):
        print(f"TTS_PROVIDER in env: {provider}")
    else:
        print("TTS_PROVIDER in env: (unset — code defaults to cartesia; not a blocker)")
    print("-" * 76)
    not_ready = 0
    for name, stage, rule in CHECKS:
        # An unset TTS_PROVIDER is not a blocker: the code defaults to
        # cartesia. Report it as DEFAULT and do not count it.
        if name == "TTS_PROVIDER" and not env.get("TTS_PROVIDER"):
            print(f"{name:<24} DEFAULT (cartesia) — gates: nothing on its own")
            continue
        # Only the selected TTS provider's key/voice is required; the
        # other provider's rows are informational.
        if name == "CARTESIA_API_KEY" and provider != "cartesia":
            print(f"{name:<24} SKIPPED (TTS provider is {provider}) — gates: {stage}")
            continue
        if name == "ELEVENLABS_API_KEY" and provider != "elevenlabs":
            print(f"{name:<24} SKIPPED (TTS provider is {provider}) — gates: {stage}")
            continue
        if name == "CARTESIA_VOICE_ID" and provider != "cartesia":
            print(f"{name:<24} SKIPPED (TTS provider is {provider}) — gates: {stage}")
            continue
        if name == "VOICE_ID" and provider != "elevenlabs":
            print(f"{name:<24} SKIPPED (TTS provider is {provider}) — gates: {stage}")
            continue
        status = check(name, env.get(name), rule)
        if status != "PRESENT":
            not_ready += 1
        note = ""
        if status == "PLACEHOLDER":
            note = " <- placeholder default from the paste; NOT a real provider voice ID"
        elif status == "MISSING":
            note = " <- gates: " + stage
        elif status == "MALFORMED":
            note = " <- set but fails the shape check; gates: " + stage
        print(f"{name:<24} {status}{note}")
    llm_model = env.get("LLM_MODEL")
    if llm_model in (None, "", "gpt-6-astra"):
        print("NOTE: LLM_MODEL is unset or the pasted default 'gpt-6-astra' — "
              "unverified in this environment; set it to a model your account has.")
    print("-" * 76)
    if not_ready:
        print(f"RESULT: {not_ready} required item(s) not ready — voice stack stays "
              "CODE-COMPLETE-NOT-RUN for live stages. See voice/KEY_SETUP.md.")
        return 1
    print("RESULT: all required keys PRESENT (shape only — live validity still "
          "unproven until a smoke run). See voice/KEY_SETUP.md.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
