#!/usr/bin/env python3
"""Scan git-tracked files for committed secret material.

Added 2026-12-24 after an audit found two Solana devnet payer keypair
files tracked in this public repo (the rehearsal README itself said to
delete them when the rehearsal was done). The keypairs were removed
from HEAD; this scanner is the guard so key material cannot quietly
come back. It reports file + pattern name only — never matched values.

Usage: python3 tools/credential_guard.py [repo_root]
Exit 0 = clean, 1 = findings, 2 = usage/environment error.

Known-public test keys (Anvil/Hardhat default accounts, printed in
every tutorial) are allowlisted by SHA-256 digest of the value, so
the values themselves are not reproduced here either.
"""
import hashlib
import os
import re
import subprocess
import sys

# SHA-256 digests of well-known public Anvil/Hardhat test private keys.
ALLOWLIST_DIGESTS = {
    "60a09e4357868c1e9b801052726d061c370429f723db84523ed58ac354f6eb8a",
    "095101cf732c298a0ce0320b9de704209cdd8640b70d8fdf4e5be51aa2eb272e",
    "bb4978fbe7638de8e6ee13d9a59a5fb047beb0f0ee059fe166541b1f96b6af63",
}

PATTERNS = {
    "private_key_block": re.compile(
        r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"
    ),
    "aws_access_key": re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    "openai_like_key": re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b"),
    "github_token": re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}\b"),
    "slack_token": re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b"),
    # Solana keypair file: JSON array of exactly 64 bytes.
    "solana_keypair_array": re.compile(
        r"\[\s*\d{1,3}(?:\s*,\s*\d{1,3}){63}\s*\]"
    ),
    # EVM private key in an assignment context (bare 64-hex hashes in
    # build artifacts / audit traces are not flagged).
    "evm_private_key_assign": re.compile(
        r"(?i)(?:private[_-]?key|owner_key|agent_key|signer_key|_key)"
        r"\s*[:=]\s*[\"'](0x[0-9a-fA-F]{64})[\"']"
    ),
    "generic_secret_assign": re.compile(
        r"(?i)(?:api[_-]?key|secret|password)\s*[:=]\s*[\"'][^\"'\s]{12,}[\"']"
    ),
}

MAX_BYTES = 2_000_000


def scan_text(text):
    """Return sorted pattern names found in text (values never returned)."""
    found = set()
    for name, pat in PATTERNS.items():
        for m in pat.finditer(text):
            if name == "evm_private_key_assign":
                digest = hashlib.sha256(m.group(1).lower().encode()).hexdigest()
                if digest in ALLOWLIST_DIGESTS:
                    continue
            found.add(name)
            break
    return sorted(found)


def tracked_files(root):
    out = subprocess.check_output(
        ["git", "-C", root, "ls-files"], text=True
    )
    return [line for line in out.splitlines() if line]


def scan_repo(root):
    findings = []
    for rel in tracked_files(root):
        path = os.path.join(root, rel)
        try:
            if os.path.getsize(path) > MAX_BYTES:
                continue
            with open(path, errors="ignore") as fh:
                text = fh.read()
        except OSError:
            continue
        for name in scan_text(text):
            findings.append((rel, name))
    return findings


def main(argv):
    root = argv[1] if len(argv) > 1 else os.getcwd()
    try:
        findings = scan_repo(root)
    except (subprocess.CalledProcessError, FileNotFoundError) as exc:
        print(f"credential_guard: cannot list tracked files under {root}: {exc}",
              file=sys.stderr)
        return 2
    for rel, name in findings:
        print(f"FINDING {rel}: {name}")
    if findings:
        print(f"credential_guard: {len(findings)} finding(s) — values withheld")
        return 1
    print("credential_guard: clean (tracked files only; history not scanned)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
