"""Environment-only configuration for the voice stack.

Rules:
- Secrets are read ONLY from environment variables. There are no
  default secrets, anywhere.
- Missing required variables raise ConfigError naming every missing
  variable, so an operator knows exactly what to set.
- This module imports cleanly with no environment set and no provider
  SDKs installed; validation happens only when load_config() /
  require() is called.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Iterable, Mapping, Optional


class ConfigError(ValueError):
    """Raised when required environment configuration is missing/invalid."""

    def __init__(self, missing: Iterable[str] = (), message: str = ""):
        self.missing = tuple(missing)
        if message:
            super().__init__(message)
        elif self.missing:
            super().__init__(
                "Missing required environment variable(s): "
                + ", ".join(self.missing)
            )
        else:
            super().__init__("Invalid configuration")


# Voice-id placeholder defaults.
# These literals are NOT real provider voice IDs. They are the pasted
# placeholders, kept only so an operator can see what env var to set.
CARTESIA_VOICE_ID_DEFAULT = "danny-v1-male-us-mid"  # PLACEHOLDER — UNVERIFIED, not a real provider voice ID
PIPELINE_VOICE_ID_DEFAULT = "danny-male-us-mid"  # PLACEHOLDER — UNVERIFIED, not a real provider voice ID

SUPPORTED_TTS_PROVIDERS = ("cartesia", "elevenlabs")


@dataclass
class Config:
    livekit_url: Optional[str] = None
    livekit_api_key: Optional[str] = None
    livekit_api_secret: Optional[str] = None
    liveavatar_api_key: Optional[str] = None
    heygen_liveavatar_id: Optional[str] = None
    deepgram_api_key: Optional[str] = None
    cartesia_api_key: Optional[str] = None
    elevenlabs_api_key: Optional[str] = None
    openai_api_key: Optional[str] = None

    tts_provider: str = "cartesia"  # cartesia | elevenlabs (env TTS_PROVIDER)
    stt_model: str = "nova-3"  # env STT_MODEL
    stt_language: str = "en-US"
    llm_model: str = "gpt-6-astra"  # env LLM_MODEL; pasted default, unverified in this env
    llm_temperature: float = 0.2
    cartesia_model: str = "sonic-2"  # env CARTESIA_MODEL
    # PLACEHOLDER — UNVERIFIED, not a real provider voice ID (env CARTESIA_VOICE_ID)
    cartesia_voice_id: str = CARTESIA_VOICE_ID_DEFAULT
    # PLACEHOLDER — UNVERIFIED, not a real provider voice ID (env ELEVENLABS_VOICE_ID / VOICE_ID)
    voice_id: str = PIPELINE_VOICE_ID_DEFAULT

    def require(self, *names: str) -> "Config":
        """Raise ConfigError naming any of `names` that are empty/missing.

        `names` are attribute names, e.g. require("livekit_url").
        The error message names the corresponding ENV VAR(S).
        """
        attr_to_env = {
            "livekit_url": "LIVEKIT_URL",
            "livekit_api_key": "LIVEKIT_API_KEY",
            "livekit_api_secret": "LIVEKIT_API_SECRET",
            "liveavatar_api_key": "LIVEAVATAR_API_KEY",
            "heygen_liveavatar_id": "HEYGEN_LIVEAVATAR_ID",
            "deepgram_api_key": "DEEPGRAM_API_KEY",
            "cartesia_api_key": "CARTESIA_API_KEY",
            "elevenlabs_api_key": "ELEVENLABS_API_KEY",
            "openai_api_key": "OPENAI_API_KEY",
        }
        missing = []
        for name in names:
            if not getattr(self, name, None):
                missing.append(attr_to_env.get(name, name.upper()))
        if missing:
            raise ConfigError(missing)
        return self

    def require_livekit(self) -> "Config":
        return self.require("livekit_url", "livekit_api_key", "livekit_api_secret")

    def require_liveavatar(self) -> "Config":
        return self.require("liveavatar_api_key", "heygen_liveavatar_id")

    def require_deepgram(self) -> "Config":
        return self.require("deepgram_api_key")

    def require_tts(self) -> "Config":
        if self.tts_provider == "cartesia":
            return self.require("cartesia_api_key")
        if self.tts_provider == "elevenlabs":
            return self.require("elevenlabs_api_key")
        raise ConfigError(
            message=f"Invalid TTS_PROVIDER {self.tts_provider!r}: "
            f"expected one of {SUPPORTED_TTS_PROVIDERS}"
        )


def _get(env: Mapping[str, str], key: str, default: Optional[str] = None) -> Optional[str]:
    v = env.get(key)
    if v is None or v == "":
        return default
    return v


def load_config(
    env: Optional[Mapping[str, str]] = None,
    *,
    required: Iterable[str] = (),
) -> Config:
    """Build Config from `env` (default: os.environ).

    Does NOT raise for missing values unless `required` names env vars
    that are absent/empty, in which case ConfigError names them all.
    Never invents a secret default.
    """
    source: Mapping[str, str] = os.environ if env is None else env

    tts_provider = (_get(source, "TTS_PROVIDER", "cartesia") or "cartesia").lower()
    if tts_provider not in SUPPORTED_TTS_PROVIDERS:
        raise ConfigError(
            message=f"Invalid TTS_PROVIDER {tts_provider!r}: "
            f"expected one of {SUPPORTED_TTS_PROVIDERS}"
        )

    try:
        llm_temperature = float(_get(source, "LLM_TEMPERATURE", "0.2") or "0.2")
    except ValueError:
        raise ConfigError(message="Invalid LLM_TEMPERATURE: expected a number")

    cfg = Config(
        livekit_url=_get(source, "LIVEKIT_URL"),
        livekit_api_key=_get(source, "LIVEKIT_API_KEY"),
        livekit_api_secret=_get(source, "LIVEKIT_API_SECRET"),
        liveavatar_api_key=_get(source, "LIVEAVATAR_API_KEY"),
        heygen_liveavatar_id=_get(source, "HEYGEN_LIVEAVATAR_ID"),
        deepgram_api_key=_get(source, "DEEPGRAM_API_KEY"),
        cartesia_api_key=_get(source, "CARTESIA_API_KEY"),
        elevenlabs_api_key=_get(source, "ELEVENLABS_API_KEY"),
        openai_api_key=_get(source, "OPENAI_API_KEY"),
        tts_provider=tts_provider,
        stt_model=_get(source, "STT_MODEL", "nova-3") or "nova-3",
        stt_language=_get(source, "STT_LANGUAGE", "en-US") or "en-US",
        llm_model=_get(source, "LLM_MODEL", "gpt-6-astra") or "gpt-6-astra",
        llm_temperature=llm_temperature,
        cartesia_model=_get(source, "CARTESIA_MODEL", "sonic-2") or "sonic-2",
        cartesia_voice_id=_get(source, "CARTESIA_VOICE_ID", CARTESIA_VOICE_ID_DEFAULT) or CARTESIA_VOICE_ID_DEFAULT,  # PLACEHOLDER — UNVERIFIED, not a real provider voice ID
        voice_id=_get(source, "VOICE_ID", PIPELINE_VOICE_ID_DEFAULT) or PIPELINE_VOICE_ID_DEFAULT,  # PLACEHOLDER — UNVERIFIED, not a real provider voice ID
    )

    required_list = list(required)
    if required_list:
        missing = [name for name in required_list if not source.get(name)]
        if missing:
            raise ConfigError(missing)
    return cfg


# Backwards-friendly alias
get_config = load_config
