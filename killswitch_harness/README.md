# Killswitch exercise harness — local only

Runs the exercise designed in
`../rga_state/KILLSWITCH_EXERCISE_DESIGN.md` and collects an
evidence bundle. `run.sh` itself does **not** write
`killswitch_report.json` and does not claim TRAIGA verified.
A passing bundle is the evidence a report is written from,
by the separate, explicit `write_report.py` step below.

## Run

```bash
bash rich_gang_os/killswitch_harness/run.sh
```

Outputs in `killswitch_harness/out/`:

- `vault.log` — Foundry output
- `room.log` — cargo output
- `daemon.log` / `daemon.json` — rga_state SIGTERM/restart checks
- `nats.log` — Room over real NATS JetStream
- `persistent.log` / `persistent.json` — anvil vault halt
  surviving a daemon restart
- `evidence.json` — combined bundle, `overall_pass` true only
  if every stage passed

## Stages

1. **Vault, Tier 1 + Tier 2** — `vault/test/KillswitchExercise.t.sol`,
   `forge test --match-contract KillswitchExerciseTest`, 4 tests:
   baseline sweep succeeds; pause blocks and approved Unpause
   restores; agent-imposed sticky halt, the pause-cleared trap,
   illegal lifts, approved ClearHalt with history preserved;
   expired ClearHalt denied. Mock USDC, local Foundry EVM only.
2. **Room, Tier 3** — `room/tests/killswitch_exercise.rs`,
   `cargo test --test killswitch_exercise`, 3 tests: halt request
   (no-capability refused, aquarius → danny executes, shadow
   `halt.request` + `halt.executed` verified) + `halt_lift`
   approval (agent-signed and Room-key decisions rejected,
   operator test key approves once, replay consumed); no-executor
   and refused-executor cases produce no `halt.executed`;
   expired lift denied. Transport is the in-memory test double;
   production NATS delivery is covered separately by
   `jetstream_integration.rs` and is not re-proven here.
3. **Daemon, Tier 3** — `daemon_check.py` (stdlib only): starts
   the real rga_state binary on localhost with a temporary
   state dir, verifies `/api/state` and a fresh heartbeat →
   ACTIVE, sends SIGTERM, verifies the API stops responding,
   restarts manually, verifies serving again and killswitch
   still UNVERIFIED (a restart is not a lift, and no report
   file is created by this stage).
4. **Room over real NATS, Tier 3** — `cargo test --test
   jetstream_integration`: live Room over the vendored
   nats-server with JetStream, halt executes and the shadow
   log reads back out of the `ROOM_EVENTS` stream. A SKIP
   (binary missing) is treated as a failure by `run.sh`,
   not a pass.
5. **Persistent halt, Tier 3** — `persistent_halt_check.py`:
   deploys MockERC20 + vault to a local anvil node (anvil
   test accounts only), halts the vault with the agent test
   key, stops and restarts rga_state, then re-reads the
   vault: still halted, sweeps still revert. This closes the
   gap Foundry unit tests cannot close (they are ephemeral).

## Writing the report (separate, explicit step)

```bash
python3 rich_gang_os/killswitch_harness/write_report.py \
  rich_gang_os/killswitch_harness/out/evidence.json \
  rich_gang_os/rga_state/state
# Serve it:
cd rich_gang_os/rga_state
RGA_STATE_DIR=./state RGA_PORT=8787 cargo run
```

`write_report.py` refuses unless `evidence.json` has
`overall_pass` true and every stage passed, and refuses to
overwrite an existing report without `--force`.

## Execution record

2026-11-01: all five stages passed
(vault 4/4, Room in-memory 3/3, daemon pass, NATS 1/1,
persistent pass). Report written to
`rga_state/state/killswitch_report.json` from that evidence.
Verified live: `/api/state` shows killswitch VERIFIED and
TRAIGA NOT_VERIFIED (guardrails still UNVERIFIED — see below).

## Honest limits

- Vault and Room use test keys / test addresses only.
- No temperature, latency, or auto-clear claim is made
  anywhere in this harness. `temperature_c` is null and
  `auto_clear` is false in every bundle by construction.
- **Guardrails are still UNVERIFIED.** This harness proves
  the killswitch half only. TRAIGA stays NOT_VERIFIED until
  a real `guardrails_report.json` exists from real guardrails
  tests — that report must not be fabricated from the
  pasted 47/47 fixture.
