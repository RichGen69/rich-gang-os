"""WebRTC transport — low-latency bidirectional audio + data channel
for avatar state. Uses aiortc on the server side (LAZY import).

Channels (as pasted):
  - audio-in  : mic from client (Opus, 48kHz, mono, 20ms frames)
  - audio-out : TTS to client (Opus, 48kHz, mono)
  - data      : avatar state sync (visemes, emotion, transcript deltas)

Completed from the paste: the pasted code called the undefined
voice_turn_from_track() and avatar_channel_handlers() and passed an
invalid rtcConfiguration=None kwarg alongside configuration=. Both
helpers are defined here, and only `configuration=` is passed.

Import-safe: aiortc is imported only inside establish_session().
"""
from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional

# Registry for "avatar" datachannel handlers: name -> handler(channel, message?)
_AVATAR_HANDLERS: Dict[str, Callable] = {}


def register_avatar_channel_handler(name: str, handler: Callable) -> Callable:
    _AVATAR_HANDLERS[name] = handler
    return handler


def get_avatar_channel_handlers() -> Dict[str, Callable]:
    return dict(_AVATAR_HANDLERS)


def clear_avatar_channel_handlers() -> None:
    _AVATAR_HANDLERS.clear()


def avatar_channel_handlers(channel: Any) -> Any:
    """Attach registered handlers to an "avatar" datachannel.

    If the channel exposes .on (aiortc style), a "message" listener is
    registered that dispatches to every registered handler. Returns
    the channel for chaining.
    """
    on = getattr(channel, "on", None)
    if callable(on) and _AVATAR_HANDLERS:

        @on("message")
        def _dispatch(message):  # noqa: ANN001, ANN202
            for handler in list(_AVATAR_HANDLERS.values()):
                handler(channel, message)

    return channel


async def voice_turn_from_track(track: Any, pc: Any, *, pipeline_fn: Optional[Callable] = None):
    """Route an incoming audio track into the voice turn pipeline.

    The pipeline function is injected (dependency injection, see
    pipeline.voice_turn). Without one this raises NotImplementedError
    rather than pretending a provider exists.
    """
    if pipeline_fn is None:
        raise NotImplementedError(
            "No voice pipeline injected: pass pipeline_fn (e.g. "
            "pipeline.voice_turn bound with providers) to handle audio tracks"
        )
    return await pipeline_fn(track, pc)


async def establish_session(
    offer_sdp: Dict[str, Any],
    ice_servers: List[Dict[str, Any]],
    *,
    peer_connection_factory: Optional[Callable[..., Any]] = None,
    voice_handler: Optional[Callable] = None,
) -> Dict[str, Any]:
    """Create an aiortc peer connection, set the remote offer, answer.

    `peer_connection_factory` is a test/DI seam; when None, aiortc is
    imported lazily.
    """
    if peer_connection_factory is None:
        try:
            from aiortc import RTCPeerConnection, RTCSessionDescription  # type: ignore  # lazy import
        except ImportError as exc:
            raise ImportError(
                "aiortc is required to establish a WebRTC session; "
                "install aiortc or inject peer_connection_factory"
            ) from exc
        pc = RTCPeerConnection(configuration={"iceServers": ice_servers})
    else:
        RTCSessionDescription = None  # injected factory provides its own typing
        pc = peer_connection_factory(configuration={"iceServers": ice_servers})

    # Audio track forwarding: client mic -> STT (via injected handler)
    on = getattr(pc, "on", None)
    if callable(on):

        @on("track")
        async def on_track(track):  # noqa: ANN001, ANN202
            if getattr(track, "kind", None) == "audio":
                await voice_turn_from_track(track, pc, pipeline_fn=voice_handler)

        @on("datachannel")
        def on_datachannel(channel):  # noqa: ANN001, ANN202
            if getattr(channel, "label", None) == "avatar":
                avatar_channel_handlers(channel)

    if RTCSessionDescription is not None:
        await pc.setRemoteDescription(RTCSessionDescription(**offer_sdp))
    else:
        await pc.setRemoteDescription(offer_sdp)
    answer = await pc.createAnswer()
    await pc.setLocalDescription(answer)
    return {"sdp": pc.localDescription.sdp, "type": pc.localDescription.type}
