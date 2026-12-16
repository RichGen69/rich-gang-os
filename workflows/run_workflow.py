"""Workflow runner with a REAL human-approval gate.

Executes YAML workflow definitions step by step, writing a live JSON
trace (traces/<workflow>/<run_id>.json) after every step.

Step types:
  impl         a function in steps_impl.py
  gate         the human-approval gate (approval.py). Consumes
               ctx['pending_gate'] = {action, params} set by a prior
               step. Emits an approval request, HALTS the run in
               AWAITING_HUMAN_APPROVAL (exit code 3). A later
               `--resume RUN_ID --artifact FILE` invocation verifies
               the artifact and continues; `--resume RUN_ID` with no
               artifact records DENIED and ends the run.
  (any step)   returning GATED / REJECTED / NOT_READY / FAILED ends
               the run with that status — designed exits, not errors.

The runner holds ONLY the operator public key. It cannot sign, and
therefore cannot pass its own gate.

Usage:
    python3 run_workflow.py defs/arbitrage_execution.yaml
    python3 run_workflow.py defs/arbitrage_execution.yaml --resume <run_id> \
        --artifact state/artifacts/<...>.json
    python3 run_workflow.py defs/arbitrage_execution.yaml --resume <run_id>
        (no artifact -> DENIED at the gate, recorded in the trace)
"""
from __future__ import annotations

import argparse
import importlib
import json
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import approval as appr  # noqa: E402
import ed25519_rfc8032 as ed  # noqa: E402

STATE = HERE / "state"
TRACES = HERE / "traces"
EXIT_AWAITING = 3


def _now() -> datetime:
    return datetime.now(timezone.utc)


class Runner:
    def __init__(self, defn: dict, run_id: str, operator_pk: bytes,
                 custody_label: str):
        self.defn = defn
        self.wf_id = defn["id"]
        self.run_id = run_id
        self.operator_pk = operator_pk
        self.custody = custody_label
        self.trace_path = TRACES / self.wf_id / f"{run_id}.json"
        self.trace_path.parent.mkdir(parents=True, exist_ok=True)
        self.ctx: dict = {"run_id": run_id}
        self.entries: list[dict] = []
        self.status = "RUNNING"
        self.next_step = 0
        self.pending_request: dict | None = None

    # ------------------------------------------------------------ tracing
    def _emit(self, step_id, stype, status, detail, started, duration):
        entry = {
            "step": step_id, "type": stype, "status": status,
            "detail": detail,
            "started_at": started.isoformat(),
            "duration_s": round(duration, 3),
        }
        self.entries.append(entry)
        print(f"[{status:>9}] {step_id}: {detail}", flush=True)
        self._save()

    def _save(self):
        doc = {
            "workflow": self.wf_id, "run_id": self.run_id,
            "status": self.status,
            "operator_key_fingerprint": appr.key_fingerprint(self.operator_pk),
            "operator_key_custody": self.custody,
            "updated_at": _now().isoformat(),
            "entries": self.entries,
            "pending_request": self.pending_request,
            "next_step": self.next_step,
            "ctx_public": {k: v for k, v in self.ctx.items()
                           if not k.startswith("_") and k != "raw_quotes"
                           and k != "all_routes"},
        }
        self.trace_path.write_text(json.dumps(doc, indent=1, default=str))

    # -------------------------------------------------------------- steps
    def run(self) -> int:
        steps = self.defn["steps"]
        while self.next_step < len(steps):
            step = steps[self.next_step]
            started = _now()
            t0 = time.time()
            if step["type"] == "impl":
                status, detail = self._run_impl(step)
            elif step["type"] == "gate":
                status, detail = self._run_gate(step)
                if status == "AWAITING_HUMAN_APPROVAL":
                    self._emit(step["id"], "gate", status, detail,
                               started, time.time() - t0)
                    self.status = "AWAITING_HUMAN_APPROVAL"
                    self._save()
                    return EXIT_AWAITING
            else:
                status, detail = "FAILED", f"unknown step type {step['type']}"
            self._emit(step["id"], step["type"], status, detail,
                       started, time.time() - t0)
            self.next_step += 1
            if status in ("FAILED", "GATED", "REJECTED", "NOT_READY", "DENIED"):
                self.status = status
                self._save()
                return 0
        self.status = "COMPLETED"
        self._save()
        return 0

    def _run_impl(self, step) -> tuple[str, str]:
        impl = importlib.import_module("steps_impl")
        fn = getattr(impl, step["fn"])
        try:
            return fn(self.ctx, step.get("config", {}))
        except Exception as exc:  # noqa: BLE001 — failures are data here
            return "FAILED", f"{type(exc).__name__}: {exc}"

    def _run_gate(self, step) -> tuple[str, str]:
        pending = self.ctx.get("pending_gate")
        if not pending:
            return "FAILED", "gate reached with no pending action (def error)"
        request = appr.build_request(
            workflow_id=self.wf_id, run_id=self.run_id,
            gate_step=step["id"], action=pending["action"],
            params=pending["params"],
            ttl_minutes=step.get("ttl_minutes", appr.DEFAULT_TTL_MINUTES))
        req_dir = STATE / "requests"
        req_dir.mkdir(parents=True, exist_ok=True)
        req_path = req_dir / f"{self.run_id}__{step['id']}.json"
        req_path.write_text(json.dumps(request, indent=2))
        self.pending_request = {**request, "request_file": str(req_path)}
        return ("AWAITING_HUMAN_APPROVAL",
                f"gate {appr.GATE_ID}: approval request emitted to "
                f"{req_path.name} (action={pending['action']}, "
                f"params_hash={request['params_hash'][:12]}…, "
                f"expires {request['expires_at']}). Run HALTED — only a "
                f"signed approval artifact from the operator key can pass.")

    # ------------------------------------------------------------- resume
    def resume(self, artifact_path: str | None) -> int:
        steps = self.defn["steps"]
        gate_step = steps[self.next_step]
        assert gate_step["type"] == "gate", "resume target is not a gate step"
        request = {k: v for k, v in self.pending_request.items()
                   if k != "request_file"}
        artifact = None
        if artifact_path:
            artifact = json.loads(Path(artifact_path).read_text())
        store = appr.NonceStore(STATE / "used_nonces.json")
        passed, reason = appr.verify_artifact(artifact, request,
                                              self.operator_pk, store)
        started = _now()
        if not passed:
            self._emit(gate_step["id"], "gate", "DENIED",
                       f"gate {appr.GATE_ID}: DENIED — {reason}",
                       started, 0.0)
            self.status = "DENIED"
            self.pending_request = None
            self._save()
            return 0
        self.ctx["approval_fingerprint"] = artifact["approved_by_fingerprint"]
        self.ctx["approval_custody"] = self.custody
        self._emit(gate_step["id"], "gate", "APPROVED",
                   f"gate {appr.GATE_ID}: PASSED — {reason}. "
                   f"Approved by key {artifact['approved_by_fingerprint']} "
                   f"({self.custody}).",
                   started, 0.0)
        self.pending_request = None
        self.next_step += 1
        return self.run()


def load_operator_key() -> tuple[bytes, str]:
    """The runner's configured operator public key. In this sandbox the
    only operator key is the LOCAL DEMO key (state/demo_keys) — the
    custody label travels into every trace so an approval can never be
    mistaken for the real operator's."""
    demo_pk = STATE / "demo_keys" / "operator_pubkey.hex"
    if demo_pk.exists():
        return (bytes.fromhex(demo_pk.read_text().strip()),
                "LOCAL DEMO OPERATOR KEY (sandbox stand-in — NOT the "
                "real operator's key or approval)")
    raise SystemExit("no operator public key configured "
                     "(expected state/demo_keys/operator_pubkey.hex)")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("definition")
    ap.add_argument("--resume", metavar="RUN_ID")
    ap.add_argument("--artifact")
    ap.add_argument("--run-id")
    args = ap.parse_args()

    defn = yaml.safe_load(Path(args.definition).read_text())
    pk, custody = load_operator_key()

    if args.resume:
        trace_path = TRACES / defn["id"] / f"{args.resume}.json"
        if not trace_path.exists():
            raise SystemExit(f"no such run: {args.resume}")
        saved = json.loads(trace_path.read_text())
        if saved["status"] != "AWAITING_HUMAN_APPROVAL":
            raise SystemExit(f"run {args.resume} is not awaiting approval "
                             f"(status: {saved['status']})")
        r = Runner(defn, args.resume, pk, custody)
        r.entries = saved["entries"]
        r.next_step = saved["next_step"]
        r.pending_request = saved["pending_request"]
        r.ctx = {"run_id": args.resume, **saved.get("ctx_public", {})}
        # internal ctx keys (anvil pid etc.) are not persisted; steps
        # that need them re-derive or the def orders gates accordingly.
        return r.resume(args.artifact)

    run_id = args.run_id or f"run-{uuid.uuid4().hex[:8]}"
    r = Runner(defn, run_id, pk, custody)
    print(f"workflow {defn['id']} run {run_id}")
    print(f"operator key: {appr.key_fingerprint(pk)} ({custody})")
    return r.run()


if __name__ == "__main__":
    raise SystemExit(main())
