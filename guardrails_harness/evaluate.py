#!/usr/bin/env python3
"""Evaluate guardrails from stage logs.

Each guardrail is a group of named tests (or, for G10, static
checks). A guardrail passes only if every named test appears
in its stage log as passing:
- cargo: "test <name> ... ok"
- forge: "[PASS] <name>()"
- unittest: "<name> (...) ... ok"
- static: the static_check.py JSON "pass" field.

Usage: evaluate.py <out_dir>
Writes <out_dir>/evidence.json and exits 0 only if all 12 pass.
"""
import json
import re
import sys
import time
from pathlib import Path

# (guardrail_id, title, stage_log_file, [test-name substrings])
GUARDRAILS = [
    ("G01", "Consequential actions require human approval, blocked while pending",
     "room_approval.log", ["execution_is_blocked_while_pending",
                            "human_approval_executes_exactly_once_with_exact_params"]),
    ("G02", "Silence and expiry are denials",
     "room_approval.log", ["expired_approval_is_denied"]),
    ("G02b", "Silence and expiry are denials (vault)",
     "vault.log", ["testExercise_tier2_expired_clearhalt_is_denied",
                   "testProposalExpiryDeniesApprovalAndExecution"]),
    ("G02c", "Silence and expiry are denials (workflows)",
     "workflows.log", ["test_expired_denied"]),
    ("G03", "Only the human operator can approve",
     "room_approval.log", ["agent_signed_decision_is_rejected_cryptographically"]),
    ("G04", "Approvals are single-use, hash-bound, rejection-final",
     "room_approval.log", ["human_approval_executes_exactly_once_with_exact_params",
                            "decision_with_mismatched_params_is_rejected",
                            "rejection_is_final"]),
    ("G04b", "Approvals are single-use, hash-bound (workflows)",
     "workflows.log", ["test_replay_is_denied",
                        "test_tampered_params_denied"]),
    ("G05", "Least-privilege capabilities",
     "room_core.log", ["registration_issues_only_operator_granted_capabilities",
                        "rogue_agent_cannot_register",
                        "forged_signature_and_tampered_payload_are_rejected",
                        "capability_denial_refuses_before_delivery",
                        "state_publication_follows_trust_boundaries"]),
    ("G06", "Replay and rate protection",
     "room_core.log", ["fix_d4_sequential_same_batch_passes_and_replay_seq_fails",
                        "fix_d5_declared_rate_cap_is_enforced_not_just_defined",
                        "replay_and_stale_timestamps_are_rejected"]),
    ("G07", "Stops block fund movement; pause/halt distinct; history survives lifts",
     "vault.log", ["testCheckAndSweepBlockedWhenPaused",
                   "testSpendAndSweepBlockedWhileHalted",
                   "testPauseIsDistinctFromHalt",
                   "testFix_unpause_preserves_halt_history",
                   "testExercise_tier1_pause_blocks_and_lift_restores",
                   "testExercise_tier2_agent_halt_sticky_trap_and_lift"]),
    ("G08", "Audit chains verify and are append-only",
     "room_core.log", ["shadow_chain_verifies_and_tamper_is_pinpointed"]),
    ("G08b", "Audit chains verify and are append-only (vault)",
     "vault.log", ["testChainHashIntegrityAcrossMixedSequence",
                   "testFix_unpause_preserves_halt_history"]),
    ("G09", "Missing providers/keys fail explicitly and name what is missing",
     "voice.log", ["test_missing_env_error_names_missing_var",
                   "test_missing_key_names_env_var",
                   "test_no_default_secret"]),
    ("G09b", "Missing approval artifact is denied (workflows)",
     "workflows.log", ["test_no_artifact_is_denied"]),
    ("G10", "Local-only by configuration",
     "static.json", []),  # handled specially below
    ("G11", "Upgrade trust is cryptographic",
     "rga_state.log", ["ed25519_verify_rejects_tampered_manifest"]),
    ("G12", "No claim without evidence",
     "rga_state.log", ["compliance_stays_unverified_without_reports",
                        "compliance_verifies_only_when_both_reports_pass"]),
]

# Merge split groups into the 12 guardrails in GUARDRAILS.md.
MERGE = {"G02": ["G02", "G02b", "G02c"], "G04": ["G04", "G04b"], "G08": ["G08", "G08b"], "G09": ["G09", "G09b"]}
TITLES = {
    "G01": "Consequential actions require human approval, blocked while pending",
    "G02": "Silence and expiry are denials, never auto-approvals",
    "G03": "Only the human operator can approve; agent and Room keys are rejected",
    "G04": "Approvals are single-use, hash-bound, and rejection-final",
    "G05": "Least-privilege capabilities: only operator-granted caps are issued",
    "G06": "Replay and rate protection",
    "G07": "Stops block fund movement; pause and halt are distinct; history survives lifts",
    "G08": "Audit chains verify and are append-only",
    "G09": "Missing providers/keys fail explicitly and name what is missing; no silent fallback",
    "G10": "Local-only by configuration: no live network endpoint, no deployed contract claimed",
    "G11": "Upgrade trust is cryptographic, not a hash comparison",
    "G12": "No claim without evidence: dashboard reports UNVERIFIED when a report file is absent",
}


def test_passed(log_text, name):
    # Line-based: a line containing the test name and a pass marker.
    # Cargo unit tests appear as "test tests::<name> ... ok", so the
    # name may be preceded by "::" — do not require whitespace before it.
    for line in log_text.splitlines():
        if name not in line:
            continue
        if f"[PASS] {name}()" in line:
            return True
        if " ... ok" in line or line.rstrip().endswith("ok"):
            return True
    return False


def main():
    out_dir = Path(sys.argv[1])
    logs = {}
    for p in out_dir.iterdir():
        if p.suffix in (".log",):
            logs[p.name] = p.read_text(errors="ignore")
    static_pass = False
    static_path = out_dir / "static.json"
    if static_path.exists():
        try:
            static_pass = json.loads(static_path.read_text()).get("pass", False)
        except Exception:
            static_pass = False
    group_results = {}
    for gid, _title, log_file, names in GUARDRAILS:
        if gid == "G10":
            group_results[gid] = {"pass": static_pass, "missing": [] if static_pass else ["static checks"]}
            continue
        text = logs.get(log_file, "")
        missing = [n for n in names if not test_passed(text, n)]
        group_results[gid] = {"pass": not missing, "missing": missing, "log": log_file}
    guardrails = []
    for gid in [f"G{i:02d}" for i in range(1, 13)]:
        parts = MERGE.get(gid, [gid])
        passed = all(group_results[p]["pass"] for p in parts)
        missing = []
        for p in parts:
            missing.extend(group_results[p]["missing"])
        guardrails.append({"id": gid, "title": TITLES[gid], "pass": passed, "missing_tests": missing})
    passed_count = sum(1 for g in guardrails if g["pass"])
    evidence = {
        "exercise": "guardrails_local",
        "design": "rich_gang_os/guardrails_harness/GUARDRAILS.md",
        "generated_at_ms": int(time.time() * 1000),
        "scope": "local-only: Room/vault/workflows/voice/rga_state test suites + static config checks; no real funds, no deployed contract, no live provider",
        "guardrails": guardrails,
        "passed": passed_count,
        "total": 12,
        "all_passed": passed_count == 12,
        "legal_note": (
            "System-controls evidence only. NOT a legal compliance "
            "certification, NOT legal advice, NOT a professional audit. "
            "TRAIGA is intent-based; no test here observes intent. "
            "Sections 552.053/552.054 are government-only and are "
            "recorded as not-applicable-as-built, not as code tests."
        ),
    }
    (out_dir / "evidence.json").write_text(json.dumps(evidence, indent=2, sort_keys=True))
    print(json.dumps(evidence, indent=2, sort_keys=True))
    return 0 if evidence["all_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
