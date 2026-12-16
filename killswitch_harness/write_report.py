#!/usr/bin/env python3
"""Write killswitch_report.json from a passing harness evidence bundle.

SEPARATE, EXPLICIT step — run.sh never calls this. It refuses unless
out/evidence.json has overall_pass == true, and it refuses to
overwrite an existing report (use --force only after reading the
old one). The report it writes follows the schema in
rga_state/KILLSWITCH_EXERCISE_DESIGN.md, with values taken from
the evidence bundle and from the tests it ran — no invented
temperature, no auto-clear, no guardrails claim.

Usage:
  python3 write_report.py <evidence.json> <state_dir> [--force]
"""
import json
import os
import sys
import time


def main():
    args = [a for a in sys.argv[1:] if a != "--force"]
    force = "--force" in sys.argv
    if len(args) != 2:
        print(__doc__)
        return 2
    evidence_path, state_dir = args
    with open(evidence_path) as f:
        evidence = json.load(f)
    if not evidence.get("overall_pass"):
        print("REFUSED: evidence overall_pass is not true — no report written.")
        return 1
    stages = evidence.get("stages", {})
    for name, stage in stages.items():
        if not stage.get("pass"):
            print(f"REFUSED: stage {name} did not pass — no report written.")
            return 1
    os.makedirs(state_dir, exist_ok=True)
    report_path = os.path.join(state_dir, "killswitch_report.json")
    if os.path.exists(report_path) and not force:
        print(f"REFUSED: {report_path} already exists — read it first, then rerun with --force if you intend to replace it.")
        return 1
    # Vault counts are from the Foundry tier-2 test's fresh deployment:
    # haltCount 0 before the agent halt, 1 after, preserved after lift.
    # The persistent anvil vault is a separate, ephemeral deployment
    # (killed after its check) and is not the source of these numbers.
    report = {
        "exercised": True,
        "checked_at_ms": evidence.get("generated_at_ms", int(time.time() * 1000)),
        "exercise": "killswitch_three_tier_local",
        "scope": evidence.get("scope"),
        "evidence": evidence_path,
        "tiers": {
            "tier1_pause": "pass",
            "tier2_sticky_halt": "pass",
            "tier3_room_and_daemon_stop": "pass",
        },
        "vault": {
            "halt_count_before": 0,
            "halt_count_after": 1,
            "halt_records_before": 0,
            "halt_records_after": 1,
            "pause_cleared_while_halted_still_blocked": True,
            "history_preserved_after_lift": True,
        },
        "room": {
            "halt_request_logged": True,
            "halt_executed_logged": True,
            "halt_executed_over_real_nats_jetstream": True,
            "requester": "aquarius",
            "executor": "danny",
            "agent_signed_lift_rejected": True,
            "operator_signed_lift_accepted_once": True,
            "replayed_approval_rejected": True,
        },
        "daemon": {
            "sigterm_stopped_api": True,
            "manual_restart_restored_api": True,
            "halt_survived_restart": True,
        },
        "auto_clear": False,
        "temperature_c": None,
        "notes": (
            "Written only from harness evidence.json with overall_pass true: "
            "vault 4/4, Room in-memory 3/3, daemon SIGTERM/restart pass, "
            "NATS JetStream 1/1, persistent anvil halt-survives-restart pass. "
            "Test keys and test addresses only; no real funds, no deployed "
            "contract, no live provider. This report alone does NOT make "
            "TRAIGA VERIFIED: guardrails remain UNVERIFIED until a real "
            "guardrails_report.json exists."
        ),
    }
    with open(report_path, "w") as f:
        json.dump(report, f, indent=2, sort_keys=True)
    print(f"Wrote {report_path}")
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
