"""LiveAvatar LITE session orchestrator.

Completed from the paste:
  POST https://api.liveavatar.com/v1/sessions/start
  mode lite, Bearer key from env, 10s timeout, raise_for_status,
  returns the parsed JSON ({session_id, livekit_url, livekit_token, ...}).

httpx is imported LAZILY inside create_liveavatar_session(), so this
module imports cleanly with httpx not installed and no keys set.
Tests inject a client_factory test double instead of httpx.
No live call is made by importing this module.
"""
from __future__ import annotations

import os
from typing import Any, Callable, Dict, Optional

from .config import ConfigError, load_config

LIVEAVATAR_SESSIONS_URL = "https://api.liveavatar.com/v1/sessions/start"
TIMEOUT_SECONDS = 10.0


def build_session_request(room_name: str, avatar_id: str, api_key: str) -> Dict[str, Any]:
    """Pure request-shape builder (testable without any HTTP library)."""
    return {
        "url": LIVEAVATAR_SESSIONS_URL,
        "headers": {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        "json": {
            "mode": "lite",
            "avatar_id": avatar_id,
            "room_name": room_name,
        },
        "timeout": TIMEOUT_SECONDS,
    }


async def create_liveavatar_session(
    room_name: str,
    avatar_id: Optional[str] = None,
    *,
    api_key: Optional[str] = None,
    client_factory: Optional[Callable[[], Any]] = None,
) -> Dict[str, Any]:
    """
    Create a LITE-mode LiveAvatar session token.
    The response includes the LiveKit room credentials for the avatar.

    avatar_id defaults to env HEYGEN_LIVEAVATAR_ID; api_key defaults to
    env LIVEAVATAR_API_KEY. Missing values raise ConfigError naming
    the missing env var. `client_factory` (tests) returns an async
    context manager client with an async .post(...) method like
    httpx.AsyncClient; when None, httpx is imported lazily.
    """
    cfg = load_config()
    resolved_key = api_key or cfg.liveavatar_api_key
    if not resolved_key:
        raise ConfigError(["LIVEAVATAR_API_KEY"])
    resolved_avatar = avatar_id or cfg.heygen_liveavatar_id
    if not resolved_avatar:
        raise ConfigError(["HEYGEN_LIVEAVATAR_ID"])

    req = build_session_request(room_name, resolved_avatar, resolved_key)

    if client_factory is None:
        try:
            import httpx  # lazy import — not required at module import time
        except ImportError as exc:
            raise ImportError(
                "httpx is required to create a LiveAvatar session; "
                "install httpx or inject client_factory"
            ) from exc
        client_factory = lambda: httpx.AsyncClient()  # noqa: E731

    async with client_factory() as client:
        r = await client.post(
            req["url"],
            headers=req["headers"],
            json=req["json"],
            timeout=req["timeout"],
        )
        r.raise_for_status()
        return r.json()  # { session_id, livekit_url, livekit_token, ... }
