//! Signed message envelope — the schema's `{ from, ts, capability,
//! signature }` requirement, implemented for real (the paste contained the
//! schema line and zero verification code; see the gap audit).
//!
//! Every message on every Room subject is an `Envelope`. The signature is
//! Ed25519 over a canonical byte string:
//!
//! ```text
//! "room-envelope-v1\n{from}\n{ts}\n{nonce}\n{capability}\n{sha256_hex(payload_json)}"
//! ```
//!
//! `payload_json` is `serde_json`'s serialization of the payload value;
//! with serde_json's default (BTreeMap) object ordering this is
//! deterministic for a given payload value. Verification is always against
//! the agent key the OPERATOR pinned in the Room's config — never against a
//! key presented inside a message.
//!
//! D4-class fix: envelopes MAY carry a per-sender monotonic `seq`. The
//! paste-era failure mode (in the vault daemon's nonce-gap check) was
//! rejecting legitimate sequential messages that landed in the same batch
//! because the gap looked wrong. Here the rule is a watermark, not a
//! contiguity check: any `seq` greater than the highest accepted is
//! accepted — batch arrivals and gaps included — and any `seq` at or below
//! the watermark is a replay and is rejected. Nonce dedup still applies
//! independently.

use base64::{engine::general_purpose::STANDARD as B64, Engine};
use ed25519_dalek::{Signature, Signer, SigningKey, Verifier, VerifyingKey};
use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};
use std::collections::{HashMap, HashSet};

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Envelope {
    pub from: String,
    /// Unix seconds.
    pub ts: i64,
    /// Unique per sender; for intents this doubles as the request id.
    pub nonce: String,
    /// Optional per-sender monotonic sequence (see module docs, D4-class).
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub seq: Option<u64>,
    /// Capability being exercised ("" for register / heartbeat / status).
    pub capability: String,
    pub payload: serde_json::Value,
    /// Base64 Ed25519 signature over `canonical_bytes()`.
    pub signature: String,
}

impl Envelope {
    pub fn payload_digest_hex(payload: &serde_json::Value) -> String {
        let bytes = serde_json::to_vec(payload).unwrap_or_default();
        hex(&Sha256::digest(&bytes))
    }

    pub fn canonical_bytes(
        from: &str,
        ts: i64,
        nonce: &str,
        capability: &str,
        payload: &serde_json::Value,
        seq: Option<u64>,
    ) -> Vec<u8> {
        let mut s = format!(
            "room-envelope-v1\n{}\n{}\n{}\n{}\n{}",
            from,
            ts,
            nonce,
            capability,
            Self::payload_digest_hex(payload)
        );
        if let Some(seq) = seq {
            s.push_str(&format!("\nseq:{seq}"));
        }
        s.into_bytes()
    }

    /// Build and sign a new envelope with the sender's key.
    pub fn signed(
        key: &SigningKey,
        from: &str,
        ts: i64,
        nonce: &str,
        capability: &str,
        payload: serde_json::Value,
    ) -> Self {
        Self::signed_seq(key, from, ts, nonce, capability, payload, None)
    }

    /// Build and sign a new envelope carrying a per-sender sequence number.
    pub fn signed_seq(
        key: &SigningKey,
        from: &str,
        ts: i64,
        nonce: &str,
        capability: &str,
        payload: serde_json::Value,
        seq: Option<u64>,
    ) -> Self {
        let bytes = Self::canonical_bytes(from, ts, nonce, capability, &payload, seq);
        let sig = key.sign(&bytes);
        Envelope {
            from: from.to_string(),
            ts,
            nonce: nonce.to_string(),
            seq,
            capability: capability.to_string(),
            payload,
            signature: B64.encode(sig.to_bytes()),
        }
    }

    /// Verify the signature against the operator-pinned verifying key.
    pub fn verify(&self, pinned: &VerifyingKey) -> Result<(), EnvelopeError> {
        let sig_bytes = B64
            .decode(&self.signature)
            .map_err(|_| EnvelopeError::MalformedSignature)?;
        let sig_arr: [u8; 64] = sig_bytes
            .try_into()
            .map_err(|_| EnvelopeError::MalformedSignature)?;
        let sig = Signature::from_bytes(&sig_arr);
        let bytes = Self::canonical_bytes(
            &self.from,
            self.ts,
            &self.nonce,
            &self.capability,
            &self.payload,
            self.seq,
        );
        pinned
            .verify(&bytes, &sig)
            .map_err(|_| EnvelopeError::BadSignature)
    }

    pub fn to_json_bytes(&self) -> Vec<u8> {
        serde_json::to_vec(self).unwrap_or_default()
    }

    pub fn from_json_bytes(bytes: &[u8]) -> Result<Self, EnvelopeError> {
        serde_json::from_slice(bytes).map_err(|e| EnvelopeError::MalformedJson(e.to_string()))
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum EnvelopeError {
    MalformedJson(String),
    MalformedSignature,
    BadSignature,
    StaleTimestamp { ts: i64, now: i64, window_secs: i64 },
    Replay { nonce: String },
    StaleSeq { seq: u64, watermark: u64 },
}

impl std::fmt::Display for EnvelopeError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            EnvelopeError::MalformedJson(e) => write!(f, "malformed envelope json: {e}"),
            EnvelopeError::MalformedSignature => write!(f, "malformed signature encoding"),
            EnvelopeError::BadSignature => write!(f, "signature verification failed"),
            EnvelopeError::StaleTimestamp { ts, now, window_secs } => write!(
                f,
                "timestamp {ts} outside ±{window_secs}s window of {now}"
            ),
            EnvelopeError::Replay { nonce } => write!(f, "replayed nonce: {nonce}"),
            EnvelopeError::StaleSeq { seq, watermark } => write!(
                f,
                "sequence {seq} at or below accepted watermark {watermark} (replay)"
            ),
        }
    }
}
impl std::error::Error for EnvelopeError {}

/// Replay protection: a per-sender nonce must be fresh (timestamp inside
/// the acceptance window) and never seen before inside that window.
/// Nonces are evicted once their timestamp falls outside the window, which
/// is sound because a replay after that point fails the timestamp check.
#[derive(Debug, Default)]
pub struct ReplayGuard {
    seen: HashMap<String, HashSet<String>>,
    /// (ts, sender, nonce) in arrival order, for eviction.
    order: std::collections::VecDeque<(i64, String, String)>,
    /// Highest accepted `seq` per sender (D4-class watermark).
    last_seq: HashMap<String, u64>,
    pub window_secs: i64,
}

impl ReplayGuard {
    pub fn new(window_secs: i64) -> Self {
        Self {
            seen: HashMap::new(),
            order: std::collections::VecDeque::new(),
            last_seq: HashMap::new(),
            window_secs,
        }
    }

    pub fn check_and_record(
        &mut self,
        from: &str,
        ts: i64,
        nonce: &str,
        seq: Option<u64>,
        now: i64,
    ) -> Result<(), EnvelopeError> {
        if (now - ts).abs() > self.window_secs {
            return Err(EnvelopeError::StaleTimestamp {
                ts,
                now,
                window_secs: self.window_secs,
            });
        }
        // Evict nonces whose window has passed.
        while let Some((old_ts, old_from, old_nonce)) = self.order.front().cloned() {
            if now - old_ts > self.window_secs {
                self.order.pop_front();
                if let Some(set) = self.seen.get_mut(&old_from) {
                    set.remove(&old_nonce);
                }
            } else {
                break;
            }
        }
        // D4-class: sequence watermark. Greater-than-watermark passes —
        // including several sequential messages in one batch and gaps.
        // At-or-below is a replay.
        if let Some(s) = seq {
            let watermark = self.last_seq.get(from).copied().unwrap_or(0);
            if s <= watermark {
                return Err(EnvelopeError::StaleSeq {
                    seq: s,
                    watermark,
                });
            }
            self.last_seq.insert(from.to_string(), s);
        }
        let set = self.seen.entry(from.to_string()).or_default();
        if !set.insert(nonce.to_string()) {
            return Err(EnvelopeError::Replay {
                nonce: nonce.to_string(),
            });
        }
        self.order.push_back((ts, from.to_string(), nonce.to_string()));
        Ok(())
    }
}

pub fn hex(bytes: &[u8]) -> String {
    let mut s = String::with_capacity(bytes.len() * 2);
    for b in bytes {
        s.push_str(&format!("{b:02x}"));
    }
    s
}

pub fn verifying_key_from_base64(s: &str) -> Result<VerifyingKey, String> {
    let bytes = B64.decode(s).map_err(|e| format!("bad base64 key: {e}"))?;
    let arr: [u8; 32] = bytes
        .try_into()
        .map_err(|_| "verifying key must be 32 bytes".to_string())?;
    VerifyingKey::from_bytes(&arr).map_err(|e| format!("bad verifying key: {e}"))
}

pub fn signing_key_from_base64(s: &str) -> Result<SigningKey, String> {
    let bytes = B64.decode(s).map_err(|e| format!("bad base64 key: {e}"))?;
    let arr: [u8; 32] = bytes
        .try_into()
        .map_err(|_| "signing key must be 32 bytes".to_string())?;
    Ok(SigningKey::from_bytes(&arr))
}
