# Voice stack — provider key setup

**Status: NOTHING HERE IS SET YET.** Every key below is currently MISSING
in this environment (verified by running `check_keys.py` — see the
baseline at the bottom). Nothing in this document creates an account,
buys a key, or spends money. Those steps are Richard's, in his own
provider accounts. What this kit does is make those steps exact: the
precise variable names the code reads, the order to create them, and
what each one unlocks.

## Rules the code enforces (from `config.py`)

- Secrets come **only from environment variables**. There are no default
  secrets anywhere in the code, and no `.env` loader — values must be
  exported in the shell that runs the worker.
- **Never put a key in this repo, in a chat message, or in a committed
  file.** If a key ever lands in a file by accident, rotate it at the
  provider and treat the leaked copy as compromised.
- Missing required variables fail **explicitly**, naming every missing
  variable. That failure is correct behaviour, not a bug.

## What is needed, in order

Create accounts and keys in this order. Each step unlocks the stage
named beside it; later stages stay gated until their keys exist.

### 1. LiveKit Cloud — transport (required first)

| Env var | Value |
|---|---|
| `LIVEKIT_URL` | Your LiveKit Cloud project URL, `wss://…` |
| `LIVEKIT_API_KEY` | Project API key |
| `LIVEKIT_API_SECRET` | Project API secret |

Unlocks: the worker joining LiveKit rooms at all (`livekit_worker.py`
requires all three). Without these, the voice stack cannot run live in
any form — it fails explicitly naming the missing variables.

### 2. Deepgram — speech recognition

| Env var | Value |
|---|---|
| `DEEPGRAM_API_KEY` | Deepgram API key |

Unlocks: the STT stage. Default model is `STT_MODEL=nova-3`
(the app's built Deepgram model is Nova-3; keep the default unless your
Deepgram account shows otherwise).

### 3. Text-to-speech — pick ONE provider

Set `TTS_PROVIDER` to `cartesia` (default) or `elevenlabs`, then the
matching key:

| Env var | Value |
|---|---|
| `TTS_PROVIDER` | `cartesia` or `elevenlabs` |
| `CARTESIA_API_KEY` | Cartesia API key (only if `TTS_PROVIDER=cartesia`) |
| `ELEVENLABS_API_KEY` | ElevenLabs API key (only if `TTS_PROVIDER=elevenlabs`) |

Unlocks: the TTS stage.

### 4. Danny's real voice ID — the one item that must come from an actual account

| Env var | Value |
|---|---|
| `CARTESIA_VOICE_ID` | A real voice ID from YOUR Cartesia voice library (only if `TTS_PROVIDER=cartesia`) |
| `VOICE_ID` | A real voice ID from YOUR ElevenLabs voice library (only if `TTS_PROVIDER=elevenlabs`) |

**The two IDs currently in the code are invented placeholders and must
never be used as real IDs:** `danny-v1-male-us-mid` and
`danny-male-us-mid`. They exist only so an operator can see which
variable to set. If a voice ID variable is unset, the code silently
falls back to the placeholder — `check_keys.py` flags that state as
PLACEHOLDER, because a placeholder is not a voice. Pick the voice from
the provider's own library (Danny's tone brief lives in the app's
character definition: blunt, cocky, dry, operator-grade in the OS
register — see `persona/PERSONA_MAPPING.md` for the dual-register
resolution) and paste that provider's exact ID here.

Unlocks: Danny actually speaking in his own voice instead of the
system-TTS fallback.

### 5. LiveAvatar — the visible avatar

| Env var | Value |
|---|---|
| `LIVEAVATAR_API_KEY` | LiveAvatar API key (separate from any HeyGen video API key) |
| `HEYGEN_LIVEAVATAR_ID` | Your LiveAvatar avatar ID |

Unlocks: the avatar session (`session_orchestrator.py`) and the
LiveKit bridge (`liveavatar_bridge.py`) — the avatar video track in
the room. Without these, voice can run audio-only; the avatar stage
stays gated.

### 6. Language model — the brain of the voice turn

| Env var | Value |
|---|---|
| `OPENAI_API_KEY` | OpenAI API key for the worker's LLM slot |
| `LLM_MODEL` | (optional) Model name — **do not assume the pasted default `gpt-6-astra` exists.** Set this to a model name your account actually has access to. The pasted default is unverified in this environment. |

Unlocks: the LLM stage of a voice turn. Without it, a turn has no
brain; the worker fails explicitly rather than answering from nothing.

## After the keys exist

1. Export them in the worker's shell (never commit them anywhere).
2. Run the checker: `python3 voice/check_keys.py` — every row should
   read PRESENT. Any PLACEHOLDER row means a real ID still needs
   choosing.
3. Run the voice unit tests (`python3 -m unittest discover -s voice/tests`)
   — these do not call providers and stay green with or without keys.
4. Start the worker. The first live run is a **smoke test, not a
   launch**: one room, one turn, confirm STT → LLM → TTS → avatar
   each fire in order, then stop and review. Provider usage may bill
   to Richard's accounts — that is his call, made with the smoke test
   in front of him.

## Baseline (2026-10-30, from `check_keys.py`)

9 required items MISSING (LiveKit ×3, Deepgram, Cartesia key,
Cartesia voice ID, LiveAvatar key, LiveAvatar avatar ID, OpenAI key);
`TTS_PROVIDER` unset, which the code defaults to `cartesia` and is not
a blocker on its own; both voice IDs at PLACEHOLDER defaults when the
code falls back. The voice stack therefore remains
CODE-COMPLETE-NOT-RUN for live stages, exactly as the main README's
functionality ledger states. No live provider has been called from
this tree, and no key has been created, bought, or invented here.
