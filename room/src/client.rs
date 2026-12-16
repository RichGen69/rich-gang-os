//! Agent-side client: signs envelopes with the agent's own key and speaks
//! the schema subjects. Used by the demo and the integration tests, and
//! usable by any real agent binary later.

use crate::capabilities::Capabilities;
use crate::envelope::Envelope;
use crate::nats::now_unix;
use base64::{engine::general_purpose::STANDARD as B64, Engine};
use ed25519_dalek::SigningKey;
use serde_json::{json, Value};
use std::sync::atomic::{AtomicU64, Ordering};

pub struct AgentClient {
    pub agent_id: String,
    key: SigningKey,
    client: async_nats::Client,
    counter: AtomicU64,
    pub room_public_key: Option<String>,
}

impl AgentClient {
    pub async fn connect(
        nats_url: &str,
        agent_id: &str,
        key: SigningKey,
    ) -> Result<Self, Box<dyn std::error::Error + Send + Sync>> {
        let client = async_nats::connect(nats_url).await?;
        Ok(Self {
            agent_id: agent_id.to_string(),
            key,
            client,
            counter: AtomicU64::new(0),
            room_public_key: None,
        })
    }

    pub fn client(&self) -> &async_nats::Client {
        &self.client
    }

    pub fn public_key_b64(&self) -> String {
        B64.encode(self.key.verifying_key().to_bytes())
    }

    fn nonce(&self) -> String {
        // Shares the counter with seq assignment in `envelope()`; nonce
        // values only need uniqueness, not contiguity.
        let n = self.counter.fetch_add(1, Ordering::SeqCst);
        format!("{}-{}", self.agent_id, n)
    }

    pub fn envelope(&self, capability: &str, payload: Value) -> Envelope {
        // Every client envelope carries the next per-sender sequence
        // (D4-class watermark) in addition to its unique nonce.
        let seq = self.counter.fetch_add(1, Ordering::SeqCst) + 1;
        Envelope::signed_seq(
            &self.key,
            &self.agent_id,
            now_unix(),
            &self.nonce(),
            capability,
            payload,
            Some(seq),
        )
    }

    /// Register with a REQUESTED capability set. The Room replies with what
    /// it actually issued (`requested ∩ operator-granted`).
    pub async fn register(
        &mut self,
        requested: Capabilities,
        version: &str,
    ) -> Result<Value, Box<dyn std::error::Error + Send + Sync>> {
        let env = self.envelope(
            "",
            json!({
                "agent_id": self.agent_id,
                "capabilities": requested,
                "version": version,
                "pid_hash": format!("pid-hash-{}", self.agent_id),
                "public_key": self.public_key_b64(),
            }),
        );
        let msg = self
            .client
            .request(
                format!("room.agents.register.{}", self.agent_id),
                env.to_json_bytes().into(),
            )
            .await?;
        let reply: Value = serde_json::from_slice(&msg.payload)?;
        if let Some(k) = reply.get("room_public_key").and_then(|v| v.as_str()) {
            self.room_public_key = Some(k.to_string());
        }
        Ok(reply)
    }

    pub async fn heartbeat(
        &self,
        current_task: &str,
    ) -> Result<(), Box<dyn std::error::Error + Send + Sync>> {
        let env = self.envelope(
            "",
            json!({"agent_id": self.agent_id, "current_task": current_task}),
        );
        self.client
            .publish(
                format!("room.agents.heartbeat.{}", self.agent_id),
                env.to_json_bytes().into(),
            )
            .await?;
        Ok(())
    }

    pub async fn status(
        &self,
        status: &str,
        current_task: &str,
        health_score: f64,
    ) -> Result<(), Box<dyn std::error::Error + Send + Sync>> {
        let env = self.envelope(
            "",
            json!({
                "agent_id": self.agent_id,
                "status": status,
                "current_task": current_task,
                "health_score": health_score,
            }),
        );
        self.client
            .publish(
                format!("room.agents.status.{}", self.agent_id),
                env.to_json_bytes().into(),
            )
            .await?;
        Ok(())
    }

    pub async fn publish_state(
        &self,
        subject: &str,
        payload: Value,
    ) -> Result<(), Box<dyn std::error::Error + Send + Sync>> {
        let env = self.envelope("", payload);
        self.client
            .publish(subject.to_string(), env.to_json_bytes().into())
            .await?;
        Ok(())
    }

    /// Send an intent through the Room and await the correlated
    /// result/refusal reply.
    pub async fn intent(
        &self,
        to: &str,
        action: &str,
        params: Value,
        capability_required: &str,
    ) -> Result<Value, Box<dyn std::error::Error + Send + Sync>> {
        let env = self.envelope(
            capability_required,
            json!({
                "to": to,
                "action": action,
                "params": params,
                "capability_required": capability_required,
            }),
        );
        let msg = self
            .client
            .request("room.intent.request".to_string(), env.to_json_bytes().into())
            .await?;
        Ok(serde_json::from_slice(&msg.payload)?)
    }

    /// Send a raw pre-built envelope as an intent (used to demonstrate
    /// replay/forgery handling — the bytes go out exactly as given).
    pub async fn intent_raw(
        &self,
        env: &Envelope,
    ) -> Result<Value, Box<dyn std::error::Error + Send + Sync>> {
        let msg = self
            .client
            .request("room.intent.request".to_string(), env.to_json_bytes().into())
            .await?;
        Ok(serde_json::from_slice(&msg.payload)?)
    }

    pub async fn halt_request(
        &self,
        reason: &str,
    ) -> Result<Value, Box<dyn std::error::Error + Send + Sync>> {
        let env = self.envelope(
            "request_halt",
            json!({"from": self.agent_id, "reason": reason, "urgency": "high"}),
        );
        let msg = self
            .client
            .request("room.system.halt.request".to_string(), env.to_json_bytes().into())
            .await?;
        Ok(serde_json::from_slice(&msg.payload)?)
    }

    /// Subscribe to this agent's Room-delivery inbox.
    pub async fn inbox(
        &self,
    ) -> Result<async_nats::Subscriber, Box<dyn std::error::Error + Send + Sync>> {
        Ok(self
            .client
            .subscribe(format!("room.agents.inbox.{}", self.agent_id))
            .await?)
    }

    // ── Human approval ──────────────────────────────────────────────────

    /// File an approval request for an approval-required action class.
    /// Returns the stored request (PENDING, with hash + expiry).
    pub async fn request_approval(
        &self,
        action_class: &str,
        action: Value,
    ) -> Result<Value, Box<dyn std::error::Error + Send + Sync>> {
        let env = self.envelope(
            "",
            json!({"action_class": action_class, "action": action}),
        );
        let msg = self
            .client
            .request("room.approval.request".to_string(), env.to_json_bytes().into())
            .await?;
        Ok(serde_json::from_slice(&msg.payload)?)
    }

    /// Decide an approval request. Only meaningful for a client holding
    /// the HUMAN OPERATOR key (agent_id "operator"); the Room rejects
    /// decisions signed by any other key.
    pub async fn decide_approval(
        &self,
        request_id: &str,
        request_hash: &str,
        decision: &str,
    ) -> Result<Value, Box<dyn std::error::Error + Send + Sync>> {
        let env = self.envelope(
            "",
            json!({
                "request_id": request_id,
                "request_hash": request_hash,
                "decision": decision,
            }),
        );
        let msg = self
            .client
            .request("room.approval.decision".to_string(), env.to_json_bytes().into())
            .await?;
        Ok(serde_json::from_slice(&msg.payload)?)
    }

    /// Consume an approved request to execute its stored action.
    pub async fn consume_approval(
        &self,
        request_id: &str,
    ) -> Result<Value, Box<dyn std::error::Error + Send + Sync>> {
        let env = self.envelope("", json!({"request_id": request_id}));
        let msg = self
            .client
            .request("room.approval.consume".to_string(), env.to_json_bytes().into())
            .await?;
        Ok(serde_json::from_slice(&msg.payload)?)
    }

    pub async fn approval_query(
        &self,
        request_id: &str,
    ) -> Result<Value, Box<dyn std::error::Error + Send + Sync>> {
        let env = self.envelope("", json!({"request_id": request_id}));
        let msg = self
            .client
            .request("room.approval.query".to_string(), env.to_json_bytes().into())
            .await?;
        Ok(serde_json::from_slice(&msg.payload)?)
    }
}
