//! Tests named after the paste-era defects they would have caught
//! (D4/D5/D6 classes, applied to this tree — see the top-level README's
//! FIX LEDGER for the mapping and for D8, which lives outside this tree).

use rich_gang_room::capabilities::Capabilities;
use rich_gang_room::core::{IntentOutcome, IntentTransport, RoomCore, TransportError};
use rich_gang_room::envelope::Envelope;
use rich_gang_room::nats::now_unix;
use rich_gang_room::registry::{OperatorConfig, RefusalCode};
use async_trait::async_trait;
use base64::{engine::general_purpose::STANDARD as B64, Engine};
use ed25519_dalek::SigningKey;
use serde_json::{json, Value};
use std::collections::HashMap;
use std::sync::Mutex;
use std::time::Duration;

fn key(seed: u8) -> SigningKey {
    SigningKey::from_bytes(&[seed; 32])
}
fn pubkey_b64(k: &SigningKey) -> String {
    B64.encode(k.verifying_key().to_bytes())
}

fn config_with(extra: Value) -> OperatorConfig {
    let mut base = json!({
        "agents": {
            "danny": {"public_key": pubkey_b64(&key(7)), "capabilities": Capabilities::danny()},
            "aquarius": {"public_key": pubkey_b64(&key(9)), "capabilities": Capabilities::aquarius()},
        }
    });
    if let (Some(b), Some(e)) = (base.as_object_mut(), extra.as_object()) {
        for (k, v) in e {
            b.insert(k.clone(), v.clone());
        }
    }
    OperatorConfig::from_json_str(&base.to_string()).unwrap()
}

async fn register(c: &RoomCore, k: &SigningKey, id: &str, caps: Capabilities, nonce: &str) {
    let env = Envelope::signed(
        k,
        id,
        now_unix(),
        nonce,
        "",
        json!({
            "agent_id": id, "capabilities": caps, "version": "1.0.0",
            "pid_hash": "p", "public_key": pubkey_b64(k),
        }),
    );
    c.handle_register(&env, now_unix()).await.unwrap();
}

#[derive(Default)]
struct CountingTransport {
    calls: Mutex<Vec<String>>,
}
#[async_trait]
impl IntentTransport for CountingTransport {
    async fn deliver(
        &self,
        agent_id: &str,
        _message: &[u8],
        _timeout: Duration,
    ) -> Result<Vec<u8>, TransportError> {
        self.calls.lock().unwrap().push(agent_id.to_string());
        Ok(serde_json::to_vec(&json!({"status": "result", "result": {"ok": true}})).unwrap())
    }
}

fn intent_seq(k: &SigningKey, seq: u64, nonce: &str) -> Envelope {
    Envelope::signed_seq(
        k,
        "aquarius",
        now_unix(),
        nonce,
        "read_vault",
        json!({"to": "danny", "action": "vault_state", "params": {}, "capability_required": "read_vault"}),
        Some(seq),
    )
}

/// D4-class: in the paste-era daemon, a nonce-gap rule false-positived when
/// sequential transactions landed in the same block. Here: sequential seqs
/// in one batch ALL pass, a gap passes, and only a true replay fails.
#[tokio::test]
async fn fix_d4_sequential_same_batch_passes_and_replay_seq_fails() {
    let c = RoomCore::new(config_with(json!({})), key(3));
    register(&c, &key(7), "danny", Capabilities::danny(), "r-d").await;
    register(&c, &key(9), "aquarius", Capabilities::aquarius(), "r-a").await;
    let t = CountingTransport::default();

    // Three sequential intents, same timestamp batch.
    for (i, seq) in [1u64, 2, 3].iter().enumerate() {
        let env = intent_seq(&key(9), *seq, &format!("i-{i}"));
        let out = c.route_intent(&env, &t, now_unix(), Duration::from_secs(1)).await;
        assert!(
            matches!(out, IntentOutcome::Result { .. }),
            "seq {seq} in batch must pass, got {out:?}"
        );
    }
    // A gap (seq 10 after 3) is not an attack — passes.
    let env = intent_seq(&key(9), 10, "i-gap");
    let out = c.route_intent(&env, &t, now_unix(), Duration::from_secs(1)).await;
    assert!(matches!(out, IntentOutcome::Result { .. }), "gap must pass: {out:?}");
    // A genuine replay (seq 2 again, fresh nonce) fails.
    let env = intent_seq(&key(9), 2, "i-replay");
    let out = c.route_intent(&env, &t, now_unix(), Duration::from_secs(1)).await;
    match out {
        IntentOutcome::Refusal { code, reason, .. } => {
            assert_eq!(code, RefusalCode::Unauthenticated);
            assert!(reason.contains("sequence"), "reason should name the seq rule: {reason}");
        }
        other => panic!("expected replay refusal, got {other:?}"),
    }
}

/// D5-class: in the paste-era daemon a declared cap (MAX_GAS_GWEI) was
/// defined and read but never enforced. The Room has no gas concept; its
/// declared caps are capabilities (enforced in core_tests) and this
/// per-agent intent rate cap — which must bite on the routing path.
#[tokio::test]
async fn fix_d5_declared_rate_cap_is_enforced_not_just_defined() {
    let c = RoomCore::new(
        config_with(json!({"intent_rate_limit_per_minute": 3})),
        key(3),
    );
    register(&c, &key(7), "danny", Capabilities::danny(), "r-d").await;
    register(&c, &key(9), "aquarius", Capabilities::aquarius(), "r-a").await;
    let t = CountingTransport::default();
    for i in 0..3 {
        let env = intent_seq(&key(9), (i + 1) as u64, &format!("i-{i}"));
        let out = c.route_intent(&env, &t, now_unix(), Duration::from_secs(1)).await;
        assert!(matches!(out, IntentOutcome::Result { .. }), "intent {i} within cap: {out:?}");
    }
    let env = intent_seq(&key(9), 4, "i-over");
    let out = c.route_intent(&env, &t, now_unix(), Duration::from_secs(1)).await;
    match out {
        IntentOutcome::Refusal { code, .. } => assert_eq!(code, RefusalCode::RateLimited),
        other => panic!("expected rate-limit refusal, got {other:?}"),
    }
    assert_eq!(t.calls.lock().unwrap().len(), 3, "the 4th intent must never be delivered");
}

/// D6-class (configuration half): triggers exist only for kinds the
/// operator declared. (The behavioural half — off-kind events produce no
/// trigger on the wire, declared kinds do — is exercised live against the
/// real nats-server in the demo, examples/demo.rs step 10.)
#[tokio::test]
async fn fix_d6_trigger_kinds_come_from_operator_declaration() {
    let c = RoomCore::new(
        config_with(json!({"trigger_kinds": ["halt.executed"]})),
        key(3),
    );
    assert_eq!(c.trigger_kinds(), vec!["halt.executed".to_string()]);
    let c2 = RoomCore::new(config_with(json!({})), key(3));
    assert!(
        c2.trigger_kinds().is_empty(),
        "undeclared = no triggers at all"
    );
    // Sanity: a HashMap import is used by config plumbing; keep types warm.
    let _m: HashMap<String, String> = HashMap::new();
    let _v: Value = json!(null);
}
