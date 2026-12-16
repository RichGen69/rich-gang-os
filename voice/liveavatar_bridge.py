"""LiveAvatar bridge — attach a HeyGen LiveAvatar renderer to a session.

Completed from the paste. LiveKit / liveavatar plugin imports are LAZY
(inside the function), so this module imports with no SDKs installed.
No live call is made by importing this module.
"""
from __future__ import annotations

from typing import Any, Callable, Optional

from .config import ConfigError, load_config


async def attach_liveavatar_to_session(
    session: Any,
    room_name: str,
    *,
    avatar_id: Optional[str] = None,
    api_key: Optional[str] = None,
    avatar_session_factory: Optional[Callable[..., Any]] = None,
):
    """
    Attaches a HeyGen LiveAvatar renderer to an existing LiveKit session.
    The avatar subscribes to the agent's TTS audio track and publishes
    a synchronised video track into the room.

    `avatar_session_factory` (tests / DI) constructs the AvatarSession;
    when None, livekit.plugins.liveavatar is imported lazily.
    Returns the AvatarSession. The avatar publishes an `avatar_video`
    track to the room; the Flutter client subscribes to that track.
    """
    cfg = load_config()
    resolved_avatar = avatar_id or cfg.heygen_liveavatar_id
    if not resolved_avatar:
        raise ConfigError(["HEYGEN_LIVEAVATAR_ID"])
    resolved_key = api_key or cfg.liveavatar_api_key
    if not resolved_key:
        raise ConfigError(["LIVEAVATAR_API_KEY"])

    if avatar_session_factory is None:
        try:
            from livekit.plugins import liveavatar  # lazy import
        except ImportError as exc:
            raise ImportError(
                "livekit.plugins.liveavatar is required; install the "
                "LiveKit Agents SDK or inject avatar_session_factory"
            ) from exc
        avatar_session_factory = liveavatar.AvatarSession

    avatar = avatar_session_factory(
        avatar_id=resolved_avatar,
        api_key=resolved_key,
        mode="lite",  # Avatar-only rendering
        room_name=room_name,
    )

    # Start the avatar renderer — it joins the room and listens for audio.
    # LiveKit room is shared — no separate WebRTC stack required.
    await avatar.start(
        agent_session=session,
        room=session.room,
    )
    return avatar
