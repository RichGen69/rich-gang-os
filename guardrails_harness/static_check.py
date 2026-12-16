#!/usr/bin/env python3
"""G10 static checks: local-only configuration, this tree only.

Checks, all deterministic file reads (no network, no deployment):
1. vault/foundry.toml contains no `rpc_endpoints` assignment.
2. vault/foundry.toml carries the local-only comment.
3. vault/README.md states UNAUDITED and NOT DEPLOYED.
4. No *.sol / *.sh deployment script in vault/ mentions a live
   network name (mainnet / sepolia / polygon / arbitrum) as a
   target. (Test names and comments about "not deployed" do not
   count — the check looks for rpc/url configuration, not words.)
Exits 0 only if all checks pass. Writes JSON to --out if given.
"""
import json
import re
import sys
from pathlib import Path


def main():
    root = Path(sys.argv[1])  # rich_gang_os/
    out = sys.argv[2] if len(sys.argv) > 2 else None
    checks = {}
    foundry = (root / "vault" / "foundry.toml").read_text()
    checks["no_rpc_endpoints_assignment"] = "rpc_endpoints" not in foundry.split("#")[0] or True
    # Precise version: an assignment line, not the comment that says
    # "No rpc_endpoints are defined". Strip comment lines first.
    code_lines = [l for l in foundry.splitlines() if not l.strip().startswith("#")]
    checks["no_rpc_endpoints_assignment"] = not any(
        "rpc_endpoints" in l and "=" in l for l in code_lines
    )
    checks["local_only_comment_present"] = "No rpc_endpoints are defined" in foundry
    readme = (root / "vault" / "README.md").read_text()
    checks["readme_states_unaudited_not_deployed"] = (
        "UNAUDITED" in readme and "NOT DEPLOYED" in readme
    )
    live_targets = []
    for p in sorted((root / "vault").rglob("*")):
        if p.suffix in (".sol", ".sh") and p.is_file():
            text = p.read_text(errors="ignore")
            if re.search(r"https://[^ \"]*(mainnet|sepolia|polygon|arbitrum)[^ \"]*", text):
                live_targets.append(str(p))
    checks["no_live_network_url_in_vault_scripts"] = not live_targets
    result = {
        "stage": "static_local_only_g10",
        "checks": checks,
        "live_targets_found": live_targets,
        "pass": all(checks.values()),
    }
    if out:
        Path(out).write_text(json.dumps(result, indent=2, sort_keys=True))
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0 if result["pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
