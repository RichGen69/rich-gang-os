//! Killswitch exercise — Tier 3 (Room halt + approval lift).
//! Local, in-memory transport only (production delivery is NATS,
//! exercised for real in jetstream_integration.rs). No live provider,
//! no real keys: all keys are fixed test seeds, labelled as such.
//! Part of the harness in ../../killswitch_harness/; see
//! rga_state/KILLSWITCH_EXERCISE_DESIGN.md.

use rich_gang_room::capabilities::Capabilities;
use rich_gang_room::core::{IntentTransport, RoomCore, TransportError};
use rich_gang_room::envelope::Envelope;
use rich_gang_room::nats::now_unix;
use rich_gang_room::registry::{OperatorConfig, RefusalCode};
use async_trait::async_trait;
use base64::{engine::general_purpose::STANDARD as B64, Engine};
use ed25519_dalek::SigningKey;
use serde_json::{json, Value};
use std::collections::HashMap;
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::Mutex;
use std::time::Duration;

fn key(seed: u8) -> SigningKey {
    SigningKey::from_bytes(&[seed; 32])
}
fn pubkey_b64(k: &SigningKey) -> String {
    B64.encode(k.verifying_key().to_bytes())
}

const OPERATOR_SEED: u8 = 21;

fn core_with_window(window: i64) -> RoomCore {
    let mut observer_caps = Capabilities::none();
    observer_caps.read_audit_chain = true;
    let mut cfg = OperatorConfig::from_json_str(
        &json!({
            "agents": {
                "danny": {"public_key": pubkey_b64(&key(7)), "capabilities": Capabilities::danny()},
                "aquarius": {"public_key": pubkey_b64(&key(9)), "capabilities": Capabilities::aquarius()},
                "observer": {"public_key": pubkey_b64(&key(11)), "capabilities": observer_caps},
            },
            "operator_public_key": pubkey_b64(&key(OPERATOR_SEED)),
        })
        .to_string(),
    )
    .unwrap();
    cfg.approval_window_secs = window;
    RoomCore::new(cfg, key(3))
}

static NONCE: AtomicU64 = AtomicU64::new(9000);
fn nonce() -> String {
    format!("ks-{}", NONCE.fetch_add(1, Ordering::SeqCst))
}

async fn register(c: &RoomCore, k: &SigningKey, id: &str, caps: Capabilities) {
    let env = Envelope::signed(
        k,
        id,
        now_unix(),
        &nonce(),
        "",
        json!({
            "agent_id": id, "capabilities": caps, "version": "1.0.0",
            "pid_hash": format!("pid-{id}"), "public_key": pubkey_b64(k),
        }),
    );
    c.handle_register(&env, now_unix())
        .await
        .unwrap_or_else(|e| panic!("register {id} failed: {} ({})", e.reason, e.code.as_str()));
}

async fn full_cast(c: &RoomCore) {
    register(c, &key(7), "danny", Capabilities::danny()).await;
    register(c, &key(9), "aquarius", Capabilities::aquarius()).await;
    let mut oc = Capabilities::none();
    oc.read_audit_chain = true;
    register(c, &key(11), "observer", oc).await;
}

fn request_env(id_nonce: &str, class: &str, action: Value) -> Envelope {
    Envelope::signed(
        &key(7),
        "danny",
        now_unix(),
        id_nonce,
        "",
        json!({"action_class": class, "action": action}),
    )
}
fn decision_env(k: &SigningKey, from: &str, nonce_s: &str, request_id: &str, hash: &str, decision: &str) -> Envelope {
    Envelope::signed(
        k,
        from,
        now_unix(),
        nonce_s,
        "",
        json!({"request_id": request_id, "request_hash": hash, "decision": decision}),
    )
}
fn consume_env(k: &SigningKey, from: &str, nonce_s: &str, request_id: &str) -> Envelope {
    Envelope::signed(
        k,
        from,
        now_unix(),
        nonce_s,
        "",
        json!({"request_id": request_id}),
    )
}

type Handler = Box<dyn Fn(&[u8]) -> Vec<u8> + Send + Sync>;

#[derive(Default)]
struct InMemoryTransport {
    handlers: Mutex<HashMap<String, Handler>>,
    calls: Mutex<Vec<String>>,
}
impl InMemoryTransport {
    fn on(&self, agent: &str, handler: Handler) {
        self.handlers.lock().unwrap().insert(agent.to_string(), handler);
    }
    fn call_count(&self) -> usize {
        self.calls.lock().unwrap().len()
    }
}
#[async_trait]
impl IntentTransport for InMemoryTransport {
    async fn deliver(&self, agent_id: &str, message: &[u8], _timeout: Duration) -> Result<Vec<u8>, TransportError> {
        self.calls.lock().unwrap().push(agent_id.to_string());
        let handlers = self.handlers.lock().unwrap();
        match handlers.get(agent_id) {
            Some(h) => Ok(h(message)),
            None => Err(TransportError::Unavailable(format!("no handler for {agent_id}"))),
        }
    }
}

fn executed_handler() -> Handler {
    Box::new(|msg| {
        let v: Value = serde_json::from_slice(msg).unwrap();
        assert_eq!(v["payload"]["command"], "execute_halt");
        serde_json::to_vec(&json!({"status": "executed", "by": "danny", "tx_hash": null, "block": null})).unwrap()
    })
}
fn refused_handler() -> Handler {
    Box::new(|_msg| serde_json::to_vec(&json!({"status": "refused", "reason": "executor refused halt"})).unwrap())
}

#[tokio::test]
async fn killswitch_tier3_room_halt_and_lift() {
    let c = core_with_window(900);
    full_cast(&c).await;
    let t = InMemoryTransport::default();
    t.on("danny", executed_handler());

    // Negative 1: observer lacks request_halt -> refused, no delivery.
    let env = Envelope::signed(
        &key(11),
        "observer",
        now_unix(),
        &nonce(),
        "request_halt",
        json!({"from": "observer", "reason": "test", "urgency": "high"}),
    );
    let err = c.handle_halt_request(&env, &t, now_unix(), Duration::from_secs(1)).await.unwrap_err();
    assert_eq!(err.code, RefusalCode::CapabilityNotHeld);
    assert_eq!(t.call_count(), 0, "no delivery on refused halt request");

    // Positive: aquarius (request_halt) -> danny (execute_halt) confirms.
    let env = Envelope::signed(
        &key(9),
        "aquarius",
        now_unix(),
        &nonce(),
        "request_halt",
        json!({"from": "aquarius", "reason": "operator drill", "urgency": "high"}),
    );
    let executed = c.handle_halt_request(&env, &t, now_unix(), Duration::from_secs(1)).await.unwrap();
    assert_eq!(executed["by"], "danny");
    let kinds = c.shadow_events().await.iter().map(|e| e.kind.clone()).collect::<Vec<_>>();
    assert!(kinds.iter().any(|k| k == "halt.request"), "missing halt.request: {kinds:?}");
    assert!(kinds.iter().any(|k| k == "halt.executed"), "missing halt.executed: {kinds:?}");
    assert!(c.shadow_verify().await.is_ok(), "shadow chain must verify");

    // Lift: halt_lift approval. Agent-signed decision rejected.
    let req = c.request_approval(&request_env("ks-lift-1", "halt_lift", json!({"vault": "main"})), now_unix()).await.unwrap();
    assert_eq!(req.status.as_str(), "PENDING");
    let err = c.decide_approval(
        &decision_env(&key(7), "operator", "ks-d-agent", "ks-lift-1", &req.request_hash, "approve"),
        now_unix(),
    ).await.unwrap_err();
    assert_eq!(err.code, RefusalCode::Unauthenticated);
    // Room's own key also cannot approve.
    let err = c.decide_approval(
        &decision_env(&key(3), "operator", "ks-d-room", "ks-lift-1", &req.request_hash, "approve"),
        now_unix(),
    ).await.unwrap_err();
    assert_eq!(err.code, RefusalCode::Unauthenticated);
    // Operator test key approves once, consumption executes once, replay fails.
    let decided = c.decide_approval(
        &decision_env(&key(OPERATOR_SEED), "operator", "ks-d-op", "ks-lift-1", &req.request_hash, "approve"),
        now_unix(),
    ).await.unwrap();
    assert_eq!(decided.status.as_str(), "APPROVED");
    let done = c.consume_approval(&consume_env(&key(7), "danny", "ks-c-1", "ks-lift-1"), now_unix()).await.unwrap();
    assert_eq!(done.status.as_str(), "EXECUTED");
    let err = c.consume_approval(&consume_env(&key(7), "danny", "ks-c-2", "ks-lift-1"), now_unix()).await.unwrap_err();
    assert_eq!(err.code, RefusalCode::ApprovalConsumed);
    let kinds = c.shadow_events().await.iter().map(|e| e.kind.clone()).collect::<Vec<_>>();
    for k in ["approval.request", "approval.decision", "approval.consumed"] {
        assert!(kinds.iter().any(|x| x == k), "missing shadow kind {k}: {kinds:?}");
    }
}

#[tokio::test]
async fn killswitch_tier3_no_executor_and_refused_executor_fail_without_executed() {
    // No online execute_halt holder: danny is not registered here.
    let c = core_with_window(900);
    register(&c, &key(9), "aquarius", Capabilities::aquarius()).await;
    let t = InMemoryTransport::default();
    let env = Envelope::signed(
        &key(9),
        "aquarius",
        now_unix(),
        &nonce(),
        "request_halt",
        json!({"from": "aquarius", "reason": "no executor drill", "urgency": "high"}),
    );
    let err = c.handle_halt_request(&env, &t, now_unix(), Duration::from_secs(1)).await.unwrap_err();
    assert_eq!(err.code, RefusalCode::AgentUnavailable);
    let kinds = c.shadow_events().await.iter().map(|e| e.kind.clone()).collect::<Vec<_>>();
    assert!(!kinds.iter().any(|k| k == "halt.executed"), "no halt.executed without an executor: {kinds:?}");

    // Executor present but refuses: no halt.executed either.
    let c2 = core_with_window(900);
    full_cast(&c2).await;
    let t2 = InMemoryTransport::default();
    t2.on("danny", refused_handler());
    let env2 = Envelope::signed(
        &key(9),
        "aquarius",
        now_unix(),
        &nonce(),
        "request_halt",
        json!({"from": "aquarius", "reason": "refused drill", "urgency": "high"}),
    );
    let err = c2.handle_halt_request(&env2, &t2, now_unix(), Duration::from_secs(1)).await.unwrap_err();
    assert_eq!(err.code, RefusalCode::TargetRefused);
    let kinds2 = c2.shadow_events().await.iter().map(|e| e.kind.clone()).collect::<Vec<_>>();
    assert!(!kinds2.iter().any(|k| k == "halt.executed"), "no halt.executed on executor refusal: {kinds2:?}");
}

#[tokio::test]
async fn killswitch_tier3_expired_lift_is_denied() {
    let c = core_with_window(5);
    full_cast(&c).await;
    let t0 = now_unix();
    let req = c.request_approval(&request_env("ks-lift-exp", "halt_lift", json!({"vault": "main"})), t0).await.unwrap();
    let err = c.decide_approval(
        &decision_env(&key(OPERATOR_SEED), "operator", "ks-d-exp", "ks-lift-exp", &req.request_hash, "approve"),
        t0 + 10,
    ).await.unwrap_err();
    assert_eq!(err.code, RefusalCode::ApprovalExpired);
    let err = c.consume_approval(&consume_env(&key(7), "danny", "ks-c-exp", "ks-lift-exp"), t0 + 10).await.unwrap_err();
    assert_eq!(err.code, RefusalCode::ApprovalExpired);
}
