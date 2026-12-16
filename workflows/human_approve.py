"""Human side of the approval gate: review a request, sign if approved.

This tool is the ONLY component that touches the operator secret key.
The workflow runner never sees the secret — it holds only the public
key and verifies artifacts. That separation is the mechanism: an
agent (or the runner itself) cannot approve its own gate because it
cannot sign.

Usage:
    python3 human_approve.py --request state/requests/<req>.json \
        --secret state/demo_keys/operator_secret.hex \
        --out state/artifacts/<req>.approval.json

The request is printed in full before signing. In this environment
the secret is the LOCAL DEMO key (see operator_keygen.py) — signing
with it demonstrates the flow; it is not a real operator's approval
of a real action.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ed25519_rfc8032 as ed  # noqa: E402
from approval import key_fingerprint, sign_request  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--request", required=True)
    ap.add_argument("--secret", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    request = json.loads(Path(args.request).read_text())
    sk = bytes.fromhex(Path(args.secret).read_text().strip())
    pk = ed.publickey(sk)

    print("=== APPROVAL REQUEST (review before signing) ===")
    print(json.dumps(request, indent=2))
    print(f"=== signing key fingerprint: {key_fingerprint(pk)} ===")

    artifact = sign_request(request, sk, pk)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(artifact, indent=2))
    print(f"approval artifact written: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
