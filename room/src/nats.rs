//! NATS wiring: the production [`IntentTransport`] (request/reply to the
//! target's inbox subject) and the Room server itself — subscriptions for
//! every subject in the schema, a 1s heartbeat reaper, and JetStream
//! persistence of the shadow log on `room.events`.
//!
//! Delivery subjects `room.agents.inbox.{agent_id}` are an implementation
//! detail of routing (the schema fixes the public subjects; the Room
//! forwards to inboxes the way a mail exchange forwards to mailboxes).

use crate::core::{IntentTransport, RoomCore, TransportError};
use crate::envelope::Envelope;
use async_trait::async_trait;
use futures_util::StreamExt;
use serde_json::json;
use std::sync::Arc;
use std::time::{Duration, SystemTime, UNIX_EPOCH};

pub fn now_unix() -> i64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_secs() as i64)
        .unwrap_or(0)
}

pub struct NatsTransport {
    client: async_nats::Client,
}

impl NatsTransport {
    pub fn new(client: async_nats::Client) -> Self {
        Self { client }
    }
}

#[async_trait]
impl IntentTransport for NatsTransport {
    async fn deliver(
        &self,
        agent_id: &str,
        message: &[u8],
        timeout: Duration,
    ) -> Result<Vec<u8>, TransportError> {
        let subject = format!("room.agents.inbox.{agent_id}");
        match tokio::time::timeout(
            timeout,
            self.client.request(subject, message.to_vec().into()),
        )
        .await
        {
            Ok(Ok(msg)) => Ok(msg.payload.to_vec()),
            Ok(Err(e)) => Err(TransportError::Unavailable(format!("nats request: {e}"))),
            Err(_) => Err(TransportError::Timeout),
        }
    }
}

pub struct RoomServer {
    pub core: Arc<RoomCore>,
    pub client: async_nats::Client,
    tasks: Vec<tokio::task::JoinHandle<()>>,
}

impl RoomServer {
    /// Connect, ensure the JetStream shadow stream, wire the shadow sink,
    /// subscribe every schema subject, and spawn the heartbeat reaper.
    pub async fn start(
        mut core: RoomCore,
        nats_url: &str,
    ) -> Result<Self, Box<dyn std::error::Error + Send + Sync>> {
        let client = async_nats::connect(nats_url).await?;
        let js = async_nats::jetstream::new(client.clone());
        js.get_or_create_stream(async_nats::jetstream::stream::Config {
            name: "ROOM_EVENTS".to_string(),
            subjects: vec!["room.events".to_string()],
            ..Default::default()
        })
        .await?;

        // Persist every shadow event to JetStream, in order. D6-class
        // fix: events ALSO fire a lightweight trigger on `room.triggers`,
        // but ONLY for the kinds the operator declared in `trigger_kinds`
        // — off-kind events produce no trigger, ever.
        let js_sink = js.clone();
        let trigger_client = client.clone();
        let trigger_kinds = core.trigger_kinds();
        core.set_shadow_sink(Arc::new(move |event| {
            let js = js_sink.clone();
            let bytes = serde_json::to_vec(event).unwrap_or_default();
            let bytes2 = bytes.clone();
            tokio::spawn(async move {
                if let Ok(ack) = js.publish("room.events", bytes.into()).await {
                    let _ = ack.await;
                }
            });
            if trigger_kinds.iter().any(|k| k == &event.kind) {
                let client = trigger_client.clone();
                tokio::spawn(async move {
                    let _ = client.publish("room.triggers".to_string(), bytes2.into()).await;
                });
            }
        }));

        let core = Arc::new(core);
        let transport = Arc::new(NatsTransport::new(client.clone()));
        let mut tasks = Vec::new();

        macro_rules! spawn_sub {
            ($subject:expr, $handler:expr) => {{
                let mut sub = client.subscribe($subject.to_string()).await?;
                let core = core.clone();
                let transport = transport.clone();
                let client = client.clone();
                tasks.push(tokio::spawn(async move {
                    while let Some(msg) = sub.next().await {
                        let core = core.clone();
                        let transport = transport.clone();
                        let client = client.clone();
                        tokio::spawn(async move {
                            $handler(core, transport, client, msg).await;
                        });
                    }
                }));
            }};
        }

        // ── registration ──
        spawn_sub!("room.agents.register.>", |core: Arc<RoomCore>,
                                               _t: Arc<NatsTransport>,
                                               client: async_nats::Client,
                                               msg: async_nats::Message| async move {
            let reply = match Envelope::from_json_bytes(&msg.payload) {
                Ok(env) => match core.handle_register(&env, now_unix()).await {
                    Ok(v) => v,
                    Err(e) => e.refusal_payload(&env.nonce, "room"),
                },
                Err(e) => json!({"refusal_code": "MALFORMED", "reason": e.to_string()}),
            };
            respond(&client, &msg, reply).await;
        });

        // ── heartbeat ──
        spawn_sub!("room.agents.heartbeat.>", |core: Arc<RoomCore>,
                                                _t: Arc<NatsTransport>,
                                                _c: async_nats::Client,
                                                msg: async_nats::Message| async move {
            if let (Some(agent), Ok(env)) = (
                msg.subject.strip_prefix("room.agents.heartbeat."),
                Envelope::from_json_bytes(&msg.payload),
            ) {
                if let Err(e) = core.handle_heartbeat(agent, &env, now_unix()).await {
                    eprintln!("heartbeat rejected for {agent}: {} ({})", e.reason, e.code.as_str());
                }
            }
        });

        // ── status ──
        spawn_sub!("room.agents.status.>", |core: Arc<RoomCore>,
                                             _t: Arc<NatsTransport>,
                                             _c: async_nats::Client,
                                             msg: async_nats::Message| async move {
            if let (Some(agent), Ok(env)) = (
                msg.subject.strip_prefix("room.agents.status."),
                Envelope::from_json_bytes(&msg.payload),
            ) {
                if let Err(e) = core.handle_status(agent, &env, now_unix()).await {
                    eprintln!("status rejected for {agent}: {} ({})", e.reason, e.code.as_str());
                }
            }
        });

        // ── intent routing ──
        spawn_sub!("room.intent.request", |core: Arc<RoomCore>,
                                            transport: Arc<NatsTransport>,
                                            client: async_nats::Client,
                                            msg: async_nats::Message| async move {
            match Envelope::from_json_bytes(&msg.payload) {
                Ok(env) => {
                    let outcome = core
                        .route_intent(&env, transport.as_ref(), now_unix(), Duration::from_secs(10))
                        .await;
                    let subject = if outcome.is_refusal() {
                        "room.intent.refusal"
                    } else {
                        "room.intent.result"
                    };
                    let payload = outcome.to_payload();
                    let _ = client
                        .publish(subject.to_string(), serde_json::to_vec(&payload).unwrap_or_default().into())
                        .await;
                    respond(&client, &msg, payload).await;
                }
                Err(e) => {
                    let refusal = json!({"refusal_code": "MALFORMED", "reason": e.to_string()});
                    let _ = client
                        .publish("room.intent.refusal".to_string(), serde_json::to_vec(&refusal).unwrap_or_default().into())
                        .await;
                    respond(&client, &msg, refusal).await;
                }
            }
        });

        // ── halt ──
        spawn_sub!("room.system.halt.request", |core: Arc<RoomCore>,
                                                  transport: Arc<NatsTransport>,
                                                  client: async_nats::Client,
                                                  msg: async_nats::Message| async move {
            match Envelope::from_json_bytes(&msg.payload) {
                Ok(env) => match core
                    .handle_halt_request(&env, transport.as_ref(), now_unix(), Duration::from_secs(10))
                    .await
                {
                    Ok(executed) => {
                        let _ = client
                            .publish("room.system.halt.executed".to_string(), serde_json::to_vec(&executed).unwrap_or_default().into())
                            .await;
                        respond(&client, &msg, executed).await;
                    }
                    Err(e) => {
                        let p = e.refusal_payload(&env.nonce, "room");
                        respond(&client, &msg, p).await;
                    }
                },
                Err(e) => {
                    let refusal = json!({"refusal_code": "MALFORMED", "reason": e.to_string()});
                    respond(&client, &msg, refusal).await;
                }
            }
        });

        // ── shared state ──
        for subject in ["room.state.vault", "room.state.voice"] {
            let mut sub = client.subscribe(subject.to_string()).await?;
            let core = core.clone();
            tasks.push(tokio::spawn(async move {
                while let Some(msg) = sub.next().await {
                    if let Ok(env) = Envelope::from_json_bytes(&msg.payload) {
                        if let Err(e) = core.handle_state(subject, &env, now_unix()).await {
                            eprintln!(
                                "state update on {subject} rejected: {} ({})",
                                e.reason,
                                e.code.as_str()
                            );
                        }
                    }
                }
            }));
        }

        // ── human approval ──
        spawn_sub!("room.approval.request", |core: Arc<RoomCore>,
                                              _t: Arc<NatsTransport>,
                                              client: async_nats::Client,
                                              msg: async_nats::Message| async move {
            let reply = match Envelope::from_json_bytes(&msg.payload) {
                Ok(env) => match core.request_approval(&env, now_unix()).await {
                    Ok(req) => serde_json::to_value(&req).unwrap_or_default(),
                    Err(e) => e.refusal_payload(&env.nonce, "room"),
                },
                Err(e) => json!({"refusal_code": "MALFORMED", "reason": e.to_string()}),
            };
            respond(&client, &msg, reply).await;
        });

        // Decisions: only the human operator's key is accepted (enforced
        // cryptographically in core.decide_approval).
        spawn_sub!("room.approval.decision", |core: Arc<RoomCore>,
                                               _t: Arc<NatsTransport>,
                                               client: async_nats::Client,
                                               msg: async_nats::Message| async move {
            let reply = match Envelope::from_json_bytes(&msg.payload) {
                Ok(env) => match core.decide_approval(&env, now_unix()).await {
                    Ok(req) => serde_json::to_value(&req).unwrap_or_default(),
                    Err(e) => e.refusal_payload(&env.nonce, "room"),
                },
                Err(e) => json!({"refusal_code": "MALFORMED", "reason": e.to_string()}),
            };
            respond(&client, &msg, reply).await;
        });

        spawn_sub!("room.approval.consume", |core: Arc<RoomCore>,
                                              _t: Arc<NatsTransport>,
                                              client: async_nats::Client,
                                              msg: async_nats::Message| async move {
            let reply = match Envelope::from_json_bytes(&msg.payload) {
                Ok(env) => match core.consume_approval(&env, now_unix()).await {
                    Ok(req) => serde_json::to_value(&req).unwrap_or_default(),
                    Err(e) => e.refusal_payload(&env.nonce, "room"),
                },
                Err(e) => json!({"refusal_code": "MALFORMED", "reason": e.to_string()}),
            };
            respond(&client, &msg, reply).await;
        });

        spawn_sub!("room.approval.query", |core: Arc<RoomCore>,
                                            _t: Arc<NatsTransport>,
                                            client: async_nats::Client,
                                            msg: async_nats::Message| async move {
            let reply = match Envelope::from_json_bytes(&msg.payload) {
                Ok(env) => {
                    let id = env.payload.get("request_id").and_then(|v| v.as_str()).unwrap_or("");
                    match core.approval_status(id, now_unix()).await {
                        Some(req) => serde_json::to_value(&req).unwrap_or_default(),
                        None => json!({"refusal_code": "NOT_REGISTERED", "reason": "no such approval request"}),
                    }
                }
                Err(e) => json!({"refusal_code": "MALFORMED", "reason": e.to_string()}),
            };
            respond(&client, &msg, reply).await;
        });

        // ── heartbeat reaper (15s timeout, checked every 1s) ──
        {
            let core = core.clone();
            tasks.push(tokio::spawn(async move {
                let mut tick = tokio::time::interval(Duration::from_secs(1));
                loop {
                    tick.tick().await;
                    core.reap_stale(std::time::Instant::now(), now_unix()).await;
                }
            }));
        }

        Ok(Self {
            core,
            client,
            tasks,
        })
    }

    /// Number of background subscription/reaper tasks the server owns.
    pub fn task_count(&self) -> usize {
        self.tasks.len()
    }
}

async fn respond(client: &async_nats::Client, msg: &async_nats::Message, payload: serde_json::Value) {
    if let Some(reply) = &msg.reply {
        let _ = client
            .publish(reply.clone(), serde_json::to_vec(&payload).unwrap_or_default().into())
            .await;
    }
}
