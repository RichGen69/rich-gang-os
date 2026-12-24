#!/usr/bin/env python3
"""Scan git-indexed files for committed secret material.

Added 2026-12-24 after an audit found two Solana devnet payer keypair
files tracked in this public repo (the rehearsal README itself said to
delete them when the rehearsal was done). The keypairs were removed
from HEAD; this scanner is the guard so key material cannot quietly
come back. It reports file + pattern name only — never matched values.

Round-2 hardening (2026-12-24):
- Scans the git INDEX (what would actually be committed), not the
  worktree: staging a secret and then cleaning the worktree copy no
  longer slips past.
- No silent size skip: blobs are read via `git cat-file --batch` and
  scanned whole up to MAX_SCAN_BYTES; anything larger is reported as
  `oversized_file_unscanned` (fail loud) instead of skipped.
- Suspicious filenames are findings even if content patterns miss
  (.env, *.pem, id_rsa, *keypair*.json, credentials*.json, ...).
- More pattern classes: Stripe/Google/JWT/Bearer/URL credentials,
  unquoted .env-style assignments, camelCase privateKey, base58
  Solana secret assignment, mnemonic assignment, encrypted/PGP PEM
  blocks, ASIA temporary AWS keys, GitHub fine-grained PATs, GitLab
  and npm tokens. Placeholder values and env-var references are not
  flagged.

Usage: python3 tools/credential_guard.py [repo_root]
Exit 0 = clean, 1 = findings, 2 = usage/environment error.

Known-public test keys (Anvil/Hardhat default accounts, printed in
every tutorial) are allowlisted by SHA-256 digest of the value, so
the values themselves are not reproduced here either.

History is NOT scanned: secrets already in past commits stay there
until a deliberate history rewrite (owner decision). This guard
stops new ones entering the index.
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

# Values that are obviously not real secrets.
_PLACEHOLDER = re.compile(
    r"(?i)example|placeholder|your[-_]|change[-_ ]?me|xxxx|<[^>]*>|\$\{|"
    r"redacted|not[-_ ]a[-_ ]real|dummy|sample|insert[-_]|replace[-_]"
)

PATTERNS = {
    "private_key_block": re.compile(
        r"-----BEGIN (?:RSA |EC |OPENSSH |ENCRYPTED |PGP )?"
        r"PRIVATE KEY(?: BLOCK)?-----"
    ),
    "aws_access_key": re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
    "openai_like_key": re.compile(r"\bsk-[A-Za-z0-9_-]{20,256}\b"),
    "stripe_key": re.compile(
        r"\b[rs]k_(?:live|test)_[A-Za-z0-9]{16,}\b|\bwhsec_[A-Za-z0-9]{16,}\b"
    ),
    "google_api_key": re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b"),
    "github_token": re.compile(
        r"\bgh[pousr]_[A-Za-z0-9]{30,}\b|\bgithub_pat_[A-Za-z0-9_]{30,}\b"
    ),
    "gitlab_token": re.compile(r"\bglpat-[A-Za-z0-9_-]{20,}\b"),
    "npm_token": re.compile(r"\bnpm_[A-Za-z0-9]{30,}\b"),
    "slack_token": re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b"),
    "jwt": re.compile(
        r"\beyJ[A-Za-z0-9_-]{10,512}\.[A-Za-z0-9_-]{10,512}\.[A-Za-z0-9_-]{10,512}\b"
    ),
    "bearer_token": re.compile(
        r"(?i)authorization\s*[:=]\s*[\"']?bearer\s+([A-Za-z0-9._-]{24,512})"
    ),
    # URL with embedded credentials — group 1 is the password.
    "url_credentials": re.compile(
        r"\b[a-z][a-z0-9+.-]{0,19}://[^/\s:@\"']{1,64}:([^/\s@\"']{4,128})@"
    ),
    # Solana keypair file: JSON array of exactly 64 bytes (trailing
    # comma tolerated; pretty-printed multi-line arrays match via \s).
    "solana_keypair_array": re.compile(
        r"\[\s*\d{1,3}(?:\s*,\s*\d{1,3}){63}\s*,?\s*\]"
    ),
    # EVM private key in an assignment context (bare 64-hex hashes in
    # build artifacts / audit traces are not flagged). Covers quoted,
    # unquoted .env style, camelCase privateKey, optional 0x.
    "evm_private_key_assign": re.compile(
        r"(?i)[\"']?(?:private[_-]?key|privateKey|owner_key|agent_key|"
        r"signer_key|deployer_key|wallet_key)[\"']?"
        r"\s*[:=]\s*[\"']?((?:0x)?[0-9a-fA-F]{64})[\"']?(?![0-9a-fA-F])"
    ),
    # Base58 Solana secret key in an assignment context. Bare base58
    # is NOT flagged: transaction signatures are the same shape and
    # are public.
    "solana_secret_base58_assign": re.compile(
        r"(?i)[\"']?(?:secret[_-]?key|private[_-]?key|privateKey)[\"']?"
        r"\s*[:=]\s*[\"']([1-9A-HJ-NP-Za-km-z]{64,88})[\"']"
    ),
    "mnemonic_assign": re.compile(
        r"(?i)(?:mnemonic|seed[_ ]phrase)\s*[:=]\s*"
        r"[\"']((?:[a-z]{2,12}\s+){11,23}[a-z]{2,12})[\"']"
    ),
    # Generic secret assignment, quoted or unquoted (.env style).
    # Group 1 = quoted value, group 2 = unquoted value; the unquoted
    # form is filtered in scan_text so env-var reads and identifier
    # passing (api_key=resolved_key) are not flagged.
    "generic_secret_assign": re.compile(
        r"(?i)[\"']?(?:api[_-]?key|apikey|client[_-]?secret|secret|"
        r"password|passwd|access[_-]?token|auth[_-]?token)[\"']?"
        r"\s*[:=]\s*(?:[\"']([^\"'\s]{12,512})[\"']|([A-Za-z0-9_\-./+=]{16,512}))"
    ),
}

SUSPICIOUS_FILENAME = re.compile(
    r"(?i)(?:^\.env(?:\..+)?$|^id_(?:rsa|ed25519|ecdsa|dsa)$|"
    r"\.(?:pem|key|keystore|jks|p12|pfx)$|keypair[^/]*\.json$|"
    r"^credentials[^/]*\.json$|^service[-_]account[^/]*\.json$|"
    r"^\.npmrc$|^\.pypirc$|^wallet\.dat$)"
)
_FILENAME_ALLOW = re.compile(r"(?i)^\.env\.(?:example|sample|template)$|\.pub$")

# Blobs larger than this are reported, never silently skipped.
MAX_SCAN_BYTES = 64_000_000


def _is_placeholder(value):
    return bool(_PLACEHOLDER.search(value))


def _looks_like_unquoted_secret(value):
    """Filter for unquoted assignment values: a real .env secret has
    digits or mixed case/symbols; code references do not."""
    if _is_placeholder(value):
        return False
    if re.fullmatch(r"[a-z_][a-z0-9_]*", value):
        # api_key=resolved_key_value: a snake_case code reference,
        # not a secret. (Alphanumeric values WITH digits still flag:
        # that is exactly what a real .env secret looks like.)
        return False
    if any(c.isdigit() for c in value):
        return True
    return len(value) >= 24 and any(c.isupper() for c in value) \
        and any(c.islower() for c in value)


# High-confidence literal prefixes safe to run over binary blobs
# (assignment-context patterns over binary noise are slow + FP-prone;
# binary key containers are caught by suspicious_filename instead).
_BINARY_PATTERNS = (
    "private_key_block", "aws_access_key", "openai_like_key",
    "stripe_key", "google_api_key", "github_token", "gitlab_token",
    "npm_token", "slack_token",
)

_BINARY_MARKERS = (
    b"PRIVATE KEY", b"AKIA", b"ASIA", b"sk-", b"sk_live", b"sk_test",
    b"rk_live", b"whsec_", b"AIza", b"ghp_", b"gho_", b"ghu_", b"ghs_",
    b"ghr_", b"github_pat_", b"glpat-", b"npm_", b"xox",
)

_ENV_VAR_NAME = re.compile(
    r"^[A-Z][A-Z0-9_]*(?:KEY|SECRET|TOKEN|PASSWORD)[A-Z0-9_]*$")


def scan_text(text, pattern_names=None):
    """Return sorted pattern names found in text (values never returned)."""
    found = set()
    items = [(n, PATTERNS[n]) for n in pattern_names] if pattern_names \
        else PATTERNS.items()
    for name, pat in items:
        for m in pat.finditer(text):
            if name == "evm_private_key_assign":
                raw = m.group(1).lower()
                forms = {raw, raw if raw.startswith("0x") else "0x" + raw,
                         raw[2:] if raw.startswith("0x") else raw}
                if any(hashlib.sha256(f.encode()).hexdigest()
                       in ALLOWLIST_DIGESTS for f in forms):
                    continue
            elif name == "generic_secret_assign":
                quoted, unquoted = m.group(1), m.group(2)
                if quoted is not None:
                    if _is_placeholder(quoted) or _ENV_VAR_NAME.match(quoted):
                        # "livekit_api_key": "LIVEKIT_API_KEY" is an
                        # env-var NAME mapping, not a secret value.
                        continue
                elif not _looks_like_unquoted_secret(unquoted):
                    continue
            elif name in ("url_credentials", "bearer_token",
                          "mnemonic_assign"):
                if _is_placeholder(m.group(1)):
                    continue
            found.add(name)
            break
    return sorted(found)


def suspicious_filename(rel_path):
    base = os.path.basename(rel_path)
    if _FILENAME_ALLOW.search(base):
        return False
    return bool(SUSPICIOUS_FILENAME.search(base))


def tracked_files(root):
    out = subprocess.check_output(
        ["git", "-C", root, "ls-files"], text=True
    )
    return [line for line in out.splitlines() if line]


def _index_entries(root):
    """(mode, sha, path) for every entry in the git index."""
    out = subprocess.check_output(
        ["git", "-C", root, "ls-files", "-s", "-z"]
    )
    entries = []
    for rec in out.split(b"\0"):
        if not rec:
            continue
        meta, _, path = rec.partition(b"\t")
        parts = meta.split()
        if len(parts) != 3:
            continue
        mode, sha = parts[0].decode(), parts[1].decode()
        entries.append((mode, sha, path.decode(errors="surrogateescape")))
    return entries


def _read_blobs(root, shas):
    """Yield (sha, bytes-or-None-if-oversized) via cat-file --batch."""
    proc = subprocess.Popen(
        ["git", "-C", root, "cat-file", "--batch"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE,
    )
    try:
        for sha in shas:
            proc.stdin.write((sha + "\n").encode())
            proc.stdin.flush()
            header = proc.stdout.readline().decode(errors="replace").split()
            if len(header) < 3 or header[1] != "blob":
                yield sha, b""
                continue
            size = int(header[2])
            if size > MAX_SCAN_BYTES:
                # Drain without holding it all, report as unscanned.
                remaining = size + 1  # content + trailing LF
                while remaining > 0:
                    chunk = proc.stdout.read(min(1 << 20, remaining))
                    if not chunk:
                        break
                    remaining -= len(chunk)
                yield sha, None
                continue
            data = proc.stdout.read(size)
            proc.stdout.read(1)  # trailing LF
            yield sha, data
    finally:
        try:
            proc.stdin.close()
        except BrokenPipeError:
            pass
        proc.wait(timeout=30)


def scan_repo(root):
    """Scan the git index of root. Returns [(rel_path, pattern_name)]."""
    findings = []
    entries = _index_entries(root)
    to_scan = []  # (sha, rel)
    for mode, sha, rel in entries:
        if suspicious_filename(rel):
            findings.append((rel, "suspicious_filename"))
        if mode == "160000":  # gitlink (submodule): no blob here
            continue
        if mode == "120000":  # symlink: blob is the target path
            continue
        to_scan.append((sha, rel))
    if to_scan:
        blobs = {}
        for sha, data in _read_blobs(root, [s for s, _ in to_scan]):
            blobs[sha] = data
        for sha, rel in to_scan:
            data = blobs.get(sha, b"")
            if data is None:
                findings.append((rel, "oversized_file_unscanned"))
                continue
            if b"\x00" in data[:8192]:
                # Binary blob: only decode+scan if a literal marker
                # for a high-confidence prefix is present at all.
                if not any(mk in data for mk in _BINARY_MARKERS):
                    continue
                text = data.decode(errors="ignore")
                names = _BINARY_PATTERNS
            else:
                text = data.decode(errors="ignore")
                names = None
            for name in scan_text(text, names):
                findings.append((rel, name))
    return sorted(findings)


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
    print("credential_guard: clean (git index scanned; history not scanned)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
