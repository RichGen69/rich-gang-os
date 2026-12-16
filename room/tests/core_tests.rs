//! Core behaviour tests, transport-independent. The in-memory transport
//! below is a TEST DOUBLE living only in this test file — production
//! delivery is NATS (`nats.rs`), exercised for real in
//! `jetstream_integration.rs`.

use rich_gang_room::capabilities::Capabilities;
use rich_gang_room::core::{IntentOutcome, IntentTransport, RoomCore, TransportError};
use rich_gang_room::envelope::Envelope;
use rich_gang_room::nats::now_unix;
use rich_gang_room::registry::{OperatorConfig, RefusalCode};
use rich_gang_room::shadow::ShadowLog;
use async_trait::async_trait;
use base64::{engine::general_purpose::STANDARD as B64, Engine};
use ed25519_dalek::SigningKey;
use serde_json::{json, Value};
use std::collections::HashMap;
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::Mutex;
use std::time::{Duration, Instant};

fn key(seed: u8) -> SigningKey {
    SigningKey::from_bytes(&[seed; 32])
}

fn pubkey_b64(k: &SigningKey) -> String {
    B64.encode(k.verifying_key().to_bytes())
}

fn operator_config() -> OperatorConfig {
    let danny_grant = json!({
        "public_key": pubkey_b64(&key(7)),
        "capabilities": Capabilities::danny(),
    });
    let aquarius_grant = json!({
        "public_key": pubkey_b64(&key(9)),
        "capabilities": Capabilities::aquarius(),
    });
    let mut observer_caps = Capabilities::none();
    observer_caps.read_audit_chain = true;
    let observer_grant = json!({
        "public_key": pubkey_b64(&key(11)),
        "capabilities": observer_caps,
    });
    OperatorConfig::from_json_str(
        &json!({
            "agents": {
                "danny": danny_grant,
                "aquarius": aquarius_grant,
                "observer": observer_grant,
            }
        })
        .to_string(),
    )
    .expect("config parses")
}

fn core() -> RoomCore {
    RoomCore::new(operator_config(), key(3))
}

static NONCE: AtomicU64 = AtomicU64::new(1000);
fn nonce() -> String {
    format!("n-{}", NONCE.fetch_add(1, Ordering::SeqCst))
}

fn register_env(k: &SigningKey, id: &str, requested: Capabilities) -> Envelope {
    Envelope::signed(
        k,
        id,
        now_unix(),
        &nonce(),
        "",
        json!({
            "agent_id": id,
            "capabilities": requested,
            "version": "1.0.0",
            "pid_hash": format!("pid-{id}"),
            "public_key": pubkey_b64(k),
        }),
    )
}

async fn register_ok(core: &RoomCore, k: &SigningKey, id: &str, requested: Capabilities) -> Value {
    core.handle_register(&register_env(k, id, requested), now_unix())
        .await
        .unwrap_or_else(|e| panic!("register {id} failed: {} ({})", e.reason, e.code.as_str()))
}

fn intent_env(
    k: &SigningKey,
    from: &str,
    to: &str,
    action: &str,
    capability_required: &str,
) -> Envelope {
    Envelope::signed(
        k,
        from,
        now_unix(),
        &nonce(),
        capability_required,
        json!({
            "to": to,
            "action": action,
            "params": {},
            "capability_required": capability_required,
        }),
    )
}

// ── In-memory transport (test double) ───────────────────────────────────

type Handler = Box<dyn Fn(&[u8]) -> Vec<u8> + Send + Sync>;

#[derive(Default)]
struct InMemoryTransport {
    handlers: Mutex<HashMap<String, Handler>>,
    calls: Mutex<Vec<String>>,
}

impl InMemoryTransport {
    fn on(&self, agent: &str, handler: Handler) {
        self.handlers
            .lock()
            .unwrap()
            .insert(agent.to_string(), handler);
    }
    fn call_count(&self) -> usize {
        self.calls.lock().unwrap().len()
    }
}

#[async_trait]
impl IntentTransport for InMemoryTransport {
    async fn deliver(
        &self,
        agent_id: &str,
        message: &[u8],
        _timeout: Duration,
    ) -> Result<Vec<u8>, TransportError> {
        self.calls.lock().unwrap().push(agent_id.to_string());
        let handlers = self.handlers.lock().unwrap();
        match handlers.get(agent_id) {
            Some(h) => Ok(h(message)),
            None => Err(TransportError::Unavailable(format!(
                "no handler for {agent_id}"
            ))),
        }
    }
}

fn result_handler(result: Value) -> Handler {
    Box::new(move |_msg| {
        serde_json::to_vec(&json!({"status": "result", "result": result})).unwrap()
    })
}

// ── Tests ───────────────────────────────────────────────────────────────

#[tokio::test]
async fn registration_issues_only_operator_granted_capabilities() {
    let c = core();
    // Danny requests his full preset PLUS render_ui, which the operator
    // did not grant him. The Room must issue the intersection only.
    let mut greedy = Capabilities::danny();
    greedy.render_ui = true;
    let reply = register_ok(&c, &key(7), "danny", greedy).await;
    let issued: Capabilities =
        serde_json::from_value(reply["issued_capabilities"].clone()).unwrap();
    assert!(!issued.render_ui, "render_ui must NOT be issued");
    assert!(issued.sign_tx && issued.spend_usdc && issued.execute_halt);
    // …and the escalation attempt must be in the shadow log.
    let kinds: Vec<String> = c
        .shadow_events()
        .await
        .iter()
        .map(|e| e.kind.clone())
        .collect();
    assert!(
        kinds.iter().any(|k| k == "register.escalation_attempt"),
        "escalation attempt must be shadow-logged, got {kinds:?}"
    );
}

#[tokio::test]
async fn rogue_agent_cannot_register() {
    let c = core();
    // "mallory" is not in the operator config at all.
    let env = register_env(&key(42), "mallory", Capabilities::danny());
    let err = c.handle_register(&env, now_unix()).await.unwrap_err();
    assert_eq!(err.code, RefusalCode::NotRegistered);
    // Mallory presenting DANNY's id with mallory's own key: key mismatch.
    let env = register_env(&key(42), "danny", Capabilities::danny());
    let err = c.handle_register(&env, now_unix()).await.unwrap_err();
    assert_eq!(err.code, RefusalCode::Unauthenticated);
}

#[tokio::test]
async fn forged_signature_and_tampered_payload_are_rejected() {
    let c = core();
    register_ok(&c, &key(7), "danny", Capabilities::danny()).await;
    register_ok(&c, &key(9), "aquarius", Capabilities::aquarius()).await;
    let t = InMemoryTransport::default();
    t.on("danny", result_handler(json!({"ok": true})));

    // Forged: aquarius's intent signed with the WRONG key.
    let forged = intent_env(&key(42), "aquarius", "danny", "vault_state", "read_vault");
    let out = c.route_intent(&forged, &t, now_unix(), Duration::from_secs(1)).await;
    match out {
        IntentOutcome::Refusal { code, .. } => assert_eq!(code, RefusalCode::Unauthenticated),
        other => panic!("expected refusal, got {other:?}"),
    }

    // Tampered: valid signature, payload mutated afterwards.
    let mut tampered = intent_env(&key(9), "aquarius", "danny", "vault_state", "read_vault");
    tampered.payload["action"] = json!("spend_everything");
    let out = c.route_intent(&tampered, &t, now_unix(), Duration::from_secs(1)).await;
    match out {
        IntentOutcome::Refusal { code, .. } => assert_eq!(code, RefusalCode::Unauthenticated),
        other => panic!("expected refusal, got {other:?}"),
    }
    assert_eq!(t.call_count(), 0, "nothing may be delivered");
}

#[tokio::test]
async fn replay_and_stale_timestamps_are_rejected() {
    let c = core();
    register_ok(&c, &key(7), "danny", Capabilities::danny()).await;
    register_ok(&c, &key(9), "aquarius", Capabilities::aquarius()).await;
    let t = InMemoryTransport::default();
    t.on("danny", result_handler(json!({"ok": true})));

    let env = intent_env(&key(9), "aquarius", "danny", "vault_state", "read_vault");
    let first = c.route_intent(&env, &t, now_unix(), Duration::from_secs(1)).await;
    assert!(matches!(first, IntentOutcome::Result { .. }), "first send must succeed: {first:?}");
    let second = c.route_intent(&env, &t, now_unix(), Duration::from_secs(1)).await;
    match second {
        IntentOutcome::Refusal { code, reason, .. } => {
            assert_eq!(code, RefusalCode::Unauthenticated);
            assert!(reason.contains("replayed"), "reason should name replay: {reason}");
        }
        other => panic!("expected replay refusal, got {other:?}"),
    }

    // Stale: properly signed, but an hour old.
    let stale = Envelope::signed(
        &key(9),
        "aquarius",
        now_unix() - 3600,
        &nonce(),
        "read_vault",
        json!({"to": "danny", "action": "vault_state", "params": {}, "capability_required": "read_vault"}),
    );
    let out = c.route_intent(&stale, &t, now_unix(), Duration::from_secs(1)).await;
    match out {
        IntentOutcome::Refusal { code, .. } => assert_eq!(code, RefusalCode::Unauthenticated),
        other => panic!("expected stale refusal, got {other:?}"),
    }
}

#[tokio::test]
async fn capability_denial_refuses_before_delivery() {
    let c = core();
    register_ok(&c, &key(7), "danny", Capabilities::danny()).await;
    register_ok(&c, &key(9), "aquarius", Capabilities::aquarius()).await;
    let t = InMemoryTransport::default();
    t.on("danny", result_handler(json!({"ok": true})));
    // Danny does NOT hold render_ui.
    let env = intent_env(&key(9), "aquarius", "danny", "render", "render_ui");
    let out = c.route_intent(&env, &t, now_unix(), Duration::from_secs(1)).await;
    match out {
        IntentOutcome::Refusal { code, audit_ref, .. } => {
            assert_eq!(code, RefusalCode::CapabilityNotHeld);
            assert!(audit_ref.is_some(), "refusal must be shadow-logged");
        }
        other => panic!("expected capability refusal, got {other:?}"),
    }
    assert_eq!(t.call_count(), 0);
}

#[tokio::test]
async fn intent_round_trip_and_target_refusal_propagate() {
    let c = core();
    register_ok(&c, &key(7), "danny", Capabilities::danny()).await;
    register_ok(&c, &key(9), "aquarius", Capabilities::aquarius()).await;
    let t = InMemoryTransport::default();
    t.on(
        "danny",
        Box::new(|msg| {
            let v: Value = serde_json::from_slice(msg).unwrap();
            let action = v["envelope"]["payload"]["action"].as_str().unwrap_or("");
            if action == "self_destruct" {
                serde_json::to_vec(&json!({
                    "status": "refusal", "refusal_code": "TARGET_REFUSED",
                    "reason": "I don't do that."
                }))
                .unwrap()
            } else {
                serde_json::to_vec(&json!({
                    "status": "result",
                    "result": {"balance": 0, "sweepable": 0}
                }))
                .unwrap()
            }
        }),
    );

    let env = intent_env(&key(9), "aquarius", "danny", "vault_state", "read_vault");
    let out = c.route_intent(&env, &t, now_unix(), Duration::from_secs(1)).await;
    match out {
        IntentOutcome::Result { result, from, .. } => {
            assert_eq!(from, "danny");
            assert_eq!(result["balance"], 0);
        }
        other => panic!("expected result, got {other:?}"),
    }

    let env = intent_env(&key(9), "aquarius", "danny", "self_destruct", "read_vault");
    let out = c.route_intent(&env, &t, now_unix(), Duration::from_secs(1)).await;
    match out {
        IntentOutcome::Refusal { code, reason, .. } => {
            assert_eq!(code, RefusalCode::TargetRefused);
            assert_eq!(reason, "I don't do that.");
        }
        other => panic!("expected target refusal, got {other:?}"),
    }
}

#[tokio::test]
async fn heartbeat_timeout_reaps_agent_and_blocks_intents() {
    let c = core();
    register_ok(&c, &key(7), "danny", Capabilities::danny()).await;
    register_ok(&c, &key(9), "aquarius", Capabilities::aquarius()).await;
    // Heartbeat from danny works while fresh.
    let hb = Envelope::signed(
        &key(7),
        "danny",
        now_unix(),
        &nonce(),
        "",
        json!({"agent_id": "danny", "current_task": "idle"}),
    );
    c.handle_heartbeat("danny", &hb, now_unix()).await.unwrap();
    assert!(c.agent_online("danny").await);
    // 16 seconds pass with no heartbeat → reaped.
    let reaped = c
        .reap_stale(Instant::now() + Duration::from_secs(16), now_unix())
        .await;
    assert!(reaped.contains(&"danny".to_string()), "reaped: {reaped:?}");
    assert!(!c.agent_online("danny").await);
    // Intents to the dead agent are refused as unavailable.
    let t = InMemoryTransport::default();
    let env = intent_env(&key(9), "aquarius", "danny", "vault_state", "read_vault");
    let out = c.route_intent(&env, &t, now_unix(), Duration::from_secs(1)).await;
    match out {
        IntentOutcome::Refusal { code, .. } => assert_eq!(code, RefusalCode::AgentUnavailable),
        other => panic!("expected unavailable refusal, got {other:?}"),
    }
}

#[tokio::test]
async fn halt_flow_executes_and_requires_capability() {
    let c = core();
    register_ok(&c, &key(7), "danny", Capabilities::danny()).await;
    register_ok(&c, &key(9), "aquarius", Capabilities::aquarius()).await;
    let mut observer_caps = Capabilities::none();
    observer_caps.read_audit_chain = true;
    register_ok(&c, &key(11), "observer", observer_caps).await;

    let t = InMemoryTransport::default();
    t.on(
        "danny",
        Box::new(|msg| {
            // Halt commands arrive as a Room-signed envelope.
            let v: Value = serde_json::from_slice(msg).unwrap();
            assert_eq!(v["payload"]["command"], "execute_halt");
            serde_json::to_vec(&json!({
                "status": "executed", "by": "danny", "tx_hash": null, "block": null
            }))
            .unwrap()
        }),
    );

    // Observer lacks request_halt → refused before any delivery.
    let env = Envelope::signed(
        &key(11),
        "observer",
        now_unix(),
        &nonce(),
        "request_halt",
        json!({"from": "observer", "reason": "test", "urgency": "high"}),
    );
    let err = c
        .handle_halt_request(&env, &t, now_unix(), Duration::from_secs(1))
        .await
        .unwrap_err();
    assert_eq!(err.code, RefusalCode::CapabilityNotHeld);
    assert_eq!(t.call_count(), 0);

    // Aquarius holds request_halt → executes via Danny.
    let env = Envelope::signed(
        &key(9),
        "aquarius",
        now_unix(),
        &nonce(),
        "request_halt",
        json!({"from": "aquarius", "reason": "operator drill", "urgency": "high"}),
    );
    let executed = c
        .handle_halt_request(&env, &t, now_unix(), Duration::from_secs(1))
        .await
        .unwrap();
    assert_eq!(executed["by"], "danny");
    let kinds: Vec<String> = c.shadow_events().await.iter().map(|e| e.kind.clone()).collect();
    assert!(kinds.iter().any(|k| k == "halt.request"));
    assert!(kinds.iter().any(|k| k == "halt.executed"));
}

#[tokio::test]
async fn state_publication_follows_trust_boundaries() {
    let c = core();
    register_ok(&c, &key(7), "danny", Capabilities::danny()).await;
    register_ok(&c, &key(9), "aquarius", Capabilities::aquarius()).await;

    let vault_state = json!({"balance": 0, "sweepable": 0, "paused": false});
    // Aquarius may NOT publish vault state (no spend authority).
    let env = Envelope::signed(&key(9), "aquarius", now_unix(), &nonce(), "", vault_state.clone());
    let err = c.handle_state("room.state.vault", &env, now_unix()).await.unwrap_err();
    assert_eq!(err.code, RefusalCode::CapabilityNotHeld);
    // Danny may.
    let env = Envelope::signed(&key(7), "danny", now_unix(), &nonce(), "", vault_state.clone());
    c.handle_state("room.state.vault", &env, now_unix()).await.unwrap();
    // Voice state: Danny may not, Aquarius may.
    let voice_state = json!({"livekit_room": "local-only", "avatar_active": false});
    let env = Envelope::signed(&key(7), "danny", now_unix(), &nonce(), "", voice_state.clone());
    assert!(c.handle_state("room.state.voice", &env, now_unix()).await.is_err());
    let env = Envelope::signed(&key(9), "aquarius", now_unix(), &nonce(), "", voice_state);
    c.handle_state("room.state.voice", &env, now_unix()).await.unwrap();

    let snap = c.state_snapshot().await;
    assert_eq!(snap["room.state.vault"]["balance"], 0);
    assert!(snap.contains_key("room.state.voice"));
}

#[tokio::test]
async fn shadow_chain_verifies_and_tamper_is_pinpointed() {
    let c = core();
    register_ok(&c, &key(7), "danny", Capabilities::danny()).await;
    register_ok(&c, &key(9), "aquarius", Capabilities::aquarius()).await;
    let t = InMemoryTransport::default();
    t.on("danny", result_handler(json!({"ok": true})));
    let env = intent_env(&key(9), "aquarius", "danny", "vault_state", "read_vault");
    let _ = c.route_intent(&env, &t, now_unix(), Duration::from_secs(1)).await;

    assert!(c.shadow_verify().await.is_ok(), "chain must verify");
    let mut events = c.shadow_events().await;
    assert!(events.len() >= 4, "expected several events, got {}", events.len());
    // Tamper with the payload hash of event 2 → verification fails AT seq 2.
    events[2].payload_hash = "f".repeat(64);
    assert_eq!(ShadowLog::verify_events(&events), Err(2));
    // Tamper with a later link → fails at that link.
    let mut events2 = c.shadow_events().await;
    let last = events2.len() - 1;
    events2[last].prev_hash = "0".repeat(64);
    assert_eq!(ShadowLog::verify_events(&events2), Err(last as u64));
}
