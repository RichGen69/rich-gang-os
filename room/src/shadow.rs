//! Shadow audit log (`room.events`) — a hash-chained, append-only record of
//! every coordination event the Room enforces.
//!
//! Chain rule (per event):  
//! `this_hash = SHA-256( prev_hash ‖ seq_be8 ‖ kind ‖ from ‖ to ‖ payload_hash ‖ ts_be8 )`  
//! where `payload_hash = SHA-256(payload_json_bytes)`. The genesis event's
//! `prev_hash` is 32 zero bytes. `verify()` recomputes the whole chain and
//! reports the sequence number of the first event that fails — tampering at
//! any position is pinpointed, and any later edit is visible because every
//! subsequent `prev_hash` no longer matches.

use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct ShadowEvent {
    pub seq: u64,
    pub kind: String,
    pub from: String,
    pub to: String,
    /// Hex SHA-256 of the payload JSON bytes.
    pub payload_hash: String,
    /// Hex of the previous event's `this_hash` (64 zeros for genesis).
    pub prev_hash: String,
    /// Hex chain hash of this event.
    pub this_hash: String,
    pub ts: i64,
}

#[derive(Debug, Default)]
pub struct ShadowLog {
    events: Vec<ShadowEvent>,
}

fn hash_event(
    prev_hash: &[u8; 32],
    seq: u64,
    kind: &str,
    from: &str,
    to: &str,
    payload_hash: &[u8; 32],
    ts: i64,
) -> [u8; 32] {
    let mut h = Sha256::new();
    h.update(prev_hash);
    h.update(seq.to_be_bytes());
    h.update(kind.as_bytes());
    h.update(from.as_bytes());
    h.update(to.as_bytes());
    h.update(payload_hash);
    h.update(ts.to_be_bytes());
    h.finalize().into()
}

fn parse_hash(s: &str) -> Option<[u8; 32]> {
    if s.len() != 64 {
        return None;
    }
    let mut out = [0u8; 32];
    for i in 0..32 {
        out[i] = u8::from_str_radix(&s[i * 2..i * 2 + 2], 16).ok()?;
    }
    Some(out)
}

impl ShadowLog {
    pub fn new() -> Self {
        Self::default()
    }

    pub fn append(
        &mut self,
        kind: &str,
        from: &str,
        to: &str,
        payload: &serde_json::Value,
        ts: i64,
    ) -> ShadowEvent {
        let seq = self.events.len() as u64;
        let prev: [u8; 32] = self
            .events
            .last()
            .and_then(|e| parse_hash(&e.this_hash))
            .unwrap_or([0u8; 32]);
        let payload_bytes = serde_json::to_vec(payload).unwrap_or_default();
        let payload_hash: [u8; 32] = Sha256::digest(&payload_bytes).into();
        let this = hash_event(&prev, seq, kind, from, to, &payload_hash, ts);
        let event = ShadowEvent {
            seq,
            kind: kind.to_string(),
            from: from.to_string(),
            to: to.to_string(),
            payload_hash: crate::envelope::hex(&payload_hash),
            prev_hash: crate::envelope::hex(&prev),
            this_hash: crate::envelope::hex(&this),
            ts,
        };
        self.events.push(event.clone());
        event
    }

    pub fn events(&self) -> &[ShadowEvent] {
        &self.events
    }

    pub fn len(&self) -> usize {
        self.events.len()
    }

    pub fn is_empty(&self) -> bool {
        self.events.is_empty()
    }

    pub fn head_hash(&self) -> String {
        self.events
            .last()
            .map(|e| e.this_hash.clone())
            .unwrap_or_else(|| "0".repeat(64))
    }

    /// Recompute the chain from genesis. Returns the seq of the first event
    /// whose stored hashes do not recompute, or `Ok(())` if the chain is
    /// intact end-to-end.
    pub fn verify_events(events: &[ShadowEvent]) -> Result<(), u64> {
        let mut prev: [u8; 32] = [0u8; 32];
        for (i, e) in events.iter().enumerate() {
            if e.seq != i as u64 {
                return Err(e.seq);
            }
            if parse_hash(&e.prev_hash) != Some(prev) {
                return Err(e.seq);
            }
            let payload_hash = parse_hash(&e.payload_hash).ok_or(e.seq)?;
            let expect = hash_event(&prev, e.seq, &e.kind, &e.from, &e.to, &payload_hash, e.ts);
            if parse_hash(&e.this_hash) != Some(expect) {
                return Err(e.seq);
            }
            prev = expect;
        }
        Ok(())
    }

    pub fn verify(&self) -> Result<(), u64> {
        Self::verify_events(&self.events)
    }
}
