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


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    h.update(path.read_bytes())
    return h.hexdigest()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=str(HERE / "pipeline.yaml"))
    args = ap.parse_args()

    cfg = yaml.safe_load(Path(args.config).read_text())
    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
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
        with log_path.open("w") as log:
            proc = subprocess.run(stage["cmd"], cwd=cwd, env=env,
                                  stdout=log, stderr=subprocess.STDOUT)
        entry["duration_s"] = round(time.monotonic() - t0, 2)
        entry["exit_code"] = proc.returncode
        entry["status"] = "PASSED" if proc.returncode == 0 else "FAILED"

        for rel in stage.get("artifacts", []):
            p = OS_ROOT / rel
            if p.exists():
                entry["artifacts"][rel] = sha256_of(p)

        print(f"[{entry['status']:>9}] {sid} "
              f"({entry['duration_s']}s, exit {proc.returncode})", flush=True)
        if proc.returncode != 0:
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
