#!/usr/bin/env python3
"""Write guardrails_report.json from a passing guardrails evidence bundle.

SEPARATE, EXPLICIT step — run.sh never calls this. It refuses
unless out/evidence.json has all_passed == true (12/12), and it
refuses to overwrite an existing report without --force.

The report follows the daemon's reader format:
{"all_passed": true, "passed": 12, "total": 12, "checked_at_ms": <evidence time>}
plus a "guardrails" detail list and a legal note. The daemon's
claim title will render as "12/12 guardrails passing against
TRAIGA §552.052–.057" — that title is the daemon's, and this
report's notes state explicitly that it is system-controls
evidence, NOT a legal compliance certification.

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
    if not evidence.get("all_passed") or evidence.get("passed") != evidence.get("total"):
        print("REFUSED: evidence does not show all guardrails passed — no report written.")
        print(json.dumps({k: evidence.get(k) for k in ("passed", "total", "all_passed")}, indent=2))
        for g in evidence.get("guardrails", []):
            if not g.get("pass"):
                print(f"  failed: {g['id']} {g['title']} missing={g.get('missing_tests')}")
        return 1
    os.makedirs(state_dir, exist_ok=True)
    report_path = os.path.join(state_dir, "guardrails_report.json")
    if os.path.exists(report_path) and not force:
        print(f"REFUSED: {report_path} already exists — read it first, then rerun with --force if you intend to replace it.")
        return 1
    report = {
        "all_passed": True,
        "passed": evidence["passed"],
        "total": evidence["total"],
        "checked_at_ms": evidence.get("generated_at_ms", int(time.time() * 1000)),
        "guardrails": evidence["guardrails"],
        "evidence": evidence_path,
        "scope": evidence.get("scope"),
        "legal_note": evidence.get("legal_note"),
    }
    with open(report_path, "w") as f:
        json.dump(report, f, indent=2, sort_keys=True)
    print(f"Wrote {report_path}")
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
