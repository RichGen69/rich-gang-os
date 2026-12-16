# Choice 4 — Sovereign Edge: built as a local posture, not a purchase

Status: **SPEC + LOCAL CHECKS ONLY. No hardware bought, no model
downloaded, no cloud call made.**

## What "sovereign edge" means here

- The Rich Gang OS Room, vault tests, and voice unit tests already
  run locally (localhost NATS, local EVM, stdlib Python). This tier
  is a posture statement for that local stack: when edge mode is on,
  no frontier provider, GPU cloud, or TEE service is required for
  the local control plane to run its tests and demo.
- It does NOT mean the whole product is air-gapped today: the
  verified app still has cloud provider wiring in code (keys only,
  never called here), and voice live stages are gated on Richard's
  keys. Edge mode does not erase those gates.

## Locked decisions this tier must respect (2026-10-30, parallel chat)

- **Rust rusqlite is the single conversation store.** Room FTS5
  stays parked and unwired. This tier adds no second live writer.
- **On-device inference, when spiked, is LiteRT-LM, not MediaPipe**
  (MediaPipe LLM Inference is maintenance-only), and that spike
  comes **only after the APK builds and is device-verified**.
  The paste's MediaPipe GPU claims are therefore NOT adopted here,
  and no model file (Qwen, Llama, or otherwise) is chosen or
  downloaded in this intake.
- The paste's hardware list (Mac Studio M3 Ultra or
  Threadripper / RTX 4090 rig, $5,000–$8,000) is an estimate only.
  No rig was bought, specced to a vendor, or benchmarked here.
  A 405B local model on a single listed rig is a paste claim,
  not a tested configuration.

## What was actually built in this intake

- `edge_mode.py`: a stdlib-only checker that reports edge posture
  from environment facts (cloud provider keys absent/present,
  local store decision) without making any network call. It does
  not claim a device can run a model — it only reports whether
  the local posture is currently cloud-free for the OS control
  plane.
- This spec, as the decision record. The next real edge step is
  not a purchase: it is the APK build (blocked on Richard's
  other_tcp switch in the Muse web app — a parallel-chat browser
  attempt to flip it failed because muse.ai itself was blocked
  in the VM browser, so the change still has to be made by
  Richard where muse.ai loads), then device verification, then
  the LiteRT-LM spike.

## Gates before any edge claim can be upgraded

1. APK builds + device-verified run on the A16.
2. LiteRT-LM spike with a named model + size budget from Richard.
3. Hardware purchase, if any, from Richard's own account/budget —
   not authorised by "all the above" in chat.
