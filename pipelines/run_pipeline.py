"""Pipeline runner: executes pipeline.yaml stages for real.

- Stages run sequentially in the declared order, each in its own
  working directory, with output streamed to a per-stage log file.
- Missing prerequisites -> stage reported NOT_READY with the reason
  (never a fake pass, never a silent skip).
- A non-zero exit -> stage FAILED, the run FAILED, and the report
  includes the tail of the failing stage's output. The runner exits 1.
- Every run writes runs/<timestamp>/report.json + report.md and one
  log per stage. Durations are measured with a monotonic clock;
  declared artifacts are SHA-256 hashed into the report.

Usage: python3 run_pipeline.py [--config pipeline.yaml]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
OS_ROOT = HERE.parent


DEFAULT_STAGE_TIMEOUT_S = 3600
MAX_STAGE_TIMEOUT_S = 86_400


def sha256_of(path: Path) -> str:
    # Streamed: artifacts can be large; never load one whole.
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def stage_timeout_s(stage: dict) -> float:
    """Per-stage timeout, validated. A hung stage must fail the run,
    not wedge the pipeline forever."""
    raw = stage.get("timeout_s", DEFAULT_STAGE_TIMEOUT_S)
    if isinstance(raw, bool) or not isinstance(raw, (int, float)) \
            or not 0 < raw <= MAX_STAGE_TIMEOUT_S:
        raise ValueError(
            f"stage {stage.get('id')!r} timeout_s must be "
            f"1..{MAX_STAGE_TIMEOUT_S}; got {raw!r}")
    return float(raw)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=str(HERE / "pipeline.yaml"))
    args = ap.parse_args()

    cfg = yaml.safe_load(Path(args.config).read_text())
    if not isinstance(cfg, dict) or not isinstance(cfg.get("stages"), list) \
            or "pipeline" not in cfg:
        print("pipeline config must be a mapping with 'pipeline' and "
              "'stages' list", file=sys.stderr)
        return 2
    # Microsecond + pid: two runs in the same second must not share
    # (and overwrite) one run directory.
    run_id = (datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
              + f"-{os.getpid()}")
    run_dir = HERE / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=True)

    results = []
    run_failed = False
    print(f"pipeline {cfg['pipeline']} — run {run_id}", flush=True)

    for stage in cfg["stages"]:
        sid = stage["id"]
        entry = {"id": sid, "title": stage["title"], "status": None,
                 "duration_s": None, "exit_code": None, "log": None,
                 "artifacts": {}, "note": None}

        # --- prerequisites: absent means NOT_READY, said out loud ---
        missing = [p for p in stage.get("prereq_paths", [])
                   if not (OS_ROOT / p).exists()]
        if missing:
            entry["status"] = "NOT_READY"
            entry["note"] = f"missing prerequisites: {', '.join(missing)}"
            print(f"[NOT_READY] {sid}: {entry['note']}", flush=True)
            results.append(entry)
            continue

        cwd = OS_ROOT / stage.get("cwd", ".")
        env = dict(os.environ)
        for k, v in stage.get("env", {}).items():
            env[k] = os.path.expandvars(v)
        log_path = run_dir / f"{sid}.log"
        entry["log"] = str(log_path.relative_to(HERE))

        print(f"[ RUNNING ] {sid}: {stage['title']}", flush=True)
        t0 = time.monotonic()
        try:
            timeout_s = stage_timeout_s(stage)
        except ValueError as exc:
            entry["status"] = "FAILED"
            entry["note"] = str(exc)
            run_failed = True
            results.append(entry)
            continue
        timed_out = False
        with log_path.open("w") as log:
            try:
                proc = subprocess.run(stage["cmd"], cwd=cwd, env=env,
                                      stdout=log, stderr=subprocess.STDOUT,
                                      timeout=timeout_s)
                returncode = proc.returncode
            except subprocess.TimeoutExpired:
                timed_out = True
                returncode = None
        entry["duration_s"] = round(time.monotonic() - t0, 2)
        entry["exit_code"] = returncode
        entry["status"] = "PASSED" if returncode == 0 else "FAILED"
        if timed_out:
            entry["note"] = f"stage timed out after {timeout_s:g}s and was killed"

        for rel in stage.get("artifacts", []):
            p = OS_ROOT / rel
            if p.exists():
                entry["artifacts"][rel] = sha256_of(p)

        print(f"[{entry['status']:>9}] {sid} "
              f"({entry['duration_s']}s, exit {proc.returncode})", flush=True)
        if returncode != 0:
            run_failed = True
            tail = log_path.read_text(errors="replace").splitlines()[-25:]
            entry["output_tail"] = tail
            print("---- failing stage output tail ----", flush=True)
            for ln in tail:
                print(ln, flush=True)
            print("-----------------------------------", flush=True)
        results.append(entry)

    summary = {
        "pipeline": cfg["pipeline"], "run_id": run_id,
        "finished_at": datetime.now(timezone.utc).isoformat(),
        "status": "FAILED" if run_failed else "PASSED",
        "stages": results,
    }
    (run_dir / "report.json").write_text(json.dumps(summary, indent=1))

    lines = [f"# Pipeline run {run_id} — {summary['status']}", "",
             f"Pipeline: {cfg['pipeline']}  ", f"Finished: {summary['finished_at']}",
             "", "| Stage | Status | Duration | Exit |", "|---|---|---|---|"]
    for r in results:
        lines.append(f"| {r['id']} | {r['status']} | "
                     f"{r['duration_s'] if r['duration_s'] is not None else '—'}s | "
                     f"{r['exit_code'] if r['exit_code'] is not None else '—'} |")
        if r["note"]:
            lines.append(f"\n*{r['id']} note: {r['note']}*")
        for rel, h in r["artifacts"].items():
            lines.append(f"\n*artifact `{rel}` sha256 `{h}`*")
        if r.get("output_tail"):
            lines += ["", f"**{r['id']} output tail:**", "```",
                      *r["output_tail"], "```"]
    (run_dir / "report.md").write_text("\n".join(lines) + "\n")
    print(f"report: {run_dir / 'report.md'}")
    return 1 if run_failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
