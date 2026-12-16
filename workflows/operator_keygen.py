"""Generate a LOCAL DEMO operator keypair for the approval-gate demo.

The approval gate needs an operator keypair to be exercised
end-to-end. In this environment the only key that exists is the one
generated here, in the sandbox, for demonstration:

    THIS IS A LOCAL DEMO KEY. It stands in for the real operator
    key a human would hold (ideally in hardware custody). It is NOT
    Richard's key, and an approval signed with it is NOT Richard's
    approval of any real action. Every trace that consumes such an
    approval labels it LOCAL DEMO.

Real key material never lives next to the runner in production: the
runner only ever holds operator_pubkey.hex; the secret stays with
the human. This generator mirrors that split: it writes the secret
to a separate file (mode 0600) and the public key alongside it.
"""
from __future__ import annotations

import os
import secrets
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ed25519_rfc8032 as ed  # noqa: E402
from approval import key_fingerprint  # noqa: E402


def main(out_dir: str) -> int:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    sk = secrets.token_bytes(32)
    pk = ed.publickey(sk)
    sk_path = out / "operator_secret.hex"
    pk_path = out / "operator_pubkey.hex"
    sk_path.write_text(sk.hex())
    os.chmod(sk_path, 0o600)
    pk_path.write_text(pk.hex())
    (out / "README_KEY_CUSTODY.md").write_text(
        "# LOCAL DEMO OPERATOR KEY\n\n"
        "Generated in this sandbox by operator_keygen.py solely so the\n"
        "human-approval gate can be exercised end-to-end. This key is a\n"
        "STAND-IN for the real operator key a human would hold (ideally\n"
        "in hardware custody). It is not Richard's key; signatures made\n"
        "with it are not Richard's approval of any real action. Delete\n"
        "freely; regenerate with operator_keygen.py.\n"
    )
    print(f"operator public key : {pk.hex()}")
    print(f"fingerprint         : {key_fingerprint(pk)}")
    print(f"secret written to   : {sk_path} (mode 0600, LOCAL DEMO ONLY)")
    print(f"public written to   : {pk_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1] if len(sys.argv) > 1
                          else str(Path(__file__).parent / "state" / "demo_keys")))
