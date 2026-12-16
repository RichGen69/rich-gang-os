//! Live integration test against a REAL nats-server with JetStream.
//!
//! This test spawns the actual `nats-server` binary (v2.10.22, vendored at
//! `rich_gang_os/tools/nats-server/`), boots the Room server in-process,
//! registers two agents over the wire, round-trips a signed intent, and
//! reads the shadow log back out of the JetStream `ROOM_EVENTS` stream.
//! Nothing is simulated: if the binary is missing the test SKIPS with a
//! printed notice (and says so) instead of faking a pass.

use futures_util::StreamExt;
use rich_gang_room::capabilities::Capabilities;
use rich_gang_room::client::AgentClient;
use rich_gang_room::envelope::Envelope;
use rich_gang_room::nats::RoomServer;
use rich_gang_room::registry::OperatorConfig;
use rich_gang_room::shadow::ShadowLog;
use rich_gang_room::RoomCore;
use base64::{engine::general_purpose::STANDARD as B64, Engine};
use ed25519_dalek::SigningKey;
use serde_json::{json, Value};
use std::process::{Child, Command, Stdio};
use std::time::Duration;

fn key(seed: u8) -> SigningKey {
    SigningKey::from_bytes(&[seed; 32])
}

fn find_nats_server() -> Option<std::path::PathBuf> {
    if let Ok(p) = std::env::var("ROOM_NATS_BIN") {
        let p = std::path::PathBuf::from(p);
        if p.exists() {
            return Some(p);
        }
    }
    let vendored = std::path::PathBuf::from(env!("CARGO_MANIFEST_DIR"))
        .join("../tools/nats-server/nats-server");
    if vendored.exists() {
        return Some(vendored);
    }
    None
}

struct ServerGuard(Child);
impl Drop for ServerGuard {
    fn drop(&mut self) {
        let _ = self.0.kill();
        let _ = self.0.wait();
    }
}

#[tokio::test]
async fn live_room_over_real_nats_jetstream() {
    let Some(bin) = find_nats_server() else {
        eprintln!("SKIP: nats-server binary not found (set ROOM_NATS_BIN) — JetStream integration NOT run");
        return;
    };
    // Pick a free port.
    let port = {
        let l = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
        l.local_addr().unwrap().port()
    };
    let store = std::env::temp_dir().join(format!("room-js-it-{port}"));
    let _ = std::fs::remove_dir_all(&store);
    std::fs::create_dir_all(&store).unwrap();
    let child = Command::new(&bin)
        .args([
            "-a",
            "127.0.0.1",
            "-p",
            &port.to_string(),
            "-js",
            "-sd",
            store.to_str().unwrap(),
        ])
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .spawn()
        .expect("spawn nats-server");
    let _guard = ServerGuard(child);
    let url = format!("nats://127.0.0.1:{port}");
    // Wait for the server to accept connections.
    let mut up = false;
    for _ in 0..100 {
        if std::net::TcpStream::connect(("127.0.0.1", port)).is_ok() {
            up = true;
            break;
        }
        tokio::time::sleep(Duration::from_millis(100)).await;
    }
    assert!(up, "nats-server did not come up on {url}");

    // Operator config: danny + aquarius with pinned keys.
    let danny_key = key(7);
    let aqua_key = key(9);
    let cfg = OperatorConfig::from_json_str(
        &json!({
            "agents": {
                "danny": {"public_key": B64.encode(danny_key.verifying_key().to_bytes()), "capabilities": Capabilities::danny()},
                "aquarius": {"public_key": B64.encode(aqua_key.verifying_key().to_bytes()), "capabilities": Capabilities::aquarius()},
            }
        })
        .to_string(),
    )
    .unwrap();
    let server = RoomServer::start(RoomCore::new(cfg, key(3)), &url)
        .await
        .expect("room server starts");

    let mut danny = AgentClient::connect(&url, "danny", danny_key).await.unwrap();
    let mut aqua = AgentClient::connect(&url, "aquarius", aqua_key).await.unwrap();

    let reg = danny.register(Capabilities::danny(), "1.0.0").await.unwrap();
    assert!(reg.get("issued_capabilities").is_some(), "danny registration reply: {reg}");
    let reg = aqua.register(Capabilities::aquarius(), "1.0.0").await.unwrap();
    assert!(reg.get("issued_capabilities").is_some(), "aquarius registration reply: {reg}");

    // Danny's inbox: answer vault_state intents with a result.
    let mut inbox = danny.inbox().await.unwrap();
    let danny_client = danny.client().clone();
    let inbox_task = tokio::spawn(async move {
        while let Some(msg) = inbox.next().await {
            let v: Value = serde_json::from_slice(&msg.payload).unwrap_or(Value::Null);
            if v.get("payload").and_then(|p| p.get("command")).is_some() {
                // Halt execute command (Room-signed envelope).
                if let Some(reply) = &msg.reply {
                    let payload = json!({"status": "executed", "by": "danny", "tx_hash": null, "block": null});
                    let _ = danny_client
                        .publish(reply.clone(), serde_json::to_vec(&payload).unwrap().into())
                        .await;
                }
                continue;
            }
            if let Some(reply) = &msg.reply {
                let payload = json!({"status": "result", "result": {"balance": 0, "sweepable": 0}});
                let _ = danny_client
                    .publish(reply.clone(), serde_json::to_vec(&payload).unwrap().into())
                    .await;
            }
        }
    });

    aqua.heartbeat("demo").await.unwrap();

    // Signed intent round-trip over the real wire.
    let reply = aqua
        .intent("danny", "vault_state", json!({}), "read_vault")
        .await
        .unwrap();
    assert_eq!(reply["result"]["balance"], 0, "intent reply: {reply}");
    assert!(reply.get("audit_ref").is_some());

    // Over-capability intent refused by the Room.
    let reply = aqua
        .intent("danny", "render", json!({}), "render_ui")
        .await
        .unwrap();
    assert_eq!(reply["refusal_code"], "CAPABILITY_NOT_HELD", "reply: {reply}");

    // Halt executes and returns the broadcast payload.
    let executed = aqua.halt_request("integration drill").await.unwrap();
    assert_eq!(executed["by"], "danny", "halt reply: {executed}");

    // Shadow chain verifies in-process…
    assert!(server.core.shadow_verify().await.is_ok());
    let expected = server.core.shadow_len().await;
    assert!(expected >= 5, "expected ≥5 shadow events, got {expected}");
    inbox_task.abort();

    // …and the JetStream copy matches: read ROOM_EVENTS back and verify.
    let client = async_nats::connect(&url).await.unwrap();
    let js = async_nats::jetstream::new(client);
    let stream = js.get_stream("ROOM_EVENTS").await.unwrap();
    let consumer = stream
        .get_or_create_consumer(
            "it-audit",
            async_nats::jetstream::consumer::pull::Config {
                durable_name: Some("it-audit".to_string()),
                ..Default::default()
            },
        )
        .await
        .unwrap();
    let mut messages = consumer.messages().await.unwrap();
    let mut events = Vec::new();
    let deadline = tokio::time::Instant::now() + Duration::from_secs(10);
    while events.len() < expected && tokio::time::Instant::now() < deadline {
        match tokio::time::timeout(Duration::from_secs(2), messages.next()).await {
            Ok(Some(Ok(msg))) => {
                let ev: rich_gang_room::ShadowEvent =
                    serde_json::from_slice(&msg.payload).unwrap();
                events.push(ev);
                let _ = msg.ack().await;
            }
            _ => break,
        }
    }
    assert_eq!(
        events.len(),
        expected,
        "JetStream must hold every shadow event"
    );
    events.sort_by_key(|e| e.seq);
    assert!(
        ShadowLog::verify_events(&events).is_ok(),
        "JetStream shadow copy must verify end-to-end"
    );
    // Envelope type is exercised by the clients above; keep the import used.
    let _ = std::mem::size_of::<Envelope>();
}
