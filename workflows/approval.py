"""Human approval gate — real mechanism, not a placeholder state.

Protocol (gate id: RICHARD_APPROVAL_REQUIRED):

1. A workflow reaches a gate step. The runner builds an APPROVAL
   REQUEST: {workflow_id, run_id, gate_step, action, params,
   params_hash, nonce, issued_at, expires_at}. params_hash is the
   SHA-256 of the canonical JSON of {action, params} — the approval
   binds to the EXACT action and parameters, not to a description.

2. The runner writes the request to state/requests/ and HALTS the run
   in state AWAITING_HUMAN_APPROVAL.

3. A human — out-of-band, holding the operator private key (which the
   runner never possesses; the runner only has the public key) — reviews
   the request and, if they approve, signs it with human_approve.py,
   producing an APPROVAL ARTIFACT: the request fields plus the Ed25519
   signature over the canonical signing string, the signer's key
   fingerprint, and the approval time.

4. The runner verifies an artifact before passing the gate:
     - signature valid under the configured operator public key
     - fingerprint matches that public key
     - action + params_hash match THIS run's gate exactly
     - run_id and nonce match the emitted request
     - now <= expires_at (request expiry)
     - nonce not previously consumed (single-use; consumed nonces are
       recorded in state/used_nonces.json)
   ANY failure -> the run ends DENIED at the gate, with the specific
   reason in the trace. No artifact at all -> DENIED (no approval
   presented). There is no override path in the runner.

Signatures: Ed25519 per RFC 8032 (see ed25519_rfc8032.py, pinned by
the RFC's known-answer vectors in test_approval.py).

Key custody in THIS environment: the demo harness generates a LOCAL
DEMO operator keypair in state/demo_keys/ — a stand-in so the flow
can be exercised end-to-end. It is NOT Richard's key, an approval
signed with it is NOT Richard's approval of anything real, and every
trace that consumes one says so.
"""
from __future__ import annotations

import base64
import hashlib
import json
import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path

import ed25519_rfc8032 as ed

GATE_ID = "RICHARD_APPROVAL_REQUIRED"
SIGNING_DOMAIN = "rich-gang-os/human-approval/v1"
DEFAULT_TTL_MINUTES = 30


def canonical_json(obj) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()


def params_hash(action: str, params: dict) -> str:
    return hashlib.sha256(canonical_json({"action": action, "params": params})).hexdigest()


def key_fingerprint(pk: bytes) -> str:
    return hashlib.sha256(pk).hexdigest()[:16]


def signing_string(request: dict) -> bytes:
    """The exact bytes the operator signs. Binds action, params hash,
    workflow, run, gate step, nonce, and expiry together."""
    payload = {
        "domain": SIGNING_DOMAIN,
        "workflow_id": request["workflow_id"],
        "run_id": request["run_id"],
        "gate_step": request["gate_step"],
        "action": request["action"],
        "params_hash": request["params_hash"],
        "nonce": request["nonce"],
        "expires_at": request["expires_at"],
    }
    return canonical_json(payload)


def build_request(*, workflow_id: str, run_id: str, gate_step: str,
                  action: str, params: dict,
                  ttl_minutes: int = DEFAULT_TTL_MINUTES,
                  now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    return {
        "gate": GATE_ID,
        "workflow_id": workflow_id,
        "run_id": run_id,
        "gate_step": gate_step,
        "action": action,
        "params": params,
        "params_hash": params_hash(action, params),
        "nonce": secrets.token_hex(16),
        "issued_at": now.isoformat(),
        "expires_at": (now + timedelta(minutes=ttl_minutes)).isoformat(),
    }


def sign_request(request: dict, sk: bytes, pk: bytes) -> dict:
    """Human side: produce the approval artifact for a request."""
    sig = ed.sign(signing_string(request), sk, pk)
    return {
        "artifact": "human-approval/v1",
        **request,
        "approved_by_fingerprint": key_fingerprint(pk),
        "approved_at": datetime.now(timezone.utc).isoformat(),
        "signature_b64": base64.b64encode(sig).decode(),
    }


class NonceStore:
    """Single-use nonce registry. A nonce is consumed exactly once,
    at the moment a gate passes — replays verify as DENIED."""

    def __init__(self, path: Path):
        self.path = path
        if path.exists():
            self._used = set(json.loads(path.read_text()))
        else:
            self._used = set()

    def is_used(self, nonce: str) -> bool:
        return nonce in self._used

    def consume(self, nonce: str) -> None:
        self._used.add(nonce)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(sorted(self._used), indent=1))


def verify_artifact(artifact: dict | None, request: dict, operator_pk: bytes,
                    nonce_store: NonceStore,
                    now: datetime | None = None) -> tuple[bool, str]:
    """Runner side: verify a presented artifact against THIS gate's
    request. Returns (passed, reason). Consumes the nonce on success."""
    now = now or datetime.now(timezone.utc)
    if artifact is None:
        return False, "no approval artifact presented"
    try:
        if artifact.get("artifact") != "human-approval/v1":
            return False, "not a human-approval/v1 artifact"
        for field in ("workflow_id", "run_id", "gate_step", "action",
                      "params_hash", "nonce", "expires_at"):
            if artifact.get(field) != request.get(field):
                return False, f"artifact field mismatch: {field}"
        # params_hash must also match the request's own action+params
        # (guards a request that was itself tampered with).
        if artifact["params_hash"] != params_hash(request["action"], request["params"]):
            return False, "params_hash does not match action+params"
        if artifact.get("approved_by_fingerprint") != key_fingerprint(operator_pk):
            return False, "signer fingerprint is not the configured operator key"
        expires = datetime.fromisoformat(artifact["expires_at"])
        if now > expires:
            return False, f"approval expired at {artifact['expires_at']}"
        if nonce_store.is_used(artifact["nonce"]):
            return False, "nonce already consumed (single-use violation / replay)"
        sig = base64.b64decode(artifact["signature_b64"])
        if not ed.verify(sig, signing_string(request), operator_pk):
            return False, "signature verification failed"
    except Exception as exc:  # noqa: BLE001 — any malformation = denied
        return False, f"malformed artifact: {exc}"
    nonce_store.consume(artifact["nonce"])
    return True, "signature valid; bound to action+params; nonce consumed"
