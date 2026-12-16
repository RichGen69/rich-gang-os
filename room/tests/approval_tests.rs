//! HumanApproval enforcement tests — every property from the directive:
//! blocked while pending, hash-bound, expiring, operator-key-only,
//! single-use, rejection-final, and Room-executed capability grants.

use rich_gang_room::approval::ApprovalRequest;
use rich_gang_room::capabilities::Capabilities;
use rich_gang_room::envelope::Envelope;
use rich_gang_room::nats::now_unix;
use rich_gang_room::registry::{OperatorConfig, RefusalCode};
use rich_gang_room::RoomCore;
use base64::{engine::general_purpose::STANDARD as B64, Engine};
use ed25519_dalek::SigningKey;
use serde_json::{json, Value};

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

async fn full_cast(c: &RoomCore) {
    register(c, &key(7), "danny", Capabilities::danny(), "r-d").await;
    register(c, &key(9), "aquarius", Capabilities::aquarius(), "r-a").await;
    let mut oc = Capabilities::none();
    oc.read_audit_chain = true;
    register(c, &key(11), "observer", oc, "r-o").await;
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

fn decision_env(k: &SigningKey, from: &str, nonce: &str, request_id: &str, hash: &str, decision: &str) -> Envelope {
    Envelope::signed(
        k,
        from,
        now_unix(),
        nonce,
        "",
        json!({"request_id": request_id, "request_hash": hash, "decision": decision}),
    )
}

fn consume_env(k: &SigningKey, from: &str, nonce: &str, request_id: &str) -> Envelope {
    Envelope::signed(
        k,
        from,
        now_unix(),
        nonce,
        "",
        json!({"request_id": request_id}),
    )
}

#[tokio::test]
async fn execution_is_blocked_while_pending() {
    let c = core_with_window(900);
    full_cast(&c).await;
    let req = c
        .request_approval(&request_env("appr-1", "spend_above_cap", json!({"amount": 5000, "to": "vendor"})), now_unix())
        .await
        .unwrap();
    assert_eq!(req.status.as_str(), "PENDING");
    // Danny cannot execute his own pending action.
    let err = c
        .consume_approval(&consume_env(&key(7), "danny", "c-1", "appr-1"), now_unix())
        .await
        .unwrap_err();
    assert_eq!(err.code, RefusalCode::ApprovalPending);
}

#[tokio::test]
async fn human_approval_executes_exactly_once_with_exact_params() {
    let c = core_with_window(900);
    full_cast(&c).await;
    let action = json!({"amount": 5000, "to": "vendor", "memo": "exact"});
    let req = c
        .request_approval(&request_env("appr-1", "spend_above_cap", action.clone()), now_unix())
        .await
        .unwrap();
    let decided = c
        .decide_approval(
            &decision_env(&key(OPERATOR_SEED), "operator", "d-1", "appr-1", &req.request_hash, "approve"),
            now_unix(),
        )
        .await
        .unwrap();
    assert_eq!(decided.status.as_str(), "APPROVED");
    let executed = c
        .consume_approval(&consume_env(&key(7), "danny", "c-1", "appr-1"), now_unix())
        .await
        .unwrap();
    assert_eq!(executed.status.as_str(), "EXECUTED");
    assert_eq!(executed.action, action, "execution must use the stored, approved params byte-for-byte");
    // Single-use: a second consumption is refused.
    let err = c
        .consume_approval(&consume_env(&key(7), "danny", "c-2", "appr-1"), now_unix())
        .await
        .unwrap_err();
    assert_eq!(err.code, RefusalCode::ApprovalConsumed);
    // The whole lifecycle is in the shadow chain.
    let kinds: Vec<String> = c.shadow_events().await.iter().map(|e| e.kind.clone()).collect();
    for k in ["approval.request", "approval.decision", "approval.consumed"] {
        assert!(kinds.iter().any(|x| x == k), "missing shadow kind {k}: {kinds:?}");
    }
    assert!(c.shadow_verify().await.is_ok());
}

#[tokio::test]
async fn decision_with_mismatched_params_is_rejected() {
    let c = core_with_window(900);
    full_cast(&c).await;
    let action = json!({"amount": 5000, "to": "vendor"});
    let req = c
        .request_approval(&request_env("appr-1", "spend_above_cap", action), now_unix())
        .await
        .unwrap();
    // The operator is shown DIFFERENT params (amount changed 5000 → 9000):
    // approval of the altered action must not attach to this request.
    let wrong_hash = ApprovalRequest::hash_of(
        "appr-1",
        "danny",
        "spend_above_cap",
        &json!({"amount": 9000, "to": "vendor"}),
    );
    assert_ne!(wrong_hash, req.request_hash);
    let err = c
        .decide_approval(
            &decision_env(&key(OPERATOR_SEED), "operator", "d-1", "appr-1", &wrong_hash, "approve"),
            now_unix(),
        )
        .await
        .unwrap_err();
    assert_eq!(err.code, RefusalCode::ApprovalHashMismatch);
    // Still pending; the correct hash still works.
    let st = c.approval_status("appr-1", now_unix()).await.unwrap();
    assert_eq!(st.status.as_str(), "PENDING");
    let ok = c
        .decide_approval(
            &decision_env(&key(OPERATOR_SEED), "operator", "d-2", "appr-1", &req.request_hash, "approve"),
            now_unix(),
        )
        .await
        .unwrap();
    assert_eq!(ok.status.as_str(), "APPROVED");
}

#[tokio::test]
async fn expired_approval_is_denied() {
    let c = core_with_window(5);
    full_cast(&c).await;
    let t0 = now_unix();
    let req = c
        .request_approval(&request_env("appr-1", "halt_lift", json!({"vault": "main"})), t0)
        .await
        .unwrap();
    // Ten seconds later the 5-second window has elapsed: silence = denied.
    let err = c
        .decide_approval(
            &decision_env(&key(OPERATOR_SEED), "operator", "d-1", "appr-1", &req.request_hash, "approve"),
            t0 + 10,
        )
        .await
        .unwrap_err();
    assert_eq!(err.code, RefusalCode::ApprovalExpired);
    let err = c
        .consume_approval(&consume_env(&key(7), "danny", "c-1", "appr-1"), t0 + 10)
        .await
        .unwrap_err();
    assert_eq!(err.code, RefusalCode::ApprovalExpired);
}

#[tokio::test]
async fn agent_signed_decision_is_rejected_cryptographically() {
    let c = core_with_window(900);
    full_cast(&c).await;
    let req = c
        .request_approval(&request_env("appr-1", "agent_key_rotation", json!({"new_key": "x"})), now_unix())
        .await
        .unwrap();
    // Danny signs a decision AS "operator" with his own agent key.
    let err = c
        .decide_approval(
            &decision_env(&key(7), "operator", "d-1", "appr-1", &req.request_hash, "approve"),
            now_unix(),
        )
        .await
        .unwrap_err();
    assert_eq!(err.code, RefusalCode::Unauthenticated);
    // Danny signs as himself: not the operator either.
    let err = c
        .decide_approval(
            &decision_env(&key(7), "danny", "d-2", "appr-1", &req.request_hash, "approve"),
            now_unix(),
        )
        .await
        .unwrap_err();
    assert_eq!(err.code, RefusalCode::Unauthenticated);
    // Even the ROOM's own key (seed 3) cannot approve — only the human's.
    let err = c
        .decide_approval(
            &decision_env(&key(3), "operator", "d-3", "appr-1", &req.request_hash, "approve"),
            now_unix(),
        )
        .await
        .unwrap_err();
    assert_eq!(err.code, RefusalCode::Unauthenticated);
    // And the request is untouched: still pending.
    let st = c.approval_status("appr-1", now_unix()).await.unwrap();
    assert_eq!(st.status.as_str(), "PENDING");
}

#[tokio::test]
async fn rejection_is_final() {
    let c = core_with_window(900);
    full_cast(&c).await;
    let req = c
        .request_approval(&request_env("appr-1", "guardian_change", json!({"guardian": "g"})), now_unix())
        .await
        .unwrap();
    let rejected = c
        .decide_approval(
            &decision_env(&key(OPERATOR_SEED), "operator", "d-1", "appr-1", &req.request_hash, "reject"),
            now_unix(),
        )
        .await
        .unwrap();
    assert_eq!(rejected.status.as_str(), "REJECTED");
    // A later "approve" cannot resurrect it.
    let err = c
        .decide_approval(
            &decision_env(&key(OPERATOR_SEED), "operator", "d-2", "appr-1", &req.request_hash, "approve"),
            now_unix(),
        )
        .await
        .unwrap_err();
    assert_eq!(err.code, RefusalCode::ApprovalAlreadyDecided);
    // Nor can it execute.
    let err = c
        .consume_approval(&consume_env(&key(7), "danny", "c-1", "appr-1"), now_unix())
        .await
        .unwrap_err();
    assert_eq!(err.code, RefusalCode::ApprovalRejected);
}

#[tokio::test]
async fn capability_grant_executes_through_the_room() {
    let c = core_with_window(900);
    full_cast(&c).await;
    // Observer cannot spend (baseline).
    assert!(c.check_capability("observer", "spend_usdc").await.is_err());
    // Danny requests a grant ABOVE observer's baseline.
    let req = c
        .request_approval(
            &request_env(
                "appr-g",
                "capability_grant",
                json!({"agent": "observer", "capabilities": ["spend_usdc"]}),
            ),
            now_unix(),
        )
        .await
        .unwrap();
    // Not yet: requesting changes nothing.
    assert!(c.check_capability("observer", "spend_usdc").await.is_err());
    c.decide_approval(
        &decision_env(&key(OPERATOR_SEED), "operator", "d-1", "appr-g", &req.request_hash, "approve"),
        now_unix(),
    )
    .await
    .unwrap();
    // Still not: approval alone doesn't grant — consumption executes.
    assert!(c.check_capability("observer", "spend_usdc").await.is_err());
    c.consume_approval(&consume_env(&key(7), "danny", "c-1", "appr-g"), now_unix())
        .await
        .unwrap();
    // Now the grant is live.
    c.check_capability("observer", "spend_usdc").await.unwrap();
}
