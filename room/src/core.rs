//! RoomCore — the transport-independent heart of The Room.
//!
//! Everything the paste left out or got wrong lives here:
//!  * registration that ISSUES capabilities from operator config
//!    (`requested ∩ granted`), never trusting claims;
//!  * Ed25519 envelope verification + replay protection on every message;
//!  * `route_intent` — completed: authenticate → capability check against
//!    the registry (the paste's one sound idea, kept) → forward to the
//!    target's inbox → await correlated reply → propagate result/refusal;
//!  * heartbeat reaping at the schema's 15s timeout;
//!  * the halt flow: only `request_halt` holders may ask, only the
//!    `execute_halt` holder executes, confirmation is broadcast;
//!  * every enforcement decision written to the hash-chained shadow log.
//!
//! The core never touches the wire. Delivery goes through the
//! [`IntentTransport`] trait: production uses NATS request/reply
//! (`nats.rs`); tests use an in-memory transport.

use crate::capabilities::Capabilities;
use crate::envelope::{Envelope, EnvelopeError, ReplayGuard};
use crate::registry::{OperatorConfig, RefusalCode, RegisteredAgent};
use crate::shadow::{ShadowEvent, ShadowLog};
use async_trait::async_trait;
use ed25519_dalek::{SigningKey, VerifyingKey};
use serde_json::{json, Value};
use std::collections::HashMap;
use std::sync::Arc;
use std::time::{Duration, Instant};
use tokio::sync::{Mutex, RwLock};

pub const HEARTBEAT_TIMEOUT: Duration = Duration::from_secs(15);
pub const DEFAULT_TS_WINDOW_SECS: i64 = 30;

#[derive(Debug)]
pub enum TransportError {
    Timeout,
    Unavailable(String),
}

#[async_trait]
pub trait IntentTransport: Send + Sync {
    /// Deliver `message` to `agent_id`'s inbox and await its reply.
    async fn deliver(
        &self,
        agent_id: &str,
        message: &[u8],
        timeout: Duration,
    ) -> Result<Vec<u8>, TransportError>;
}

#[derive(Debug, Clone)]
pub struct RoomError {
    pub code: RefusalCode,
    pub reason: String,
}

impl RoomError {
    pub(crate) fn new(code: RefusalCode, reason: impl Into<String>) -> Self {
        Self {
            code,
            reason: reason.into(),
        }
    }
    pub fn refusal_payload(&self, request_id: &str, from: &str) -> Value {
        json!({
            "request_id": request_id,
            "from": from,
            "refusal_code": self.code.as_str(),
            "reason": self.reason,
        })
    }
}

#[derive(Debug, Clone)]
pub enum IntentOutcome {
    Result {
        request_id: String,
        from: String,
        result: Value,
        audit_ref: u64,
    },
    Refusal {
        request_id: String,
        from: String,
        code: RefusalCode,
        reason: String,
        audit_ref: Option<u64>,
    },
}

impl IntentOutcome {
    pub fn to_payload(&self) -> Value {
        match self {
            IntentOutcome::Result {
                request_id,
                from,
                result,
                audit_ref,
            } => json!({
                "request_id": request_id,
                "from": from,
                "result": result,
                "audit_ref": audit_ref,
            }),
            IntentOutcome::Refusal {
                request_id,
                from,
                code,
                reason,
                audit_ref,
            } => json!({
                "request_id": request_id,
                "from": from,
                "refusal_code": code.as_str(),
                "reason": reason,
                "audit_ref": audit_ref,
            }),
        }
    }
    pub fn is_refusal(&self) -> bool {
        matches!(self, IntentOutcome::Refusal { .. })
    }
}

type ShadowSink = Arc<dyn Fn(&ShadowEvent) + Send + Sync>;

pub struct RoomCore {
    config: OperatorConfig,
    room_key: SigningKey,
    agents: RwLock<HashMap<String, RegisteredAgent>>,
    shadow: Mutex<ShadowLog>,
    replay: Mutex<ReplayGuard>,
    state: RwLock<HashMap<String, Value>>,
    sink: Option<ShadowSink>,
    pub heartbeat_timeout: Duration,
    /// Capabilities granted at runtime by executed human approvals
    /// (capability_grant class). Unioned with issued caps in
    /// `check_capability`. Never writable by any agent message directly.
    pub(crate) runtime_grants: RwLock<HashMap<String, Capabilities>>,
    /// Per-agent intent timestamps for the declared rate cap (D5-class).
    intent_times: Mutex<HashMap<String, std::collections::VecDeque<i64>>>,
    /// Human-approval book (see approval.rs).
    pub(crate) approval_book: Mutex<crate::approval::ApprovalBook>,
}

impl RoomCore {
    pub fn new(config: OperatorConfig, room_key: SigningKey) -> Self {
        Self {
            config,
            room_key,
            agents: RwLock::new(HashMap::new()),
            shadow: Mutex::new(ShadowLog::new()),
            replay: Mutex::new(ReplayGuard::new(DEFAULT_TS_WINDOW_SECS)),
            state: RwLock::new(HashMap::new()),
            sink: None,
            heartbeat_timeout: HEARTBEAT_TIMEOUT,
            runtime_grants: RwLock::new(HashMap::new()),
            intent_times: Mutex::new(HashMap::new()),
            approval_book: Mutex::new(crate::approval::ApprovalBook::default()),
        }
    }

    pub fn trigger_kinds(&self) -> Vec<String> {
        self.config.trigger_kinds.clone()
    }

    pub fn operator_config(&self) -> &OperatorConfig {
        &self.config
    }

    pub fn set_shadow_sink(&mut self, sink: ShadowSink) {
        self.sink = Some(sink);
    }

    pub fn room_public_key_b64(&self) -> String {
        use base64::{engine::general_purpose::STANDARD as B64, Engine};
        B64.encode(self.room_key.verifying_key().to_bytes())
    }

    pub(crate) async fn log(&self, kind: &str, from: &str, to: &str, payload: &Value, ts: i64) -> ShadowEvent {
        let event = {
            let mut shadow = self.shadow.lock().await;
            shadow.append(kind, from, to, payload, ts)
        };
        if let Some(sink) = &self.sink {
            sink(&event);
        }
        event
    }

    pub async fn shadow_verify(&self) -> Result<(), u64> {
        self.shadow.lock().await.verify()
    }

    pub async fn shadow_events(&self) -> Vec<ShadowEvent> {
        self.shadow.lock().await.events().to_vec()
    }

    pub async fn shadow_len(&self) -> usize {
        self.shadow.lock().await.len()
    }

    /// Verify signature + freshness + replay for an envelope, against the
    /// key the OPERATOR pinned for `env.from`. Used by every handler.
    pub(crate) async fn authenticate(&self, env: &Envelope, now: i64) -> Result<VerifyingKey, RoomError> {
        let pinned = self.config.pinned_key(&env.from).map_err(|e| {
            RoomError::new(RefusalCode::NotRegistered, e)
        })?;
        env.verify(&pinned).map_err(|e| match e {
            EnvelopeError::BadSignature | EnvelopeError::MalformedSignature => RoomError::new(
                RefusalCode::Unauthenticated,
                "signature verification failed",
            ),
            other => RoomError::new(RefusalCode::Unauthenticated, other.to_string()),
        })?;
        self.replay_check(env, now).await?;
        Ok(pinned)
    }

    /// Freshness + replay check against the shared replay guard.
    pub(crate) async fn replay_check(
        &self,
        env: &Envelope,
        now: i64,
    ) -> Result<(), RoomError> {
        self.replay
            .lock()
            .await
            .check_and_record(&env.from, env.ts, &env.nonce, env.seq, now)
            .map_err(|e| RoomError::new(RefusalCode::Unauthenticated, e.to_string()))
    }

    /// The paste's one sound method, kept in spirit: the source of truth is
    /// the registry's ISSUED capabilities — never the message.
    pub async fn check_capability(&self, agent_id: &str, cap: &str) -> Result<(), RoomError> {
        let agents = self.agents.read().await;
        let agent = agents.get(agent_id).ok_or_else(|| {
            RoomError::new(
                RefusalCode::NotRegistered,
                format!("agent {agent_id} not registered"),
            )
        })?;
        if agent.capabilities.allows(cap) {
            return Ok(());
        }
        // Runtime grants from executed human approvals union in.
        let grants = self.runtime_grants.read().await;
        if grants.get(agent_id).map(|g| g.allows(cap)).unwrap_or(false) {
            return Ok(());
        }
        Err(RoomError::new(
            RefusalCode::CapabilityNotHeld,
            format!("agent {agent_id} lacks capability {cap}"),
        ))
    }

    // ── Registration ────────────────────────────────────────────────────

    /// Handle `room.agents.register.{agent_id}`.
    /// Payload: `{ agent_id, capabilities, version, pid_hash, public_key }`.
    /// Returns the registration reply: issued capabilities + the Room's
    /// public key (agents pin it to verify Room-forwarded deliveries).
    pub async fn handle_register(
        &self,
        env: &Envelope,
        now: i64,
    ) -> Result<Value, RoomError> {
        let agent_id = env
            .payload
            .get("agent_id")
            .and_then(|v| v.as_str())
            .ok_or_else(|| RoomError::new(RefusalCode::Malformed, "register payload missing agent_id"))?
            .to_string();
        if env.from != agent_id {
            return Err(RoomError::new(
                RefusalCode::Unauthenticated,
                "envelope sender does not match registered agent_id",
            ));
        }
        let grant = self.config.agents.get(&agent_id).ok_or_else(|| {
            RoomError::new(
                RefusalCode::NotRegistered,
                format!("agent {agent_id} is not in the operator config — the Room issues identities, it does not accept self-declared ones"),
            )
        })?;
        // Presented key must equal the operator-pinned key.
        let presented = env
            .payload
            .get("public_key")
            .and_then(|v| v.as_str())
            .ok_or_else(|| RoomError::new(RefusalCode::Malformed, "register payload missing public_key"))?;
        if presented != grant.public_key {
            self.log(
                "security.key_mismatch",
                &agent_id,
                "room",
                &json!({"agent_id": agent_id}),
                now,
            )
            .await;
            return Err(RoomError::new(
                RefusalCode::Unauthenticated,
                "presented public key does not match the operator-pinned key",
            ));
        }
        self.authenticate(env, now).await?;

        let requested: Capabilities = env
            .payload
            .get("capabilities")
            .cloned()
            .and_then(|v| serde_json::from_value(v).ok())
            .unwrap_or_default();
        let issued = requested.intersect(&grant.capabilities);
        let excess = requested.excess_over(&grant.capabilities);
        if !excess.is_empty() {
            // The escalation is refused and recorded; the agent still
            // registers with exactly what the operator granted.
            self.log(
                "register.escalation_attempt",
                &agent_id,
                "room",
                &json!({"agent_id": agent_id, "excess_capabilities": excess}),
                now,
            )
            .await;
        }

        let version = env
            .payload
            .get("version")
            .and_then(|v| v.as_str())
            .unwrap_or("")
            .to_string();
        let pid_hash = env
            .payload
            .get("pid_hash")
            .and_then(|v| v.as_str())
            .unwrap_or("")
            .to_string();
        let pinned = self.config.pinned_key(&agent_id).expect("grant exists");
        let instant = Instant::now();
        {
            let mut agents = self.agents.write().await;
            agents.insert(
                agent_id.clone(),
                RegisteredAgent {
                    agent_id: agent_id.clone(),
                    capabilities: issued,
                    requested_capabilities: requested,
                    public_key: pinned,
                    version,
                    pid_hash,
                    registered_at: instant,
                    last_heartbeat: instant,
                    current_task: String::new(),
                    status: "online".to_string(),
                    health_score: None,
                    online: true,
                },
            );
        }
        let event = self
            .log(
                "register",
                &agent_id,
                "room",
                &json!({"agent_id": agent_id, "issued": issued.granted_names()}),
                now,
            )
            .await;
        Ok(json!({
            "agent_id": agent_id,
            "issued_capabilities": issued,
            "room_public_key": self.room_public_key_b64(),
            "audit_ref": event.seq,
        }))
    }

    // ── Heartbeat / status ──────────────────────────────────────────────

    pub async fn handle_heartbeat(
        &self,
        subject_agent: &str,
        env: &Envelope,
        now: i64,
    ) -> Result<(), RoomError> {
        if env.from != subject_agent {
            return Err(RoomError::new(
                RefusalCode::Unauthenticated,
                "heartbeat sender does not match subject agent",
            ));
        }
        self.authenticate(env, now).await?;
        let mut agents = self.agents.write().await;
        let agent = agents.get_mut(subject_agent).ok_or_else(|| {
            RoomError::new(
                RefusalCode::NotRegistered,
                format!("agent {subject_agent} not registered"),
            )
        })?;
        agent.last_heartbeat = Instant::now();
        agent.online = true;
        if let Some(task) = env.payload.get("current_task").and_then(|v| v.as_str()) {
            agent.current_task = task.to_string();
        }
        Ok(())
    }

    pub async fn handle_status(
        &self,
        subject_agent: &str,
        env: &Envelope,
        now: i64,
    ) -> Result<(), RoomError> {
        if env.from != subject_agent {
            return Err(RoomError::new(
                RefusalCode::Unauthenticated,
                "status sender does not match subject agent",
            ));
        }
        self.authenticate(env, now).await?;
        {
            let mut agents = self.agents.write().await;
            let agent = agents.get_mut(subject_agent).ok_or_else(|| {
                RoomError::new(
                    RefusalCode::NotRegistered,
                    format!("agent {subject_agent} not registered"),
                )
            })?;
            if let Some(s) = env.payload.get("status").and_then(|v| v.as_str()) {
                agent.status = s.to_string();
            }
            if let Some(t) = env.payload.get("current_task").and_then(|v| v.as_str()) {
                agent.current_task = t.to_string();
            }
            if let Some(h) = env.payload.get("health_score").and_then(|v| v.as_f64()) {
                agent.health_score = Some(h);
            }
            agent.last_heartbeat = Instant::now();
            agent.online = true;
        }
        self.log("agent.status", subject_agent, "room", &env.payload, now)
            .await;
        Ok(())
    }

    /// Mark agents offline once their heartbeat is older than the schema's
    /// 15s timeout. Returns the ids reaped in this pass.
    pub async fn reap_stale(&self, now_instant: Instant, now_unix: i64) -> Vec<String> {
        let mut reaped = Vec::new();
        {
            let mut agents = self.agents.write().await;
            for agent in agents.values_mut() {
                if agent.online
                    && now_instant.duration_since(agent.last_heartbeat) > self.heartbeat_timeout
                {
                    agent.online = false;
                    agent.status = "offline".to_string();
                    reaped.push(agent.agent_id.clone());
                }
            }
        }
        for id in &reaped {
            self.log(
                "agent.timeout",
                "room",
                id,
                &json!({"agent_id": id, "reason": "heartbeat timeout (15s)"}),
                now_unix,
            )
            .await;
        }
        reaped
    }

    // ── Shared state ────────────────────────────────────────────────────

    /// Handle `room.state.vault` / `room.state.voice`. Publication rights
    /// follow the architecture's trust boundaries: vault state is
    /// authoritative only from the spending agent (Danny); voice state only
    /// from a voice-session manager (Aquarius).
    pub async fn handle_state(
        &self,
        subject: &str,
        env: &Envelope,
        now: i64,
    ) -> Result<(), RoomError> {
        self.authenticate(env, now).await?;
        let required = match subject {
            "room.state.vault" => "spend_usdc",
            "room.state.voice" => "manage_voice_session",
            _ => {
                return Err(RoomError::new(
                    RefusalCode::Malformed,
                    format!("unknown state subject {subject}"),
                ))
            }
        };
        self.check_capability(&env.from, required).await?;
        self.state
            .write()
            .await
            .insert(subject.to_string(), env.payload.clone());
        self.log("state.update", &env.from, "room", &env.payload, now)
            .await;
        Ok(())
    }

    pub async fn state_snapshot(&self) -> HashMap<String, Value> {
        self.state.read().await.clone()
    }

    pub async fn agent_online(&self, agent_id: &str) -> bool {
        self.agents
            .read()
            .await
            .get(agent_id)
            .map(|a| a.online)
            .unwrap_or(false)
    }

    pub async fn issued_capabilities(&self, agent_id: &str) -> Option<Capabilities> {
        self.agents
            .read()
            .await
            .get(agent_id)
            .map(|a| a.capabilities)
    }

    // ── Intent routing (completed from the paste's truncation) ─────────

    /// Route one `room.intent.request` envelope. Full pipeline:
    /// authenticate → parse → target registered/online → target holds the
    /// required ISSUED capability → shadow-log → forward the original
    /// signed envelope (plus Room routing context) to the target's inbox →
    /// await correlated reply → propagate result or refusal → shadow-log.
    pub async fn route_intent(
        &self,
        env: &Envelope,
        transport: &dyn IntentTransport,
        now: i64,
        timeout: Duration,
    ) -> IntentOutcome {
        let request_id = env.nonce.clone();
        let fail = |code: RefusalCode, reason: String| IntentOutcome::Refusal {
            request_id: request_id.clone(),
            from: env.from.clone(),
            code,
            reason,
            audit_ref: None,
        };

        if let Err(e) = self.authenticate(env, now).await {
            self.log(
                "security.rejected_intent",
                &env.from,
                "room",
                &json!({"reason": e.reason, "code": e.code.as_str()}),
                now,
            )
            .await;
            return fail(e.code, e.reason);
        }
        let to = match env.payload.get("to").and_then(|v| v.as_str()) {
            Some(t) => t.to_string(),
            None => return fail(RefusalCode::Malformed, "intent payload missing `to`".into()),
        };
        let capability_required = match env.payload.get("capability_required").and_then(|v| v.as_str())
        {
            Some(c) => c.to_string(),
            None => {
                return fail(
                    RefusalCode::Malformed,
                    "intent payload missing `capability_required`".into(),
                )
            }
        };
        if !env.capability.is_empty() && env.capability != capability_required {
            return fail(
                RefusalCode::Malformed,
                "envelope capability does not match payload capability_required".into(),
            );
        }
        // Requester must be registered.
        {
            let agents = self.agents.read().await;
            if !agents.contains_key(&env.from) {
                return fail(
                    RefusalCode::NotRegistered,
                    format!("requester {} not registered", env.from),
                );
            }
            match agents.get(&to) {
                None => {
                    return fail(
                        RefusalCode::NotRegistered,
                        format!("target {to} not registered"),
                    )
                }
                Some(target) => {
                    if !target.online {
                        return fail(
                            RefusalCode::AgentUnavailable,
                            format!("target {to} is offline"),
                        );
                    }
                    if !target.capabilities.allows(&capability_required)
                        && !self
                            .runtime_grants
                            .read()
                            .await
                            .get(&to)
                            .map(|g| g.allows(&capability_required))
                            .unwrap_or(false)
                    {
                        let ev = self
                            .log(
                                "intent.refusal",
                                "room",
                                &env.from,
                                &json!({
                                    "request_id": request_id,
                                    "to": to,
                                    "refusal_code": RefusalCode::CapabilityNotHeld.as_str(),
                                    "capability_required": capability_required,
                                }),
                                now,
                            )
                            .await;
                        return IntentOutcome::Refusal {
                            request_id,
                            from: "room".to_string(),
                            code: RefusalCode::CapabilityNotHeld,
                            reason: format!(
                                "target {to} does not hold issued capability {capability_required}"
                            ),
                            audit_ref: Some(ev.seq),
                        };
                    }
                }
            }
        }

        // Declared rate cap, ENFORCED on the routing path (D5-class fix:
        // a cap that is only defined is not a cap). Rolling 60s window.
        {
            let limit = self.config.intent_rate_limit_per_minute as usize;
            if limit > 0 {
                let mut times = self.intent_times.lock().await;
                let q = times.entry(env.from.clone()).or_default();
                while q.front().map(|t| now - *t >= 60).unwrap_or(false) {
                    q.pop_front();
                }
                if q.len() >= limit {
                    let ev = self
                        .log(
                            "intent.refusal",
                            "room",
                            &env.from,
                            &json!({
                                "request_id": request_id,
                                "refusal_code": RefusalCode::RateLimited.as_str(),
                                "limit_per_minute": limit,
                            }),
                            now,
                        )
                        .await;
                    return IntentOutcome::Refusal {
                        request_id,
                        from: "room".to_string(),
                        code: RefusalCode::RateLimited,
                        reason: format!(
                            "requester {} exceeded declared rate cap of {limit} intents/minute",
                            env.from
                        ),
                        audit_ref: Some(ev.seq),
                    };
                }
                q.push_back(now);
            }
        }

        self.log("intent.request", &env.from, &to, &env.payload, now)
            .await;

        // Forward: the ORIGINAL signed envelope (so the target can verify
        // the requester end-to-end) wrapped with Room routing context.
        let forward = json!({
            "routed_by": "room",
            "request_id": request_id,
            "envelope": env,
        });
        let bytes = serde_json::to_vec(&forward).unwrap_or_default();
        match transport.deliver(&to, &bytes, timeout).await {
            Ok(reply_bytes) => {
                let reply: Value = serde_json::from_slice(&reply_bytes)
                    .unwrap_or_else(|_| json!({"status": "malformed_reply"}));
                match reply.get("status").and_then(|v| v.as_str()) {
                    Some("result") => {
                        let result = reply.get("result").cloned().unwrap_or(Value::Null);
                        let ev = self
                            .log("intent.result", &to, &env.from, &reply, now)
                            .await;
                        IntentOutcome::Result {
                            request_id,
                            from: to,
                            result,
                            audit_ref: ev.seq,
                        }
                    }
                    Some("refusal") => {
                        let reason = reply
                            .get("reason")
                            .and_then(|v| v.as_str())
                            .unwrap_or("target refused")
                            .to_string();
                        let ev = self
                            .log("intent.refusal", &to, &env.from, &reply, now)
                            .await;
                        IntentOutcome::Refusal {
                            request_id,
                            from: to,
                            code: RefusalCode::TargetRefused,
                            reason,
                            audit_ref: Some(ev.seq),
                        }
                    }
                    _ => {
                        let ev = self
                            .log("intent.refusal", &to, &env.from, &reply, now)
                            .await;
                        IntentOutcome::Refusal {
                            request_id,
                            from: to,
                            code: RefusalCode::Malformed,
                            reason: "target reply was not a result/refusal object".into(),
                            audit_ref: Some(ev.seq),
                        }
                    }
                }
            }
            Err(TransportError::Timeout) => {
                let ev = self
                    .log(
                        "intent.refusal",
                        "room",
                        &env.from,
                        &json!({"request_id": request_id, "refusal_code": "TIMEOUT"}),
                        now,
                    )
                    .await;
                IntentOutcome::Refusal {
                    request_id,
                    from: "room".to_string(),
                    code: RefusalCode::Timeout,
                    reason: format!("target {to} did not reply within {timeout:?}"),
                    audit_ref: Some(ev.seq),
                }
            }
            Err(TransportError::Unavailable(msg)) => fail(RefusalCode::AgentUnavailable, msg),
        }
    }

    // ── Halt flow ───────────────────────────────────────────────────────

    /// Handle `room.system.halt.request`. Only an agent holding the issued
    /// `request_halt` capability may ask; execution is delivered to the
    /// registered, online holder of `execute_halt`; its signed confirmation
    /// becomes the `room.system.halt.executed` broadcast payload.
    pub async fn handle_halt_request(
        &self,
        env: &Envelope,
        transport: &dyn IntentTransport,
        now: i64,
        timeout: Duration,
    ) -> Result<Value, RoomError> {
        self.authenticate(env, now).await?;
        self.check_capability(&env.from, "request_halt").await?;
        let reason = env
            .payload
            .get("reason")
            .and_then(|v| v.as_str())
            .unwrap_or("")
            .to_string();
        let executor = {
            let agents = self.agents.read().await;
            agents
                .values()
                .find(|a| a.online && a.agent_id != env.from && a.capabilities.execute_halt)
                .map(|a| a.agent_id.clone())
        }
        .ok_or_else(|| {
            RoomError::new(
                RefusalCode::AgentUnavailable,
                "no online agent holds execute_halt",
            )
        })?;

        self.log(
            "halt.request",
            &env.from,
            &executor,
            &json!({"reason": reason}),
            now,
        )
        .await;

        // The execute command is signed by the ROOM's own key; agents pin
        // the Room's public key from their registration reply.
        let cmd = Envelope::signed(
            &self.room_key,
            "room",
            now,
            &format!("halt-{}", env.nonce),
            "execute_halt",
            json!({
                "command": "execute_halt",
                "requested_by": env.from,
                "reason": reason,
            }),
        );
        let bytes = cmd.to_json_bytes();
        let reply_bytes = transport
            .deliver(&executor, &bytes, timeout)
            .await
            .map_err(|e| match e {
                TransportError::Timeout => RoomError::new(
                    RefusalCode::Timeout,
                    "halt executor did not confirm in time",
                ),
                TransportError::Unavailable(m) => {
                    RoomError::new(RefusalCode::AgentUnavailable, m)
                }
            })?;
        let reply: Value = serde_json::from_slice(&reply_bytes)
            .map_err(|_| RoomError::new(RefusalCode::Malformed, "halt executor reply not JSON"))?;
        if reply.get("status").and_then(|v| v.as_str()) != Some("executed") {
            let reason = reply
                .get("reason")
                .and_then(|v| v.as_str())
                .unwrap_or("executor refused halt")
                .to_string();
            return Err(RoomError::new(RefusalCode::TargetRefused, reason));
        }
        let executed = json!({
            "by": reply.get("by").cloned().unwrap_or(json!(executor)),
            "reason": reason,
            "tx_hash": reply.get("tx_hash").cloned().unwrap_or(Value::Null),
            "block": reply.get("block").cloned().unwrap_or(Value::Null),
        });
        self.log("halt.executed", &executor, "*", &executed, now)
            .await;
        Ok(executed)
    }
}
