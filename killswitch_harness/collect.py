#!/usr/bin/env python3
"""Combine harness stage results into one evidence bundle.

Inputs: out/vault.log, out/room.log, out/daemon.json (each stage's
own exit code is passed in as stage=pass/fail arguments).
Output: out/evidence.json. This script never writes
killswitch_report.json, and overall_pass is True only if every
stage passed. A passing harness is evidence for a future report;
it is not itself the report.
"""
import json
import sys
import time


def main():
    out_dir = sys.argv[1]
    vault_pass = sys.argv[2] == "pass"
    room_pass = sys.argv[3] == "pass"
    daemon_pass = sys.argv[4] == "pass"
    nats_pass = sys.argv[5] == "pass" if len(sys.argv) > 5 else False
    persistent_pass = sys.argv[6] == "pass" if len(sys.argv) > 6 else False
    daemon = {}
    try:
        with open(f"{out_dir}/daemon.json") as f:
            daemon = json.load(f)
    except Exception as e:
        daemon = {"error": str(e)}
    persistent = {}
    try:
        with open(f"{out_dir}/persistent.json") as f:
            persistent = json.load(f)
    except Exception as e:
        persistent = {"error": str(e)}
    bundle = {
        "exercise": "killswitch_three_tier_local",
        "design": "rich_gang_os/rga_state/KILLSWITCH_EXERCISE_DESIGN.md",
        "generated_at_ms": int(time.time() * 1000),
        "scope": "local-only: Foundry EVM + Room in-memory transport + localhost rga_state; no real funds, no deployed contract, no live provider",
        "stages": {
            "vault_tier1_tier2": {
                "pass": vault_pass,
                "command": "forge test --match-contract KillswitchExerciseTest",
                "log": "out/vault.log",
                "tests": "4 (baseline, tier1 pause, tier2 sticky halt/trap/lift, tier2 expiry)",
            },
            "room_tier3": {
                "pass": room_pass,
                "command": "cargo test --test killswitch_exercise",
                "log": "out/room.log",
                "tests": "3 (halt+lift, no-executor/refused, expired lift)",
            },
            "daemon_tier3": {
                "pass": daemon_pass,
                "detail": daemon,
                "log": "out/daemon.log",
            },
            "room_nats_tier3": {
                "pass": nats_pass,
                "command": "cargo test --test jetstream_integration",
                "log": "out/nats.log",
                "tests": "1 (live Room over real nats-server JetStream, halt + shadow read back; a SKIP is a fail, not a pass)",
            },
            "persistent_halt_tier3": {
                "pass": persistent_pass,
                "detail": persistent,
                "log": "out/persistent.log",
                "tests": "anvil vault halted by agent key, still halted and still blocking sweeps after rga_state SIGTERM + restart",
            },
        },
        "overall_pass": vault_pass and room_pass and daemon_pass and nats_pass and persistent_pass,
        "killswitch_report_written": False,
        "auto_clear": False,
        "temperature_c": None,
        "notes": (
            "Room in-memory stage uses a transport test double; the NATS "
            "stage runs the live JetStream test in the same harness run. "
            "Vault stage uses MockERC20 on a local Foundry EVM; the "
            "persistent stage uses anvil test accounts only. Daemon stages "
            "use temporary state dirs, not a production state dir."
        ),
    }
    with open(f"{out_dir}/evidence.json", "w") as f:
        json.dump(bundle, f, indent=2, sort_keys=True)
    print(json.dumps(bundle, indent=2, sort_keys=True))
    return 0 if bundle["overall_pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
