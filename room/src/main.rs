//! room-server: runs The Room against a NATS server.
//!
//! Env:
//!   ROOM_OPERATOR_CONFIG  path to operator config JSON
//!                         (default: config/operator.json)
//!   NATS_URL              default nats://127.0.0.1:4222
//!   ROOM_KEY_B64          base64 32-byte Ed25519 seed for the Room's own
//!                         signing key. If unset, an EPHEMERAL key is
//!                         generated and its public key printed — agents
//!                         pin the Room key from their registration reply,
//!                         so ephemeral keys work for local runs but must
//!                         be pinned for any real deployment.

use rich_gang_room::envelope::signing_key_from_base64;
use rich_gang_room::nats::RoomServer;
use rich_gang_room::registry::OperatorConfig;
use rich_gang_room::RoomCore;

#[tokio::main]
async fn main() -> Result<(), Box<dyn std::error::Error + Send + Sync>> {
    let config_path = std::env::var("ROOM_OPERATOR_CONFIG")
        .unwrap_or_else(|_| "config/operator.json".to_string());
    let raw = std::fs::read_to_string(&config_path)
        .map_err(|e| format!("cannot read operator config {config_path}: {e}"))?;
    let config = OperatorConfig::from_json_str(&raw)?;

    let room_key = match std::env::var("ROOM_KEY_B64") {
        Ok(b64) => signing_key_from_base64(&b64)?,
        Err(_) => {
            // Ephemeral key from system randomness (/dev/urandom) — local
            // runs only; production must pin ROOM_KEY_B64.
            let mut seed = [0u8; 32];
            use std::io::Read;
            std::fs::File::open("/dev/urandom")?.read_exact(&mut seed)?;
            let key = ed25519_dalek::SigningKey::from_bytes(&seed);
            use base64::{engine::general_purpose::STANDARD as B64, Engine};
            println!(
                "room-server: EPHEMERAL room key in use. room_public_key={}",
                B64.encode(key.verifying_key().to_bytes())
            );
            key
        }
    };

    let nats_url =
        std::env::var("NATS_URL").unwrap_or_else(|_| "nats://127.0.0.1:4222".to_string());
    let server = RoomServer::start(RoomCore::new(config, room_key), &nats_url).await?;
    println!(
        "room-server: The Room is up on {nats_url} ({} server tasks running)",
        server.task_count()
    );
    // Run until killed.
    std::future::pending::<()>().await;
    Ok(())
}
