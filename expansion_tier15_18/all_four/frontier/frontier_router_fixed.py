"""Frontier router — FIXED, code-complete-not-run.

This fixes the two fit defects found in the Tier 15 paste audit
(2026-10-30):
  1. The pasted gateway called FrontierRouter(client=...) but the
     pasted router's __init__ took no client argument.
  2. The pasted gateway called orchestrator.boot() but the pasted
     orchestrator defined verify_systems(), not boot().

Fix applied here, and the matching gateway contract is in
GATEWAY_CONTRACT.md in this folder:
  - FrontierRouter takes an explicit `transport` (an object with a
    .post(provider, model_id, prompt) method). No transport is created
    internally, so no live HTTP call can happen by accident.
  - chat() fails explicitly, naming the missing env var, when the
    provider key is absent. It never falls back to a fake answer.
  - The orchestrator contract is: boot() = verify_systems() +
    connect NATS. A gateway must implement boot() that way; it must
    not call a verify_systems-only object as if it had boot().

Model IDs below are the PASTE'S IDs, marked UNVERIFIED. They are
configuration data, not a claim that these models exist, are
available to Richard, or were ever called. No provider was called
from this file. A live call requires, per provider: (a) the ID
confirmed against that provider's own docs/account, (b) a key
Richard supplies himself (never pasted in chat, never stored here),
and (c) an explicit live-call approval for that provider.
Video generation methods from the paste (_submit_higgsfield,
_submit_runway, Cosmos endpoint) are NOT implemented here — they
were referenced but not supplied, and the Cosmos endpoint was
unverified. They are listed as NOT_IMPLEMENTED in GATEWAY_CONTRACT.md.
"""

from dataclasses import dataclass


class MissingKeyError(RuntimeError):
    """Raised when a provider key env var is absent. Names the var."""


class TransportNotConfigured(RuntimeError):
    """Raised when chat() is called with no transport injected."""


class UnknownTaskError(ValueError):
    pass


@dataclass(frozen=True)
class ModelConfig:
    provider: str
    model_id: str
    max_tokens: int
    key_env: str
    status: str = "UNVERIFIED_PASTE_ID"


# Paste table, preserved verbatim as config, with status flags added.
FRONTIER_MODELS = {
    "reasoning": ModelConfig("anthropic", "claude-opus-5.5", 8192, "ANTHROPIC_API_KEY"),
    "fast": ModelConfig("openai", "gpt-6.1-sol", 4096, "OPENAI_API_KEY"),
    "vision": ModelConfig("google", "gemini-4-argon", 4096, "GOOGLE_API_KEY"),
    "edge": ModelConfig("nvidia", "nvidia/nemotron-3.5-bolt-74b", 4096, "NVIDIA_API_KEY"),
    "open_weight": ModelConfig("moonshot", "kimi-k3.1-pro", 8192, "MOONSHOT_API_KEY"),
}


class FrontierRouter:
    def __init__(self, transport=None, env=None):
        # transport: object with .post(provider, model_id, prompt) -> str
        # env: mapping (defaults to os.environ) — injectable for tests.
        import os

        self.transport = transport
        self.env = env if env is not None else os.environ

    def chat(self, task_type, prompt):
        if task_type not in FRONTIER_MODELS:
            raise UnknownTaskError(f"Unknown task_type: {task_type!r}")
        cfg = FRONTIER_MODELS[task_type]
        if not self.env.get(cfg.key_env):
            raise MissingKeyError(
                f"Missing provider key: {cfg.key_env} is not set. "
                f"No live call was made for task {task_type!r}."
            )
        if self.transport is None:
            raise TransportNotConfigured(
                "No transport injected. FrontierRouter never creates "
                "its own HTTP client. Supply a transport to run a call."
            )
        # Note: model_id is still UNVERIFIED_PASTE_ID. The transport
        # is the caller's responsibility to have confirmed the ID.
        return self.transport.post(cfg.provider, cfg.model_id, prompt)
