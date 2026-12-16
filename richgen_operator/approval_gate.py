"""Approval gate for the RichGen operator agent.

The operator agent REQUESTS; it never approves. This module reuses
the existing human-approval mechanism in ../workflows/approval.py
(Ed25519, RFC 8032) — it does NOT reimplement any cryptography and
it deliberately does NOT expose signing. There is no signing key in
this module, no signing function wrapped, and no path by which the
agent can sign an approval for itself.

Two modes exist, and only one is reachable today:

- "paper" (default, and the only mode constructible right now):
  the program is not deployed and not audited, so EVERY action that
  would move real value is refused with a named reason, before any
  approval is even considered. A paper-mode refusal is not a denial
  of a specific approval — there is no live system to approve
  against.

- "live": NOT constructible today. Building an ApprovalGate with
  mode="live" raises RuntimeError, because live operation requires
  a deployed + audited program, a real operator key, and Richard's
  explicit per-deployment approval — none of which exist. When
  those gates are one day satisfied, the live path verifies a
  presented artifact through approval.verify_artifact (signature
  under the configured operator key, bound to this exact action
  + params, single-use nonce, unexpired) and executes only on a
  pass. Until then, verification is testable on its own via
  verify_presented_approval(), which is a pure check that moves
  nothing.
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

# Reuse the existing approval mechanism; do not reimplement crypto.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "workflows"))

from approval import (  # noqa: E402
    GATE_ID,
    NonceStore,
    build_request,
    verify_artifact,
)

WORKFLOW_ID = "richgen-operator"

PAPER_REFUSAL = (
    "paper_mode: no live program is deployed and audited, so no "
    "action that would move real value can execute; draft an "
    "approval request for Richard instead"
)
LIVE_UNAVAILABLE = (
    "live_mode_unavailable: live operation requires a deployed and "
    "audited program, a real operator key, and Richard's explicit "
    "approval for that exact build — none of which exist yet"
)


class ApprovalGate:
    """Gate between the operator agent and any real-value action."""

    def __init__(self, mode: str = "paper", operator_pk: bytes | None = None,
                 nonce_store_path: Path | str | None = None):
        if mode not in ("paper", "live"):
            raise ValueError(f"unknown approval mode: {mode!r}")
        if mode == "live":
            # Deliberate: live mode cannot be constructed until the
            # deployment + audit gates are satisfied. See module docs.
            raise RuntimeError(LIVE_UNAVAILABLE)
        self.mode = mode
        self.operator_pk = operator_pk
        self.nonce_store_path = (
            Path(nonce_store_path) if nonce_store_path is not None else None)

    def draft_request(self, *, action: str, params: dict,
                      run_id: str, gate_step: str = "richgen_operator",
                      ttl_minutes: int = 30) -> dict:
        """Draft an approval REQUEST for Richard to sign out-of-band.
        Drafting is not approving: the request binds action + params
        by hash and is worthless until he signs it with the operator
        key this agent never holds."""
        return build_request(
            workflow_id=WORKFLOW_ID, run_id=run_id, gate_step=gate_step,
            action=action, params=params, ttl_minutes=ttl_minutes)

    def verify_presented_approval(self, artifact: dict | None,
                                  request: dict,
                                  nonce_store: NonceStore) -> tuple[bool, str]:
        """Pure verification of a presented artifact against a
        request, using the operator's configured public key. Moves
        nothing. Returns (passed, reason)."""
        if self.operator_pk is None:
            return False, "no operator public key configured"
        return verify_artifact(artifact, request, self.operator_pk,
                               nonce_store)

    def attempt_value_action(self, *, action: str, params: dict,
                             artifact: dict | None = None,
                             request: dict | None = None,
                             nonce_store: NonceStore | None = None
                             ) -> tuple[bool, str]:
        """Attempt an action that would move real value.

        In paper mode this ALWAYS returns (False, PAPER_REFUSAL) —
        even with a valid artifact — because there is no live system
        for the approval to authorize. The refusal happens before
        any verification is consulted.
        """
        if self.mode == "paper":
            return False, PAPER_REFUSAL
        # Unreachable today: the constructor refuses mode="live".
        # Kept so the live path is visible and testable in intent:
        # a live action executes only on a verified artifact.
        if artifact is None or request is None or nonce_store is None:
            return False, "no approval artifact presented"
        return self.verify_presented_approval(artifact, request, nonce_store)


__all__ = [
    "GATE_ID",
    "WORKFLOW_ID",
    "PAPER_REFUSAL",
    "LIVE_UNAVAILABLE",
    "ApprovalGate",
    "NonceStore",
]
