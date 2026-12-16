# Guardrails harness — local only

Runs the 12 guardrails defined in `GUARDRAILS.md` against the
Rich Gang OS tree's existing test suites, evaluates them from
their logs, and writes `out/evidence.json`. `run.sh` never
writes `guardrails_report.json`; that is the separate,
explicit `write_report.py` step, which refuses unless all
12 pass.

## Run

```bash
bash rich_gang_os/guardrails_harness/run.sh
```

Outputs in `guardrails_harness/out/`:

- `room_approval.log`, `room_core.log` — Room cargo tests
- `vault.log` — Foundry tests (local EVM)
- `workflows.log`, `voice.log` — Python unittests
- `rga_state.log` — rga_state cargo tests
- `static.log` / `static.json` — G10 local-only config checks
- `evidence.json` — per-guardrail pass/fail, passed/total

## Writing the report (separate, explicit step)

```bash
python3 rich_gang_os/guardrails_harness/write_report.py \
  rich_gang_os/guardrails_harness/out/evidence.json \
  rich_gang_os/rga_state/state
# Serve it (state dir already holds killswitch_report.json):
cd rich_gang_os/rga_state
RGA_STATE_DIR=./state RGA_PORT=8787 cargo run
```

With both reports present, `/api/state` should show
guardrails VERIFIED, killswitch VERIFIED, and TRAIGA
VERIFIED. If either report is absent or failing, TRAIGA
must show NOT_VERIFIED — that is the daemon's rule, and
this harness does not override it.

## Limits (read before quoting any result)

- System-controls evidence only. NOT a legal compliance
  certification, NOT legal advice, NOT a professional audit.
- TRAIGA is intent-based; no test here observes intent.
- Sections 552.053/552.054 are government-only and are
  recorded as not-applicable-as-built, not as code tests.
- The pasted 47/47 fixture is discarded. The count here is
  12 control groups, each backed by named tests. Do not
  quote 47 again.
- Voice live stages are code-complete-not-run (keys missing);
  G09 tests the explicit-failure mode, not a live call.
