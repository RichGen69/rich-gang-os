"""Ed25519 signatures — RFC 8032 reference algorithm, pure Python.

Why this exists: the sandbox has no `cryptography` / `nacl` package,
and the human-approval gate needs real signature verification.
This is a direct implementation of the algorithm specified in
RFC 8032 ("Edwards-Curve Digital Signature Algorithm (EdDSA)"),
structured after the RFC's own reference code. It is pinned by the
RFC 8032 Section 7.1 known-answer test vectors in test_approval.py —
if those vectors ever fail, this module is broken and the gate must
not be trusted.

Performance note: pure-Python scalar multiplication takes on the
order of a second. That is fine for a human-approval gate (a human
is in the loop); it would not be fine for bulk verification.

SECURITY NOTE: this implementation is not constant-time. It is used
here to verify signatures on approval artifacts in a local demo
environment and to sign with a LOCAL DEMO key. Production custody of
a real operator key belongs in a hardware key / established library.
"""
from __future__ import annotations

import hashlib

b = 256
q = 2**255 - 19
l = 2**252 + 27742317777372353535851937790883648493


def _H(m: bytes) -> bytes:
    return hashlib.sha512(m).digest()


def _inv(x: int) -> int:
    return pow(x, q - 2, q)


d = -121665 * _inv(121666) % q
I = pow(2, (q - 1) // 4, q)


def _xrecover(y: int) -> int:
    xx = (y * y - 1) * _inv(d * y * y + 1)
    x = pow(xx, (q + 3) // 8, q)
    if (x * x - xx) % q != 0:
        x = (x * I) % q
    if x % 2 != 0:
        x = q - x
    return x


_By = 4 * _inv(5) % q
_Bx = _xrecover(_By)
B = [_Bx % q, _By % q]


def _edwards(P, Q):
    x1, y1 = P
    x2, y2 = Q
    denom = d * x1 * x2 * y1 * y2
    return [
        (x1 * y2 + x2 * y1) * _inv(1 + denom) % q,
        (y1 * y2 + x1 * x2) * _inv(1 - denom) % q,
    ]


def _scalarmult(P, e: int):
    if e == 0:
        return [0, 1]
    Q = _scalarmult(P, e // 2)
    Q = _edwards(Q, Q)
    if e & 1:
        Q = _edwards(Q, P)
    return Q


def _encodeint(y: int) -> bytes:
    return y.to_bytes(32, "little")


def _encodepoint(P) -> bytes:
    x, y = P
    bits = [(y >> i) & 1 for i in range(b - 1)] + [x & 1]
    out = bytearray()
    for i in range(0, b, 8):
        byte = 0
        for j in range(8):
            byte |= bits[i + j] << j
        out.append(byte)
    return bytes(out)


def _bit(h: bytes, i: int) -> int:
    return (h[i // 8] >> (i % 8)) & 1


def _decodeint(s: bytes) -> int:
    return int.from_bytes(s, "little")


def _decodepoint(s: bytes):
    if len(s) != 32:
        raise ValueError("point encoding must be 32 bytes")
    y = sum(2**i * _bit(s, i) for i in range(0, b - 1))
    x = _xrecover(y)
    if x & 1 != _bit(s, b - 1):
        x = q - x
    P = [x, y]
    if not _isoncurve(P):
        raise ValueError("point not on curve")
    return P


def _isoncurve(P) -> bool:
    x, y = P
    return (-x * x + y * y - 1 - d * x * x * y * y) % q == 0


def _Hint(m: bytes) -> int:
    return int.from_bytes(_H(m), "little")


def _secret_expand(sk: bytes):
    h = _H(sk)
    a = 2 ** (b - 2) + sum(2**i * _bit(h, i) for i in range(3, b - 2))
    return a, h


def publickey(sk: bytes) -> bytes:
    """Derive the 32-byte public key from a 32-byte secret seed."""
    if len(sk) != 32:
        raise ValueError("secret key seed must be 32 bytes")
    a, _ = _secret_expand(sk)
    return _encodepoint(_scalarmult(B, a))


def sign(msg: bytes, sk: bytes, pk: bytes) -> bytes:
    """Produce the 64-byte Ed25519 signature of msg."""
    if len(sk) != 32 or len(pk) != 32:
        raise ValueError("bad key length")
    a, h = _secret_expand(sk)
    r = _Hint(h[b // 8 : b // 4] + msg)
    R = _scalarmult(B, r)
    S = (r + _Hint(_encodepoint(R) + pk + msg) * a) % l
    return _encodepoint(R) + _encodeint(S)


def verify(sig: bytes, msg: bytes, pk: bytes) -> bool:
    """True iff sig is a valid Ed25519 signature of msg under pk."""
    if len(sig) != 64 or len(pk) != 32:
        return False
    try:
        R = _decodepoint(sig[0 : b // 8])
        A = _decodepoint(pk)
    except ValueError:
        return False
    S = _decodeint(sig[b // 8 : b // 4])
    if S >= l:
        return False
    h = _Hint(sig[0 : b // 8] + pk + msg)
    return _scalarmult(B, S) == _edwards(R, _scalarmult(A, h))
