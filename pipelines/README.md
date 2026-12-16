# Execution Pipelines

`pipeline.yaml` declares the OS tree's pipeline as machine-readable
stages; `run_pipeline.py` executes them **in order, for real** —
streaming each stage's output to `runs/<run_id>/<stage>.log`,
measuring durations, and writing `runs/<run_id>/report.json` +
`report.md` with per-stage status, exit codes, and SHA-256 hashes of
declared artifacts.

Rules the runner enforces:

- A stage whose prerequisites are absent is reported **NOT_READY**
  with the missing paths named — never faked as a pass, never
  silently skipped.
- A stage that exits non-zero **fails the run loudly**: the report
  embeds the tail of its output and the runner exits 1.
- Artifact hashes in the report are of the files the stage actually
  produced in that run.

Stages: expansion contracts (forge build+test) → vault (forge test)
→ Room (cargo test) → Room live demo (local nats-server) → voice
(unittest) → D8 date-parser tests → workflow approval-gate tests →
arbitrage smoke (one live public-data cycle, PAPER).

    python3 run_pipeline.py            # full run; report in runs/<id>/
