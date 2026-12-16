//! HumanApproval — approval as an ENFORCED mechanism, not a label.
//!
//! Approval-required action classes (anything in [`APPROVAL_CLASSES`]) may
//! not execute on an agent's say-so. The flow:
//!
//! 1. An agent publishes a signed request on `room.approval.request`
//!    describing the EXACT action (class + parameters). The Room stores it
//!    as PENDING and shadow-logs it. A pending action CANNOT execute.
//! 2. The HUMAN operator — and only the human operator — decides on
//!    `room.approval.decision`. Decisions are envelopes signed with the
//!    OPERATOR key pinned in the Room's operator config. Agents do not hold
//!    that key; the Room's own key is a different key and is also rejected.
//!    Requester ≠ approver is therefore cryptographic, not conventional:
//!    a decision signed by any agent key fails verification.
//! 3. A decision is bound to the request's hash, computed over
//!    `(request_id, requested_by, action_class, exact action parameters)`.
//!    Change any parameter and the hash changes — the approval does not
//!    transfer. A decision naming the wrong hash is rejected.
//! 4. Requests expire after the configured window (default 15 minutes).
//!    Expiry — and silence — mean DENIED. Nothing is ever auto-approved.
//!    Decisions are final: a rejected request cannot later be approved,
//!    an approved request cannot later be rejected.
//! 5. Execution consumes the approval exactly once (`consume_approval`),
//!    which returns the STORED action parameters — the executor runs what
//!    was approved, byte for byte, not what it later claims was approved.
//!    For the `capability_grant` class the Room itself applies the grant
//!    (into the runtime-grant overlay) at consume time; for vault-domain
//!    classes the stored action is returned to the requesting agent, whose
//!    on-chain mirror is the two-step proposal pattern in the vault tree.
//!
//! Every request, decision, and consumption is written to the shadow
//! audit chain (`approval.request` / `approval.decision` /
//! `approval.consumed` kinds), including rejected decision attempts.

use crate::core::{RoomCore, RoomError};
use crate::envelope::{Envelope, EnvelopeError, hex};
use crate::registry::RefusalCode;
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::collections::HashMap;
use tokio::sync::Mutex;

/// Action classes that require human approval before execution.
pub const APPROVAL_CLASSES: [&str; 8] = [
    "halt_lift",          // lifting a halt / unpause / unhalt
    "cap_change",         // spend/threshold cap changes
    "threshold_change",   // sweep threshold changes
    "agent_key_rotation", // rotating the vault agent key
    "guardian_change",    // setting/changing the vault guardian
    "sweep_above_cap",    // a sweep above the base per-tx cap
    "spend_above_cap",    // a spend above the base per-tx cap
    "capability_grant",   // granting an agent a capability above baseline
];

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "SCREAMING_SNAKE_CASE")]
pub enum ApprovalStatus {
    Pending,
    Approved,
    Rejected,
    Expired,
    Executed,
}

impl ApprovalStatus {
    pub fn as_str(&self) -> &'static str {
        match self {
            ApprovalStatus::Pending => "PENDING",
            ApprovalStatus::Approved => "APPROVED",
            ApprovalStatus::Rejected => "REJECTED",
            ApprovalStatus::Expired => "EXPIRED",
            ApprovalStatus::Executed => "EXECUTED",
        }
    }
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ApprovalRequest {
    pub request_id: String,
    pub requested_by: String,
    pub action_class: String,
    /// The exact action parameters approved (or not). Execution uses THESE.
    pub action: Value,
    /// SHA-256 over the canonical binding string (see `request_hash`).
    pub request_hash: String,
    pub requested_at: i64,
    pub expires_at: i64,
    pub status: ApprovalStatus,
    pub decided_by: Option<String>,
    pub decided_at: Option<i64>,
    pub executed_at: Option<i64>,
}

impl ApprovalRequest {
    pub fn hash_of(
        request_id: &str,
        requested_by: &str,
        action_class: &str,
        action: &Value,
    ) -> String {
        let action_digest = Envelope::payload_digest_hex(action);
        let material = format!(
            "room-approval-v1\n{request_id}\n{requested_by}\n{action_class}\n{action_digest}"
        );
        hex(&Sha256::digest(material.as_bytes()))
    }

    /// Effective status at `now`: a pending request past its window IS
    /// expired (denied), whether or not anything has marked it.
    pub fn effective_status(&self, now: i64) -> ApprovalStatus {
        if self.status == ApprovalStatus::Pending && now > self.expires_at {
            ApprovalStatus::Expired
        } else {
            self.status
        }
    }
}

#[derive(Default)]
pub struct ApprovalBook {
    requests: HashMap<String, ApprovalRequest>,
}

impl RoomCore {
    /// Store a new PENDING request from a signed agent envelope.
    /// Payload: `{ action_class, action }`. The envelope nonce is the
    /// request id (unique per sender, replay-protected by `authenticate`).
    pub async fn request_approval(
        &self,
        env: &Envelope,
        now: i64,
    ) -> Result<ApprovalRequest, RoomError> {
        self.authenticate(env, now).await?;
        let class = env
            .payload
            .get("action_class")
            .and_then(|v| v.as_str())
            .ok_or_else(|| {
                RoomError::new(RefusalCode::Malformed, "approval request missing action_class")
            })?;
        if !APPROVAL_CLASSES.contains(&class) {
            return Err(RoomError::new(
                RefusalCode::Malformed,
                format!("unknown approval action_class {class}"),
            ));
        }
        let action = env
            .payload
            .get("action")
            .cloned()
            .ok_or_else(|| {
                RoomError::new(RefusalCode::Malformed, "approval request missing action")
            })?;
        let window = self.operator_config().approval_window_secs;
        let request = ApprovalRequest {
            request_id: env.nonce.clone(),
            requested_by: env.from.clone(),
            action_class: class.to_string(),
            request_hash: ApprovalRequest::hash_of(&env.nonce, &env.from, class, &action),
            action,
            requested_at: now,
            expires_at: now + window,
            status: ApprovalStatus::Pending,
            decided_by: None,
            decided_at: None,
            executed_at: None,
        };
        {
            let mut book = self.approvals().lock().await;
            if book.requests.contains_key(&request.request_id) {
                return Err(RoomError::new(
                    RefusalCode::Malformed,
                    "duplicate approval request_id",
                ));
            }
            book.requests.insert(request.request_id.clone(), request.clone());
        }
        self.log(
            "approval.request",
            &request.requested_by,
            "room",
            &json!({
                "request_id": request.request_id,
                "action_class": request.action_class,
                "request_hash": request.request_hash,
                "expires_at": request.expires_at,
            }),
            now,
        )
        .await;
        Ok(request)
    }

    /// Verify an OPERATOR decision envelope: `from` must be "operator" and
    /// the signature must verify against the operator key pinned in the
    /// operator config. Agent keys and the Room's own key fail here —
    /// requester ≠ approver is enforced by cryptography.
    async fn authenticate_operator(
        &self,
        env: &Envelope,
        now: i64,
    ) -> Result<(), RoomError> {
        if env.from != "operator" {
            return Err(RoomError::new(
                RefusalCode::Unauthenticated,
                "approval decisions must come from the human operator",
            ));
        }
        let b64 = self
            .operator_config()
            .operator_public_key
            .clone()
            .ok_or_else(|| {
                RoomError::new(
                    RefusalCode::Unauthenticated,
                    "no operator key configured — approval decisions are disabled",
                )
            })?;
        let key = crate::envelope::verifying_key_from_base64(&b64).map_err(|e| {
            RoomError::new(RefusalCode::Unauthenticated, format!("operator key: {e}"))
        })?;
        env.verify(&key).map_err(|e| match e {
            EnvelopeError::BadSignature | EnvelopeError::MalformedSignature => RoomError::new(
                RefusalCode::Unauthenticated,
                "operator signature verification failed",
            ),
            other => RoomError::new(RefusalCode::Unauthenticated, other.to_string()),
        })?;
        // Replay protection under the "operator" sender identity. Borrows
        // the core's replay guard through the approvals-internal helper.
        self.replay_check(env, now).await
    }

    /// Decide a request. Payload: `{ request_id, request_hash, decision }`
    /// where decision is "approve" or "reject". Final and hash-bound.
    pub async fn decide_approval(
        &self,
        env: &Envelope,
        now: i64,
    ) -> Result<ApprovalRequest, RoomError> {
        if let Err(e) = self.authenticate_operator(env, now).await {
            self.log(
                "approval.decision_rejected",
                &env.from,
                "room",
                &json!({"reason": e.reason, "code": e.code.as_str()}),
                now,
            )
            .await;
            return Err(e);
        }
        let request_id = env
            .payload
            .get("request_id")
            .and_then(|v| v.as_str())
            .ok_or_else(|| {
                RoomError::new(RefusalCode::Malformed, "decision missing request_id")
            })?
            .to_string();
        let claimed_hash = env
            .payload
            .get("request_hash")
            .and_then(|v| v.as_str())
            .ok_or_else(|| {
                RoomError::new(RefusalCode::Malformed, "decision missing request_hash")
            })?;
        let decision = env
            .payload
            .get("decision")
            .and_then(|v| v.as_str())
            .ok_or_else(|| {
                RoomError::new(RefusalCode::Malformed, "decision missing decision")
            })?;
        if decision != "approve" && decision != "reject" {
            return Err(RoomError::new(
                RefusalCode::Malformed,
                "decision must be \"approve\" or \"reject\"",
            ));
        }
        let updated = {
            let mut book = self.approvals().lock().await;
            let req = book.requests.get_mut(&request_id).ok_or_else(|| {
                RoomError::new(
                    RefusalCode::NotRegistered,
                    format!("no approval request {request_id}"),
                )
            })?;
            match req.effective_status(now) {
                ApprovalStatus::Expired => {
                    req.status = ApprovalStatus::Expired;
                    return Err(RoomError::new(
                        RefusalCode::ApprovalExpired,
                        "approval window elapsed — expired approvals are denied",
                    ));
                }
                ApprovalStatus::Pending => {}
                _ => {
                    return Err(RoomError::new(
                        RefusalCode::ApprovalAlreadyDecided,
                        "a decision already exists for this request and is final",
                    ));
                }
            }
            if claimed_hash != req.request_hash {
                return Err(RoomError::new(
                    RefusalCode::ApprovalHashMismatch,
                    "decision hash does not match the stored request — \
                     if any parameter changed, a new approval is required",
                ));
            }
            req.status = if decision == "approve" {
                ApprovalStatus::Approved
            } else {
                ApprovalStatus::Rejected
            };
            req.decided_by = Some("operator".to_string());
            req.decided_at = Some(now);
            req.clone()
        };
        self.log(
            "approval.decision",
            "operator",
            &updated.requested_by,
            &json!({
                "request_id": updated.request_id,
                "request_hash": updated.request_hash,
                "decision": decision,
                "status": updated.status.as_str(),
            }),
            now,
        )
        .await;
        Ok(updated)
    }

    /// Consume an approval to execute its action. Only the original
    /// requester may consume; the request must be Approved and unexpired.
    /// Consumption is single-use and returns the STORED action. For the
    /// `capability_grant` class the Room applies the grant itself here.
    pub async fn consume_approval(
        &self,
        env: &Envelope,
        now: i64,
    ) -> Result<ApprovalRequest, RoomError> {
        self.authenticate(env, now).await?;
        let request_id = env
            .payload
            .get("request_id")
            .and_then(|v| v.as_str())
            .ok_or_else(|| {
                RoomError::new(RefusalCode::Malformed, "consume missing request_id")
            })?
            .to_string();
        let consumed = {
            let mut book = self.approvals().lock().await;
            let req = book.requests.get_mut(&request_id).ok_or_else(|| {
                RoomError::new(
                    RefusalCode::NotRegistered,
                    format!("no approval request {request_id}"),
                )
            })?;
            if req.requested_by != env.from {
                return Err(RoomError::new(
                    RefusalCode::Unauthenticated,
                    "only the original requester may consume an approval",
                ));
            }
            match req.effective_status(now) {
                ApprovalStatus::Approved => {}
                ApprovalStatus::Pending => {
                    return Err(RoomError::new(
                        RefusalCode::ApprovalPending,
                        "action is PENDING human approval and cannot execute",
                    ));
                }
                ApprovalStatus::Rejected => {
                    return Err(RoomError::new(
                        RefusalCode::ApprovalRejected,
                        "the human operator rejected this request — final",
                    ));
                }
                ApprovalStatus::Expired => {
                    req.status = ApprovalStatus::Expired;
                    return Err(RoomError::new(
                        RefusalCode::ApprovalExpired,
                        "approval expired before execution — denied",
                    ));
                }
                ApprovalStatus::Executed => {
                    return Err(RoomError::new(
                        RefusalCode::ApprovalConsumed,
                        "approval already consumed — approvals are single-use",
                    ));
                }
            }
            req.status = ApprovalStatus::Executed;
            req.executed_at = Some(now);
            req.clone()
        };
        // capability_grant is executed BY THE ROOM at consume time.
        if consumed.action_class == "capability_grant" {
            self.apply_capability_grant(&consumed.action).await?;
        }
        self.log(
            "approval.consumed",
            &env.from,
            "room",
            &json!({
                "request_id": consumed.request_id,
                "action_class": consumed.action_class,
                "request_hash": consumed.request_hash,
            }),
            now,
        )
        .await;
        Ok(consumed)
    }

    /// Apply a capability_grant action: `{ agent, capabilities: [names] }`
    /// into the runtime-grant overlay (unioned in `check_capability`).
    async fn apply_capability_grant(&self, action: &Value) -> Result<(), RoomError> {
        let agent = action
            .get("agent")
            .and_then(|v| v.as_str())
            .ok_or_else(|| {
                RoomError::new(RefusalCode::Malformed, "capability_grant missing agent")
            })?;
        let names = action
            .get("capabilities")
            .and_then(|v| v.as_array())
            .ok_or_else(|| {
                RoomError::new(RefusalCode::Malformed, "capability_grant missing capabilities")
            })?;
        let mut grants = self.runtime_grants.write().await;
        let entry = grants.entry(agent.to_string()).or_default();
        for name in names {
            if let Some(n) = name.as_str() {
                entry.set(n, true);
            }
        }
        Ok(())
    }

    /// Current status of a request (effective status at `now`).
    pub async fn approval_status(
        &self,
        request_id: &str,
        now: i64,
    ) -> Option<ApprovalRequest> {
        let book = self.approvals().lock().await;
        book.requests.get(request_id).map(|r| {
            let mut r = r.clone();
            r.status = r.effective_status(now);
            r
        })
    }
}

impl RoomCore {
    pub(crate) fn approvals(&self) -> &Mutex<ApprovalBook> {
        &self.approval_book
    }
}
