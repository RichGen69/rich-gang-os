# Tier 15 gateway — corrected contract (not a running server)

This fixes the fit defects in the pasted Tier 15 gateway without
claiming a running server. No FastAPI app was started here, no
LiveKit token was minted, and no NATS connection was opened by
this intake.

## Corrected shapes

- `FrontierRouter(transport=...)` — see `frontier_router_fixed.py`.
  A gateway must inject a transport; the router never builds its
  own HTTP client. This replaces the pasted gateway's
  `FrontierRouter(client=http_client)`, which did not match the
  pasted router's `__init__`.
- Orchestrator `boot()` must be defined as:
  `boot() = verify_systems() + connect to NATS + report readiness`.
  The pasted gateway called `orchestrator.boot()` on an object
  that only defined `verify_systems()`. Do not ship a gateway
  that calls a method its orchestrator does not have.
- Async resources (HTTP client, NATS connection) belong in a
  lifespan handler, not at module level — the pasted F1 fix had
  this right and it is kept: create on startup, close on shutdown.
- LiveKit minting, when it is built, stays server-side (this is
  the direction that helps SEC-01, the on-device secret issue).
  Room allowlist from the paste is kept as a starting point:
  `danny-1on1`, `aquarius-1on1`, `the-room-observation`.
  A single shared `API_SECRET` equality check is NOT per-user
  auth and is not sufficient as the final auth design.

## Explicitly NOT implemented here

- Video generation: `_submit_higgsfield`, `_submit_runway`, and
  the NVIDIA Cosmos endpoint were referenced in the paste but
  not supplied / not verified. Status: NOT_IMPLEMENTED.
- LiveKit token minting, NATS publishing, Postgres wiring,
  `docker-compose up`, CI runs. Status: NOT_RUN.
- Any provider call. Status: NO_LIVE_CALLS. The router tests use
  an injected fake transport only.
