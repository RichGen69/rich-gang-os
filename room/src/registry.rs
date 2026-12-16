//! Operator configuration and the agent registry.
//!
//! THE security fix vs the paste: capabilities and identity keys come from
//! the OPERATOR's config file — written by whoever runs the Room — never
//! from anything an agent claims. An agent's registration presents a public
//! key and a *requested* capability set; the Room (a) requires the presented
//! key to equal the operator-pinned key for that agent id, (b) verifies the
//! registration signature, and (c) issues `requested ∩ operator-granted`.
//! The paste had the registry `check_capability` reads from, and no code at
//! all that writes to it safely.

use crate::capabilities::Capabilities;
use crate::envelope::verifying_key_from_base64;
use ed25519_dalek::VerifyingKey;
use serde::Deserialize;
use std::collections::HashMap;
use std::time::Instant;

#[derive(Debug, Clone, Deserialize)]
pub struct AgentGrant {
    /// Base64 32-byte Ed25519 verifying key, pinned by the operator.
    pub public_key: String,
    /// Capabilities the operator grants this agent. The ceiling — an agent
    /// can never be issued more than this, whatever it requests.
    pub capabilities: Capabilities,
}

#[derive(Debug, Clone, Deserialize, Default)]
pub struct OperatorConfig {
    pub agents: HashMap<String, AgentGrant>,
    /// Base64 Ed25519 verifying key of the HUMAN operator — the only key
    /// that can sign approval decisions (`room.approval.decision`). Agents
    /// do not hold it; the Room's own key is a different key. If absent,
    /// the approval service refuses all decisions.
    #[serde(default)]
    pub operator_public_key: Option<String>,
    /// Seconds an approval request stays decidable before it expires
    /// (expiry = denied). Default 900 (15 minutes).
    #[serde(default = "default_approval_window")]
    pub approval_window_secs: i64,
    /// Shadow-event kinds that fire a trigger on `room.triggers`. Empty =
    /// no triggers. (D6-class fix: triggers are filtered to exactly the
    /// kinds declared here — off-kind events never trigger.)
    #[serde(default)]
    pub trigger_kinds: Vec<String>,
    /// Declared per-agent intent rate cap (intents per rolling minute).
    /// Enforced on the routing path, not merely defined (D5-class fix).
    /// Default 120.
    #[serde(default = "default_intent_rate")]
    pub intent_rate_limit_per_minute: u32,
}

fn default_approval_window() -> i64 {
    900
}

fn default_intent_rate() -> u32 {
    120
}

impl OperatorConfig {
    pub fn from_json_str(s: &str) -> Result<Self, String> {
        serde_json::from_str(s).map_err(|e| format!("operator config parse error: {e}"))
    }

    pub fn pinned_key(&self, agent_id: &str) -> Result<VerifyingKey, String> {
        let grant = self
            .agents
            .get(agent_id)
            .ok_or_else(|| format!("agent {agent_id} is not in the operator config"))?;
        verifying_key_from_base64(&grant.public_key)
    }
}

/// A registered agent. `capabilities` here are the ISSUED set (the only set
/// `check_capability` ever reads), `requested_capabilities` is kept solely
/// so escalation attempts stay visible in the record.
#[derive(Debug, Clone)]
pub struct RegisteredAgent {
    pub agent_id: String,
    pub capabilities: Capabilities,
    pub requested_capabilities: Capabilities,
    pub public_key: VerifyingKey,
    pub version: String,
    pub pid_hash: String,
    pub registered_at: Instant,
    pub last_heartbeat: Instant,
    pub current_task: String,
    pub status: String,
    pub health_score: Option<f64>,
    pub online: bool,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum RefusalCode {
    /// Signature missing/invalid, key not pinned, or replay/stale envelope.
    Unauthenticated,
    /// Agent id is not in the operator config, or not currently registered.
    NotRegistered,
    /// Target (or requester) does not hold the required issued capability.
    CapabilityNotHeld,
    /// Target agent is registered but offline (heartbeat timeout).
    AgentUnavailable,
    /// Target understood the intent and refused it itself.
    TargetRefused,
    /// Payload did not match the schema.
    Malformed,
    /// Delivery to the target timed out.
    Timeout,
    /// Declared per-agent intent rate cap exceeded (enforced, D5-class).
    RateLimited,
    /// Approval request is still pending — execution is blocked.
    ApprovalPending,
    /// Approval was rejected by the human operator. Final.
    ApprovalRejected,
    /// Approval window elapsed. Silence/expiry = denied.
    ApprovalExpired,
    /// Decision's request hash does not match the stored request.
    ApprovalHashMismatch,
    /// Approval was already consumed by an execution. Single-use.
    ApprovalConsumed,
    /// A decision already exists for this request. Decisions are final.
    ApprovalAlreadyDecided,
}

impl RefusalCode {
    pub fn as_str(&self) -> &'static str {
        match self {
            RefusalCode::Unauthenticated => "UNAUTHENTICATED",
            RefusalCode::NotRegistered => "NOT_REGISTERED",
            RefusalCode::CapabilityNotHeld => "CAPABILITY_NOT_HELD",
            RefusalCode::AgentUnavailable => "AGENT_UNAVAILABLE",
            RefusalCode::TargetRefused => "TARGET_REFUSED",
            RefusalCode::Malformed => "MALFORMED",
            RefusalCode::Timeout => "TIMEOUT",
            RefusalCode::RateLimited => "RATE_LIMITED",
            RefusalCode::ApprovalPending => "APPROVAL_PENDING",
            RefusalCode::ApprovalRejected => "APPROVAL_REJECTED",
            RefusalCode::ApprovalExpired => "APPROVAL_EXPIRED",
            RefusalCode::ApprovalHashMismatch => "APPROVAL_HASH_MISMATCH",
            RefusalCode::ApprovalConsumed => "APPROVAL_CONSUMED",
            RefusalCode::ApprovalAlreadyDecided => "APPROVAL_ALREADY_DECIDED",
        }
    }
}
