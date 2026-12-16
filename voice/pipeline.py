"""Streaming voice pipeline — STT -> LLM -> TTS, streaming at every stage.

Completed from the paste. Provider functions are INJECTED callables
(dependency injection): `stt_stream_fn` and `tts_stream_fn`. This module
ships no provider implementation and pretends to none — calling
voice_turn() without injected providers raises NotImplementedError.

Barge-in: the paste delegated cancellation to the transport layer.
Here the pipeline owns a CancellationToken (an asyncio.Event wrapper);
any caller (transport, VAD hook, UI) can call token.cancel() and the
chunk stream stops at the next chunk boundary. The token is also
exposed on the returned async generator's caller side via the
explicit argument, so the transport does not need a second channel.

Import-safe: no provider SDKs are imported at module level.
"""
from __future__ import annotations

import asyncio
import os
from dataclasses import dataclass
from typing import AsyncIterator, Awaitable, Callable, Optional, Union

from .config import PIPELINE_VOICE_ID_DEFAULT
from .instrumentation import StageTimer


@dataclass
class TranscriptPartial:
    text: str
    is_final: bool = False


@dataclass
class VoiceConfig:
    stt_provider: str = "deepgram"  # "deepgram" | "whisper"
    tts_provider: str = "cartesia"  # "cartesia" | "elevenlabs"
    # Env-var placeholder default:
    voice_id: str = os.environ.get("VOICE_ID", PIPELINE_VOICE_ID_DEFAULT)  # PLACEHOLDER — UNVERIFIED, not a real provider voice ID
    sample_rate_out: int = 24_000
    barge_in: bool = True


class CancellationToken:
    """Cooperative cancellation signal for a single turn (barge-in)."""

    def __init__(self):
        self._event = asyncio.Event()

    def cancel(self) -> None:
        self._event.set()

    @property
    def is_cancelled(self) -> bool:
        return self._event.is_set()

    @property
    def event(self) -> asyncio.Event:
        return self._event

    async def wait(self) -> None:
        await self._event.wait()


# Type aliases for injected providers.
# stt_stream_fn: (audio_in, cfg_or_provider) -> AsyncIterator[TranscriptPartial-like]
#   Objects yielded must expose .text and .is_final (TranscriptPartial does).
# tts_stream_fn: (tokens_async_iter, cfg) -> AsyncIterator[bytes]
STTStreamFn = Callable[..., AsyncIterator]
TTSStreamFn = Callable[..., AsyncIterator]
CallModelFn = Callable[[str], Union[AsyncIterator[str], Awaitable[AsyncIterator[str]]]]


def _not_injected_stt(*args, **kwargs):
    raise NotImplementedError(
        "No STT provider injected: pass stt_stream_fn to voice_turn(). "
        "This module ships no provider implementation."
    )


def _not_injected_tts(*args, **kwargs):
    raise NotImplementedError(
        "No TTS provider injected: pass tts_stream_fn to voice_turn(). "
        "This module ships no provider implementation."
    )


async def _aiter_tokens(call_model: CallModelFn, transcript: str) -> AsyncIterator[str]:
    result = call_model(transcript)
    # Support async-callable returning an async iterator, a coroutine
    # returning one, or a directly returned async iterator.
    if asyncio.iscoroutine(result):
        result = await result
    async for token in result:  # type: ignore[union-attr]
        yield token


async def voice_turn(
    audio_in: AsyncIterator[bytes],
    call_model: CallModelFn,
    cfg: Optional[VoiceConfig] = None,
    *,
    stt_stream_fn: Optional[STTStreamFn] = None,
    tts_stream_fn: Optional[TTSStreamFn] = None,
    cancel_token: Optional[CancellationToken] = None,
    timer: Optional[StageTimer] = None,
) -> AsyncIterator[bytes]:
    """
    One turn of conversation. Yields audio chunks as they become ready.

    Order guarantee: LLM is not started until the first FINAL transcript
    is received from STT. TTS chunks are yielded in the order the TTS
    provider produces them. Cancelling `cancel_token` stops the stream
    at the next chunk boundary (and stops consuming LLM/TTS).
    """
    if cfg is None:
        cfg = VoiceConfig()
    if cancel_token is None:
        cancel_token = CancellationToken()
    if stt_stream_fn is None:
        _not_injected_stt()
    if tts_stream_fn is None:
        _not_injected_tts()

    # 1. STT — streaming, cancellable. Pasted shape: stt_stream(audio_in, provider)
    transcript_final: Optional[str] = None
    saw_partial = False
    try:
        stt_iter = stt_stream_fn(audio_in, cfg.stt_provider)  # type: ignore[misc]
    except TypeError:
        # Accept providers that take (audio_in, cfg) instead.
        stt_iter = stt_stream_fn(audio_in, cfg)  # type: ignore[misc]
    async for partial in stt_iter:
        if cancel_token.is_cancelled:
            return
        if timer is not None and not saw_partial:
            timer.mark("stt_first_partial")
        saw_partial = True
        if getattr(partial, "is_final", False):
            transcript_final = getattr(partial, "text", None)
            if timer is not None:
                timer.mark("stt_final")
            break

    if not transcript_final:
        if timer is not None:
            timer.mark("turn_end")
        return

    if cancel_token.is_cancelled:
        return

    # 2 + 3. LLM token stream piped into TTS, with first-token timing
    # and per-chunk cancellation checks.
    tokens = _aiter_tokens(call_model, transcript_final)

    first_token_seen = False

    async def timed_tokens() -> AsyncIterator[str]:
        nonlocal first_token_seen
        async for tok in tokens:
            if cancel_token.is_cancelled:
                return
            if timer is not None and not first_token_seen:
                timer.mark("llm_first_token")
            first_token_seen = True
            yield tok

    try:
        tts_iter = tts_stream_fn(timed_tokens(), cfg)  # type: ignore[misc]
    except TypeError:
        tts_iter = tts_stream_fn(timed_tokens(), cfg, cancel_token)  # type: ignore[misc]

    first_audio_seen = False
    async for audio_chunk in tts_iter:
        if cancel_token.is_cancelled:
            return
        if timer is not None and not first_audio_seen:
            timer.mark("tts_first_audio")
        first_audio_seen = True
        yield audio_chunk

    if timer is not None:
        timer.mark("turn_end")
