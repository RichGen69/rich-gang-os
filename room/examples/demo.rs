//! LIVE DEMO — The Room running end-to-end against a real nats-server.
//!
//! Run via scripts/run_demo.sh (starts nats-server -js, runs this, stops).
//! Every step is a real check over the real wire; the demo exits non-zero
//! if any step fails and prints `DEMO RESULT: PASS` only if all pass.
//!
//! Steps: rogue registration refused · greedy registration issued only
//! operator-granted caps · heartbeats · state trust boundaries · signed
//! intent round-trip · over-capability refusal · forged signature rejected
//! · replay rejected · human approval lifecycle over the wire (pending
//! blocks execution, agent-forged decision rejected, operator approval
//! executes exactly once) · halt executes + broadcasts · D6 triggers fire
//! ONLY on the declared kind · shadow chain verifies in memory AND from
//! the JetStream copy · tamper pinpointed.

use futures_util::StreamExt;
use rich_gang_room::capabilities::Capabilities;
use rich_gang_room::client::AgentClient;
use rich_gang_room::envelope::Envelope;
use rich_gang_room::nats::{now_unix, RoomServer};
use rich_gang_room::registry::OperatorConfig;
use rich_gang_room::shadow::ShadowLog;
use rich_gang_room::RoomCore;
use base64::{engine::general_purpose::STANDARD as B64, Engine};
use ed25519_dalek::SigningKey;
use serde_json::{json, Value};
use std::sync::atomic::{AtomicUsize, Ordering};
use std::sync::Arc;
use std::time::Duration;

fn key(seed: u8) -> SigningKey {
    SigningKey::from_bytes(&[seed; 32])
}

static CHECKS: AtomicUsize = AtomicUsize::new(0);

macro_rules! check {
    ($cond:expr, $label:expr) => {
        if $cond {
            CHECKS.fetch_add(1, Ordering::SeqCst);
            println!("DEMO OK: {}", $label);
        } else {
            println!("DEMO FAIL: {}", $label);
            std::process::exit(1);
        }
    };
}

#[tokio::main]
async fn main() -> Result<(), Box<dyn std::error::Error + Send + Sync>> {
    let started = std::time::Instant::now();
    let url = std::env::var("NATS_URL").unwrap_or_else(|_| "nats://127.0.0.1:4222".to_string());
    println!("DEMO: connecting to {url}");

    let danny_key = key(7);
    let aqua_key = key(9);
    let operator_key = key(21);
    let cfg = OperatorConfig::from_json_str(
        &json!({
            "agents": {
                "danny": {"public_key": B64.encode(danny_key.verifying_key().to_bytes()), "capabilities": Capabilities::danny()},
                "aquarius": {"public_key": B64.encode(aqua_key.verifying_key().to_bytes()), "capabilities": Capabilities::aquarius()},
            },
            "operator_public_key": B64.encode(operator_key.verifying_key().to_bytes()),
            "trigger_kinds": ["halt.executed"],
        })
        .to_string(),
    )?;
    let server = RoomServer::start(RoomCore::new(cfg, key(3)), &url).await?;
    println!("DEMO: Room server up ({} tasks)", server.task_count());
    tokio::time::sleep(Duration::from_millis(200)).await;

    // Trigger watcher (D6): collects everything on room.triggers.
    let raw = async_nats::connect(&url).await?;
    let triggers = Arc::new(tokio::sync::Mutex::new(Vec::<Value>::new()));
    {
        let mut sub = raw.subscribe("room.triggers".to_string()).await?;
        let bag = triggers.clone();
        tokio::spawn(async move {
            while let Some(msg) = sub.next().await {
                if let Ok(v) = serde_json::from_slice::<Value>(&msg.payload) {
                    bag.lock().await.push(v);
                }
            }
        });
    }
    // Halt broadcast watcher.
    let halt_seen = Arc::new(tokio::sync::Mutex::new(Vec::<Value>::new()));
    {
        let mut sub = raw.subscribe("room.system.halt.executed".to_string()).await?;
        let bag = halt_seen.clone();
        tokio::spawn(async move {
            while let Some(msg) = sub.next().await {
                if let Ok(v) = serde_json::from_slice::<Value>(&msg.payload) {
                    bag.lock().await.push(v);
                }
            }
        });
    }

    // 1 — Rogue agent (not in operator config) cannot register.
    let mut mallory = AgentClient::connect(&url, "mallory", key(42)).await?;
    let reply = mallory.register(Capabilities::danny(), "1.0.0").await?;
    check!(reply["refusal_code"] == "NOT_REGISTERED", format!("rogue registration refused: {}", reply["refusal_code"]));

    // 2 — Danny registers greedy (asks for render_ui too): issued = granted only.
    let mut danny = AgentClient::connect(&url, "danny", danny_key).await?;
    let mut greedy = Capabilities::danny();
    greedy.render_ui = true;
    let reply = danny.register(greedy, "1.0.0").await?;
    check!(
        reply["issued_capabilities"]["render_ui"] == false && reply["issued_capabilities"]["sign_tx"] == true,
        "greedy registration issued exactly the operator-granted set (render_ui NOT issued)"
    );

    // 3 — Aquarius registers.
    let mut aqua = AgentClient::connect(&url, "aquarius", aqua_key).await?;
    let reply = aqua.register(Capabilities::aquarius(), "1.0.0").await?;
    check!(reply.get("issued_capabilities").is_some(), "aquarius registered");

    // Danny inbox: results for intents, execution for halt commands.
    let mut inbox = danny.inbox().await?;
    let danny_pub = danny.client().clone();
    let inbox_task = tokio::spawn(async move {
        while let Some(msg) = inbox.next().await {
            let v: Value = serde_json::from_slice(&msg.payload).unwrap_or(Value::Null);
            if let Some(reply) = &msg.reply {
                let payload = if v["payload"]["command"] == "execute_halt" {
                    json!({"status": "executed", "by": "danny", "tx_hash": null, "block": null})
                } else {
                    json!({"status": "result", "result": {"balance": 0, "sweepable": 0}})
                };
                let _ = danny_pub
                    .publish(reply.clone(), serde_json::to_vec(&payload).unwrap().into())
                    .await;
            }
        }
    });

    // 4 — Heartbeats flow.
    danny.heartbeat("idle").await?;
    aqua.heartbeat("demo").await?;
    // Heartbeats also land asynchronously; poll until Danny shows online
    // (same race class as step 5's state wait) instead of a fixed sleep.
    let deadline = std::time::Instant::now() + Duration::from_secs(5);
    while !server.core.agent_online("danny").await && std::time::Instant::now() < deadline {
        tokio::time::sleep(Duration::from_millis(50)).await;
    }
    check!(server.core.agent_online("danny").await, "heartbeats accepted, danny online");

    // 5 — State trust boundaries: danny's vault state lands, aquarius's is rejected.
    danny.publish_state("room.state.vault", json!({"balance": 0, "sweepable": 0})).await?;
    aqua.publish_state("room.state.vault", json!({"balance": 999999})).await?;
    // State publication travels over NATS and lands asynchronously; wait for
    // it to appear instead of trusting a fixed sleep. The fixed 250 ms wait
    // raced the handler on 2026-11-15 and the demo panicked indexing a key
    // that had not landed yet. Poll up to 5 s; a missing key now fails the
    // check cleanly (DEMO FAIL) instead of panicking.
    let mut snap = server.core.state_snapshot().await;
    let deadline = std::time::Instant::now() + Duration::from_secs(5);
    while !snap.contains_key("room.state.vault") && std::time::Instant::now() < deadline {
        tokio::time::sleep(Duration::from_millis(50)).await;
        snap = server.core.state_snapshot().await;
    }
    let vault = snap.get("room.state.vault").cloned().unwrap_or(Value::Null);
    check!(vault["balance"] == 0, "vault state is Danny's (aquarius's forged state rejected)");

    // 6 — Signed intent round-trip.
    let reply = aqua.intent("danny", "vault_state", json!({}), "read_vault").await?;
    check!(reply["result"]["balance"] == 0 && reply.get("audit_ref").is_some(), format!("intent round-trip result with audit_ref {}", reply["audit_ref"]));

    // 7 — Over-capability intent refused.
    let reply = aqua.intent("danny", "render", json!({}), "render_ui").await?;
    check!(reply["refusal_code"] == "CAPABILITY_NOT_HELD", "over-capability intent refused");

    // 8 — Forged signature rejected (aquarius's intent, wrong key).
    let forged = Envelope::signed(
        &key(42),
        "aquarius",
        now_unix(),
        "forged-1",
        "read_vault",
        json!({"to": "danny", "action": "vault_state", "params": {}, "capability_required": "read_vault"}),
    );
    let reply = aqua.intent_raw(&forged).await?;
    check!(reply["refusal_code"] == "UNAUTHENTICATED", "forged signature rejected");

    // 9 — Replay rejected: same valid envelope twice.
    let env = aqua.envelope(
        "read_vault",
        json!({"to": "danny", "action": "vault_state", "params": {}, "capability_required": "read_vault"}),
    );
    let first = aqua.intent_raw(&env).await?;
    let second = aqua.intent_raw(&env).await?;
    check!(
        first.get("result").is_some() && second["refusal_code"] == "UNAUTHENTICATED",
        "first delivery succeeds, replay of the same envelope is rejected"
    );

    // 10 — Human approval over the wire.
    let req = danny
        .request_approval("spend_above_cap", json!({"amount": 5000, "to": "vendor"}))
        .await?;
    check!(req["status"] == "PENDING", "approval request stored PENDING");
    let request_id = req["request_id"].as_str().unwrap().to_string();
    let request_hash = req["request_hash"].as_str().unwrap().to_string();
    let blocked = danny.consume_approval(&request_id).await?;
    check!(blocked["refusal_code"] == "APPROVAL_PENDING", "execution blocked while pending");
    // An agent forging the operator: danny's key signing as "operator".
    let fake = Envelope::signed(
        &key(7),
        "operator",
        now_unix(),
        "fake-op-1",
        "",
        json!({"request_id": request_id, "request_hash": request_hash, "decision": "approve"}),
    );
    let msg = danny
        .client()
        .request("room.approval.decision".to_string(), fake.to_json_bytes().into())
        .await?;
    let reply: Value = serde_json::from_slice(&msg.payload)?;
    check!(reply["refusal_code"] == "UNAUTHENTICATED", "agent-signed decision rejected (requester != approver, cryptographically)");
    // The human operator approves; danny executes exactly once.
    let operator = AgentClient::connect(&url, "operator", operator_key).await?;
    let decided = operator.decide_approval(&request_id, &request_hash, "approve").await?;
    check!(decided["status"] == "APPROVED", "human operator approval recorded");
    let executed = danny.consume_approval(&request_id).await?;
    check!(
        executed["status"] == "EXECUTED" && executed["action"]["amount"] == 5000,
        "approved action executes with the exact approved params"
    );
    let again = danny.consume_approval(&request_id).await?;
    check!(again["refusal_code"] == "APPROVAL_CONSUMED", "approval is single-use");

    // 11 — Halt executes and broadcasts.
    let executed = aqua.halt_request("live demo drill").await?;
    check!(executed["by"] == "danny", "halt executed by danny");
    tokio::time::sleep(Duration::from_millis(300)).await;
    check!(halt_seen.lock().await.len() == 1, "halt.executed broadcast received");

    // 12 — D6: exactly ONE trigger fired all demo (the declared halt.executed kind).
    let fired = triggers.lock().await;
    check!(
        fired.len() == 1 && fired[0]["kind"] == "halt.executed",
        format!("triggers filtered to declared kinds ({} trigger(s), all halt.executed; state/intent/approval events fired none)", fired.len())
    );
    drop(fired);

    // 13 — Shadow chain: in-memory + JetStream copies verify; tamper pinpointed.
    check!(server.core.shadow_verify().await.is_ok(), "in-memory shadow chain verifies");
    let expected = server.core.shadow_len().await;
    let js = async_nats::jetstream::new(raw.clone());
    let stream = js.get_stream("ROOM_EVENTS").await?;
    let consumer = stream
        .get_or_create_consumer(
            "demo-audit",
            async_nats::jetstream::consumer::pull::Config {
                durable_name: Some("demo-audit".to_string()),
                ..Default::default()
            },
        )
        .await?;
    let mut messages = consumer.messages().await?;
    let mut events: Vec<rich_gang_room::ShadowEvent> = Vec::new();
    let deadline = std::time::Instant::now() + Duration::from_secs(10);
    while events.len() < expected && std::time::Instant::now() < deadline {
        match tokio::time::timeout(Duration::from_secs(2), messages.next()).await {
            Ok(Some(Ok(msg))) => {
                events.push(serde_json::from_slice(&msg.payload)?);
                let _ = msg.ack().await;
            }
            _ => break,
        }
    }
    check!(events.len() == expected, format!("JetStream holds all {expected} shadow events (got {})", events.len()));
    events.sort_by_key(|e| e.seq);
    check!(ShadowLog::verify_events(&events).is_ok(), "JetStream shadow copy verifies end-to-end");
    let mut tampered = events.clone();
    tampered[2].payload_hash = "f".repeat(64);
    check!(ShadowLog::verify_events(&tampered) == Err(2), "tamper at seq 2 is pinpointed at seq 2");

    inbox_task.abort();
    println!(
        "DEMO RESULT: PASS ({} checks, {} shadow events, {:.1}s wall clock, all local)",
        CHECKS.load(Ordering::SeqCst),
        expected,
        started.elapsed().as_secs_f64()
    );
    Ok(())
}
