"""LiveKit Agents voice worker — ONE canonical worker (deduplicated).

The paste contained this worker twice, verbatim. This is the single
canonical version.

Wiring (as pasted, completed):
- Deepgram STT, model nova-3, interim_results=True, endpointing_ms=25
- Streaming LLM slot, provider by env (default: OpenAI plugin, as pasted)
- TTS by config: Cartesia or ElevenLabs plugin (env TTS_PROVIDER)
- Silero VAD, allow_interruptions=True (barge-in)
- Avatar-state broadcast on agent_state_changed: compact JSON to the
  room data channel (broadcast_avatar_state / build_avatar_state_message)
- Warm-up of VAD/TTS

Provider SDK imports are LAZY (inside functions), so this module
imports cleanly with no SDKs installed and no keys set.
No live call is made by importing this module.
"""
from __future__ import annotations

import json
import time
from typing import Any, Dict, Optional

from .config import Config, load_config


# ---------------------------------------------------------------------------
# Avatar-state broadcast (the paste referenced broadcast_avatar_state
# but never defined it — completed here)
# ---------------------------------------------------------------------------

def build_avatar_state_message(state: Any, *, extra: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Build the compact avatar-state payload. JSON-serializable.

    Shape: {"type": "avatar_state", "state": <str>, "ts": <float>}
    plus any `extra` keys (e.g. viseme data supplied by a caller).
    """
    state_str = getattr(state, "new_state", None) or getattr(state, "state", None) or str(state)
    payload: Dict[str, Any] = {
        "type": "avatar_state",
        "state": str(state_str),
        "ts": time.time(),
    }
    if extra:
        payload.update(extra)
    return payload


def build_avatar_state_bytes(state: Any, *, extra: Optional[Dict[str, Any]] = None) -> bytes:
    """Compact JSON encoding (no spaces) for the room data channel."""
    return json.dumps(
        build_avatar_state_message(state, extra=extra), separators=(",", ":")
    ).encode("utf-8")


async def broadcast_avatar_state(room_or_ctx: Any, state: Any, *, extra: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Emit avatar state to the room data channel if a room is available.

    Accepts a JobContext-like object (with .room) or a room directly.
    Rooms expose publish_data (livekit rtc.Room) — called when present.
    Always returns the payload dict so callers/tests can inspect it
    even when no live room exists.
    """
    payload = build_avatar_state_message(state, extra=extra)
    room = getattr(room_or_ctx, "room", room_or_ctx)
    publish = getattr(room, "publish_data", None) if room is not None else None
    if callable(publish):
        data = build_avatar_state_bytes(state, extra=extra)
        result = publish(data)
        # publish_data may be async (LiveKit) or sync (test doubles)
        if hasattr(result, "__await__"):
            await result
    return payload


def make_avatar_state_handler(room_or_ctx: Any, health_monitor: Any = None):
    """Return an agent_state_changed handler bound to a room/context.

    If a HealthMonitor is supplied, every broadcast carries its LIVE
    snapshot under "health" (D7-class fix: health is measured on a
    cadence and goes visibly stale — it is never a build-time constant).
    """

    def _handler(state: Any) -> Any:
        # LiveKit's event emitter is sync in the paste's usage; schedule
        # the async publish when an event loop is running, otherwise
        # just build the payload (no live room in tests / import checks).
        import asyncio

        extra = None
        if health_monitor is not None:
            extra = {"health": health_monitor.snapshot()}
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return build_avatar_state_message(state, extra=extra)
        return loop.create_task(broadcast_avatar_state(room_or_ctx, state, extra=extra))

    return _handler


# ---------------------------------------------------------------------------
# Agent + session construction (lazy SDK imports)
# ---------------------------------------------------------------------------

def _import_plugins():
    try:
        from livekit.plugins import cartesia, deepgram, elevenlabs, openai, silero  # type: ignore
    except ImportError as exc:
        raise ImportError(
            "LiveKit Agents plugins are required to run the worker; "
            "install livekit-agents and its plugins first"
        ) from exc
    return deepgram, openai, cartesia, elevenlabs, silero


def build_tts(cfg: Config):
    """Construct TTS by config. Lazy imports; raises if SDK missing."""
    _, _, cartesia, elevenlabs, _ = _import_plugins()
    if cfg.tts_provider == "elevenlabs":
        # Voice id comes from env-backed config (placeholder default in
        # config.py is explicitly unverified there).
        return elevenlabs.TTS(voice_id=cfg.voice_id)
    return cartesia.TTS(model=cfg.cartesia_model, voice=cfg.cartesia_voice_id)


def build_stt(cfg: Config):
    deepgram, _, _, _, _ = _import_plugins()
    return deepgram.STT(
        model=cfg.stt_model,
        language=cfg.stt_language,
        interim_results=True,  # Stream partials
        endpointing_ms=25,  # Fast turn-end detection, as pasted
    )


def build_llm(cfg: Config):
    """Streaming LLM slot. Provider by env LLM_PROVIDER (default openai)."""
    import os

    provider = os.environ.get("LLM_PROVIDER", "openai").lower()
    if provider != "openai":
        raise ValueError(
            f"Unsupported LLM_PROVIDER {provider!r}: only 'openai' is wired "
            "in this worker (the pasted default); add a plugin branch to extend"
        )
    _, openai_plugin, _, _, _ = _import_plugins()
    return openai_plugin.LLM(model=cfg.llm_model, temperature=cfg.llm_temperature)


def create_agent_class():
    """Return DannyVoiceAgent class, importing LiveKit lazily."""
    try:
        from livekit.agents import Agent  # type: ignore
    except ImportError as exc:
        raise ImportError(
            "livekit.agents is required to create the agent class"
        ) from exc

    class DannyVoiceAgent(Agent):
        def __init__(self):
            super().__init__(
                instructions="You are DANNY // OMNI-SOVEREIGN. Speak concisely, operator-grade.",
            )

        async def on_user_turn_completed(self, ctx):  # type: ignore[override]
            # Interruption/barge-in handling is native via Silero VAD
            # + allow_interruptions=True on the session.
            return None

    return DannyVoiceAgent


async def warm_up(vad: Any = None, tts: Any = None) -> Dict[str, bool]:
    """Warm up VAD and TTS to reduce cold-connect cost (as pasted intent).

    Calls a .warmup()/.load() coroutine/function when the component
    provides one; otherwise records that there was nothing to call.
    Never fabricates a measurement — returns only what was invoked.
    """
    warmed = {"vad": False, "tts": False}
    for name, comp in (("vad", vad), ("tts", tts)):
        if comp is None:
            continue
        fn = getattr(comp, "warmup", None) or getattr(comp, "warm_up", None)
        if callable(fn):
            result = fn()
            if hasattr(result, "__await__"):
                await result
            warmed[name] = True
    return warmed


async def voice_session(ctx: Any, *, cfg: Optional[Config] = None):
    """The rtc_session entry point body (paste: voice_session).

    Requires LiveKit SDKs + env config at CALL time, not import time.
    """
    if cfg is None:
        cfg = load_config()
    cfg.require_livekit()
    cfg.require_deepgram()
    cfg.require_tts()

    try:
        from livekit.agents import AgentSession  # type: ignore
        from livekit.plugins import silero  # type: ignore
    except ImportError as exc:
        raise ImportError(
            "LiveKit Agents SDK is required to start a voice session"
        ) from exc

    vad = silero.VAD.load()
    tts = build_tts(cfg)
    await warm_up(vad=vad, tts=tts)

    session = AgentSession(
        stt=build_stt(cfg),
        llm=build_llm(cfg),
        tts=tts,
        vad=vad,
        allow_interruptions=True,  # Barge-in enabled
    )

    # Health (D7-class fix): a live monitor, never a startup constant.
    # Probes are host-injected in production (each returns the component's
    # current status); this session constructs the monitor and the state
    # broadcasts carry its snapshot. Until a host loop refreshes it with
    # real probes, components honestly report "unknown".
    from .health import HealthMonitor

    health_monitor = HealthMonitor()

    # Bind avatar state stream to the data channel
    try:
        session.on(
            "agent_state_changed", make_avatar_state_handler(ctx, health_monitor)
        )
    except Exception:
        # Older/newer SDK event APIs differ; broadcast helper remains
        # available for manual wiring. Do not fail the session on this.
        pass

    agent_cls = create_agent_class()
    await session.start(
        room=ctx.room,
        agent=agent_cls(),
        room_input_options={"audio_enabled": True, "video_enabled": False},
    )
    await session.generate_reply(instructions="Greet the operator and await command.")
    return session


def create_server():
    """Create the AgentServer and register voice_session (lazy import)."""
    try:
        from livekit.agents import AgentServer  # type: ignore
    except ImportError as exc:
        raise ImportError("livekit.agents is required to create the server") from exc

    server = AgentServer()

    @server.rtc_session()
    async def _voice_session(ctx):  # noqa: ANN001
        return await voice_session(ctx)

    return server


if __name__ == "__main__":  # pragma: no cover
    # Running the worker requires the LiveKit Agents CLI/SDK and env
    # config. Importing this module never reaches here.
    create_server()
    raise SystemExit(
        "Start via the LiveKit Agents CLI (e.g. `python -m livekit.agents start`) "
        "with LIVEKIT_* env set; no live call was made by this import check."
    )
