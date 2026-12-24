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
import fcntl
import hashlib
import json
import math
import os
import secrets
import tempfile
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

import ed25519_rfc8032 as ed

GATE_ID = "RICHARD_APPROVAL_REQUIRED"
SIGNING_DOMAIN = "rich-gang-os/human-approval/v1"
DEFAULT_TTL_MINUTES = 30


MAX_TTL_MINUTES = 24 * 60
MAX_PARAMS_BYTES = 65_536


def canonical_json(obj) -> bytes:
    # allow_nan=False: NaN/Infinity are not JSON; a params_hash over
    # them would not reproduce in any other implementation.
    return json.dumps(obj, sort_keys=True, separators=(",", ":"),
                      allow_nan=False).encode()


def _validate_params(obj, depth=0):
    """Params must be unambiguous JSON: string keys only (int key 1
    and string key "1" hash identically after json.dumps, so an
    approval could bind to different params than the signer saw),
    finite numbers, bounded depth/size."""
    if depth > 16:
        raise ValueError("params nested too deeply")
    if isinstance(obj, dict):
        for k, v in obj.items():
            if not isinstance(k, str):
                raise ValueError("params keys must be strings")
            _validate_params(v, depth + 1)
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            _validate_params(v, depth + 1)
    elif isinstance(obj, float):
        if not math.isfinite(obj):
            raise ValueError("params numbers must be finite")
    elif obj is None or isinstance(obj, (str, int, bool)):
        pass
    else:
        raise ValueError(f"params value not JSON-safe: {type(obj).__name__}")


def params_hash(action: str, params: dict) -> str:
    if not isinstance(action, str) or not action.strip():
        raise ValueError("action must be a non-empty string")
    if not isinstance(params, dict):
        raise ValueError("params must be an object")
    _validate_params(params)
    blob = canonical_json({"action": action, "params": params})
    if len(blob) > MAX_PARAMS_BYTES:
        raise ValueError("params too large")
    return hashlib.sha256(blob).hexdigest()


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
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    if isinstance(ttl_minutes, bool) or not isinstance(ttl_minutes, int) \
            or not 1 <= ttl_minutes <= MAX_TTL_MINUTES:
        raise ValueError(
            f"ttl_minutes must be 1..{MAX_TTL_MINUTES}; got {ttl_minutes!r}")
    for name, value in (("workflow_id", workflow_id), ("run_id", run_id),
                        ("gate_step", gate_step), ("action", action)):
        if not isinstance(value, str) or not value.strip() \
                or len(value) > 256:
            raise ValueError(f"{name} must be a non-empty string <=256 chars")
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
    at the moment a gate passes — replays verify as DENIED.

    Round-2 hardening: consumption is atomic under an inter-process
    file lock with reload (two processes verifying the same artifact
    concurrently cannot both pass), writes are atomic-replace (a
    crash cannot truncate the registry and resurrect every nonce),
    and entries carry their expiry so expired nonces are pruned
    instead of growing the file forever. Legacy list format
    ([nonce, ...], no expiry known) is still read; those entries
    are kept (never pruned without an expiry)."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self._used = self._load()

    def _load(self) -> dict:
        if not self.path.exists():
            return {}
        try:
            if self.path.stat().st_size > 16_000_000:
                raise ValueError("nonce store file too large")
            data = json.loads(self.path.read_text())
        except ValueError as exc:
            raise ValueError(f"nonce store unreadable: {exc}") from exc
        if isinstance(data, list):  # legacy: [nonce, ...]
            if not all(isinstance(n, str) for n in data):
                raise ValueError("nonce store list must contain strings")
            return {n: None for n in data}
        if isinstance(data, dict):
            if not all(isinstance(k, str)
                       and (v is None or isinstance(v, str))
                       for k, v in data.items()):
                raise ValueError("nonce store must map nonce -> expiry")
            return dict(data)
        raise ValueError("nonce store has unknown format")

    @contextmanager
    def _locked(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        lock_path = self.path.with_suffix(self.path.suffix + ".lock")
        with open(lock_path, "a+") as lock_fh:
            fcntl.flock(lock_fh, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(lock_fh, fcntl.LOCK_UN)

    def _save_locked(self) -> None:
        payload = json.dumps(self._used, sort_keys=True, indent=1)
        fd, tmp = tempfile.mkstemp(
            dir=self.path.parent, prefix=self.path.name + ".", suffix=".tmp")
        try:
            with os.fdopen(fd, "w") as fh:
                fh.write(payload)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, self.path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise

    @staticmethod
    def _prune(used: dict, now: datetime) -> dict:
        kept = {}
        for nonce, expiry in used.items():
            if expiry is None:
                kept[nonce] = None
                continue
            try:
                exp = datetime.fromisoformat(expiry)
            except ValueError:
                kept[nonce] = expiry  # unparseable: keep, fail closed
                continue
            if exp.tzinfo is None or exp > now:
                kept[nonce] = expiry
        return kept

    def is_used(self, nonce: str) -> bool:
        return nonce in self._used

    def consume(self, nonce: str, expires_at: str | None = None) -> bool:
        """Atomically mark nonce used. Returns True if this call
        consumed it, False if it was already used (replay). Reloads
        under the lock so concurrent processes cannot both win."""
        now = datetime.now(timezone.utc)
        with self._locked():
            self._used = self._prune(self._load(), now)
            if nonce in self._used:
                return False
            self._used[nonce] = expires_at
            self._save_locked()
            return True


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
        if expires.tzinfo is None:
            return False, "approval expiry carries no timezone"
        if now.tzinfo is None:
            return False, "verifier clock carries no timezone"
        if now > expires:
            return False, f"approval expired at {artifact['expires_at']}"
        if nonce_store.is_used(artifact["nonce"]):
            return False, "nonce already consumed (single-use violation / replay)"
        sig = base64.b64decode(artifact["signature_b64"], validate=True)
        if not ed.verify(sig, signing_string(request), operator_pk):
            return False, "signature verification failed"
    except Exception as exc:  # noqa: BLE001 — any malformation = denied
        return False, f"malformed artifact: {exc}"
    try:
        consumed = nonce_store.consume(
            artifact["nonce"], expires_at=artifact["expires_at"])
    except Exception as exc:  # noqa: BLE001 — store failure = denied
        return False, f"nonce store unavailable, denying: {exc}"
    if not consumed:
        return False, "nonce already consumed (single-use violation / replay)"
    return True, "signature valid; bound to action+params; nonce consumed"
