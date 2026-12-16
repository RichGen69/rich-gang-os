# NATS mesh plan — PARKED pending Richard's infrastructure choice

**Status: PARKED (2026-11-14).** No server, TLS, or network exists to
build a beyond-localhost mesh on, and a pretend mesh would be mock
infrastructure — so nothing here is built. This document records exactly
what a real mesh needs, so it is ready the day Richard has
infrastructure. Reversible / re-openable on his word; parking it changes
nothing that currently runs.

## 1. Current state — localhost only (verified, not assumed)

- **Server:** vendored `nats-server` v2.10.22 at `tools/nats-server/`.
  `room/scripts/run_demo.sh` starts it bound to `127.0.0.1` (demo port
  4223) with `-js` and a throwaway JetStream store dir; the JetStream
  integration test (`room/tests/jetstream_integration.rs`) spawns the
  same binary on a random `127.0.0.1` port. No config file, no TLS, no
  authentication anywhere in either path.
- **Client:** `room-server` defaults to `NATS_URL=nats://127.0.0.1:4222`
  (`room/src/main.rs`) and connects with a plain
  `async_nats::connect(url)` (`room/src/nats.rs`, `RoomServer::start`
  takes a URL string only). There is no TLS option, no credential, and
  no auth handling in the code today — adding them is a code change, not
  a config flip (see §3).
- **JetStream:** a single stream, `ROOM_EVENTS`, on subject
  `room.events`, created with `get_or_create_stream` and otherwise
  default config (`room/src/nats.rs`) — one replica, default storage
  and retention, on the one local server. It persists the shadow log and
  nothing else.
- **Subjects (schema v1.0):** the paste's subject schema, verbatim at
  `rich_gang_ai/docs/PASTE_NATS_ROOM_VAULT_2026-10-23.md` (lines 28–90)
  and implemented in `room/src/nats.rs` / `room/src/client.rs`:
  `room.agents.register.{agent_id}`, `room.agents.heartbeat.{agent_id}`
  (5 s cadence, 15 s timeout), `room.agents.status.{agent_id}`,
  `room.intent.request` / `.result` / `.refusal`,
  `room.state.vault` / `.session` / `.voice`,
  `room.system.halt.request` / `.executed`, `room.events`. The build
  adds three subjects the paste does not name: `room.approval.request`
  / `.decision` / `.consume` / `.query`, `room.triggers` (D6 fix), and
  `room.agents.inbox.{agent_id}` (routing delivery detail, not a public
  subject). **The mesh changes none of these subjects** — they are the
  stable contract the mesh carries, not something it redesigns.
- **Keys:** the only operator/agent keys in the tree are locally
  generated DEMO keys (seeds 7/9/21, `room/config/operator.example.json`;
  demo operator secret in `workflows/state/demo_keys/`). No real
  operator key has been generated; the custody plan is
  `workflows/OPERATOR_KEY_PLAN.md`. Demo keys must never be reused on a
  mesh (see §5).

## 2. What a real mesh needs

### NATS server with TLS + auth

- One `nats-server` per mesh node (minimum 3 nodes for a JetStream
  cluster — see §3), each started from a real config file (not bare
  CLI flags), with:
  - **TLS on the client port:** `tls { cert_file, key_file, ca_file,
    verify: true }`, clients connecting on `tls://…` with client
    certificates (mutual TLS), so a network peer cannot impersonate an
    agent by merely reaching the port. Certificates from a CA Richard
    controls; self-signed only for a throwaway rehearsal, never for a
    live mesh.
  - **Authentication:** NATS user accounts (or nkey auth) with
    per-agent users and publish/subscribe permissions scoped to the
    subjects that agent is allowed to use — the network-level mirror of
    the Room's capability model, not a replacement for it (the Room
    still verifies every Ed25519 envelope and issues capabilities).
    No anonymous access; no shared password across agents.
  - **Cluster TLS:** the route protocol between servers also TLS, with
    its own certificates.

### JetStream cluster topology

- The 3+ servers form one NATS cluster (`cluster { name, listen,
  routes }`) and one JetStream super-cluster member set:
  `jetstream { store_dir: <persistent disk, not a temp dir>,
  max_memory_store, max_file_store }` on each node.
- `ROOM_EVENTS` becomes a **clustered stream**: replicas = 3 (one per
  node), so the shadow log survives a single node loss. Stream subjects
  stay `room.events`; retention and storage limits get explicit values
  instead of the current defaults, sized to Richard's retention
  decision (the shadow log is append-only — it grows until someone
  decides a retention policy, and that decision belongs in the stream
  config, not in code).
- No other stream is needed at mesh time: `room.events` is the only
  JetStream-persisted subject today. If a second stream is ever wanted
  (e.g. durable approvals), it is a new stream definition, not a change
  to this one.
- JetStream clustering needs an odd node count (3 or 5) for quorum;
  a 2-node "cluster" has no quorum advantage over 1 node and must not
  be presented as highly available.

### Subject schema — unchanged

- Schema v1.0 as cited in §1 carries over verbatim. The mesh adds no
  subjects and renames none. Anything a new deployment needs (e.g. a
  per-site subject prefix) is a deployment-time mapping, decided with
  Richard, not a silent schema change.

### Operator-key distribution

- The real operator key (generated offline by Richard per
  `workflows/OPERATOR_KEY_PLAN.md` — never the demo key) is pinned in
  the operator config on **every** Room node that makes approval
  decisions, distributed out-of-band (not over NATS, not in any repo).
  Agent keys are likewise pinned per node in the operator config
  (`room/config/operator.example.json` is the shape; a real config
  replaces every key).
- The Room's own signing key (`ROOM_KEY_B64`) must be pinned, not
  ephemeral, on a mesh: `room/src/main.rs` currently generates an
  ephemeral key when the env var is unset, which is local-run-only
  behaviour — on a mesh an ephemeral Room key would break agent
  pinning on every restart.
- Key rotation is an operator-config change + coordinated restart, and
  the existing approval classes already cover it
  (`agent_key_rotation`, `guardian_change`); rotation procedure itself
  is a runbook to write at build time, not assumed here.

### Firewall / port requirements

Standard NATS ports, to be confirmed against the chosen hosts at build
time (values below are NATS defaults, not measurements — no network
exists to measure against):

| Port | Purpose | Exposed to |
|---|---|---|
| 4222 | NATS client connections (TLS) | Agents + Room nodes only |
| 6222 | Cluster routes between servers (TLS) | Mesh nodes only |
| 8222 | HTTP monitoring / healthz | Operators / monitoring only, never public |
| 7422 | Leaf-node connections, only if leaf nodes are used | Leaf-node hosts only |

- The client port must never be open to the public internet: agents
  connect over a private network, VPN, or Tailscale-style overlay
  (the tree already has a Tailscale connector doc; which overlay, if
  any, is Richard's infrastructure choice). 4222 reachable from the
  open internet with only password auth would be a standing intrusion
  surface.
- No other ports are needed by the Room itself.

## 3. The concrete step that turns localhost into a mesh

In order; each step is small, and none of it starts until Richard picks
the infrastructure (§4):

1. **Hosts + network:** 3 hosts (or VMs) on one private network, with
   the ports in §2 reachable between them and 4222 reachable from the
   agent hosts.
2. **Config files:** one `nats-server.conf` per node (TLS paths, auth
   users, cluster routes, JetStream store dir on persistent disk).
   Replace the demo's bare CLI invocation.
3. **Code change — TLS/auth client:** `RoomServer::start` must accept
   TLS + credentials (async-nats `ConnectOptions`: client cert /
   user-password or nkey) instead of a bare URL string, and
   `room/src/main.rs` must read them from env/config. This is the only
   Room code change the mesh requires; the core, envelope, approval,
   and shadow logic are transport-agnostic and do not change.
4. **Clustered stream:** change the `ROOM_EVENTS` stream creation in
   `room/src/nats.rs` from default config to explicit clustered config
   (replicas = 3, explicit retention/storage).
5. **Real keys:** generate Richard's operator key offline, pin real
   operator/agent/Room keys in per-node operator configs, delete demo
   keys from every mesh host.
6. **Rehearsal:** re-run the existing demo and JetStream integration
   suite against the mesh (same tests, remote URL), then kill one node
   and confirm the shadow log still reads back — the mesh earns its
   name only when a node loss is demonstrated, not asserted.
7. **Runbook:** record the actual hosts, ports, cert expiry dates, and
   rotation procedure in this file at build time.

## 4. Decisions needed from Richard (all his, none assumed)

1. **Infrastructure choice:** where the 3 nodes live (his own
   hardware, VPS provider, cloud) — this choice gates everything.
2. **Network:** private network / VPN / overlay, or a VPC — and who
   administers it.
3. **Certificates:** which CA issues the TLS certs, and who holds it.
4. **Retention:** how long the `ROOM_EVENTS` shadow log is kept
   (drives JetStream storage sizing).
5. **Agent hosts:** which machines the real agent binaries run on —
   today only demo agents exist (see README ledger), so a mesh with
   nothing real to connect is a network with no traffic.

## 5. What is NOT built / NOT claimed

- No mesh server, TLS certificate, auth user, cluster, firewall rule,
  or remote host exists as a result of this plan.
- No latency, availability, or durability figure is claimed for a
  mesh — the only measured numbers in this tree are localhost
  (README: Room demo ~1.3 s wall clock on localhost).
- The demo keys are not mesh keys and are not to be carried over.
- This plan does not authorise spend, a host purchase, a deployment,
  or any live provider call. Each of those is a separate decision by
  Richard.
