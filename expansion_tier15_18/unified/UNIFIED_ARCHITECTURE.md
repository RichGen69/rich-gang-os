# Rich Gang OS — Unified architecture (2026-10-30)

One system, not four products bolted together. Code in this
folder (`unified.py`, stdlib only) is the runnable contract for
the design below. Tests: `test_unified.py`.

## The unification trick

The four tiers did not merge by averaging them. They merged by
separating what was conflated:

- **Cognition** and **presentation** are independent axes.
  A session has one cognition value and one presentation value
  at a time. It cannot be both edge and frontier cognition for
  the same task, and it cannot be both standard and photoreal
  presentation for the same view — but it *can* be frontier
  cognition with a standard UI, or (later, after the LiteRT-LM
  spike) edge cognition with a photoreal stream. That is how
  "all four" coexist without lying about being air-gapped
  while calling cloud APIs.
- **Fortress is not a fourth mode. It is a layer, always on.**
  It wraps both axes and the vault, in every mode. There is no
  mode in which approval, caps, halt, or audit status turn off.

```
Richard (human approval, ultimate boss, creator/founder)
  └─ Agent Rich — Chosen One Rich, Host / Swarm Commander
       (day-to-day in The Room; does NOT stand between
        Richard and any agent; every agent works for
        Richard directly too)
       └─ Danny — flagship lead (see Roster below)
       └─ all other agents
            │
  ┌─────────┴─────────────────────────────┐
  │ FORTRESS LAYER (always on)            │
  │ halt immediate · halt lift protected  │
  │ caps · hash-chain audit · UNAUDITED   │
  │ = NO mainnet, NO real funds           │
  └─────────┬─────────────────────────────┘
            │
  ┌─────────┴──────────────┬──────────────┐
  │ COGNITION (one)        │ PRESENTATION │
  │ edge (default)         │ standard     │
  │   └ no LLM runtime yet │   (default)  │
  │   └ LiteRT-LM after    │ photoreal    │
  │     APK + device       │   (UE5 host) │
  │ frontier (opt-in,      │   └ no host  │
  │   approved, keyed)     │     = UNAVAILABLE
  └────────────────────────┴──────────────┘
  Core underneath (existing, not re-built here):
  Room control plane (Rust, local NATS/JetStream) +
  rusqlite single conversation store + voice worker
  (code-complete-not-run, gated on Richard's keys).
```

## Defaults — the safe starting position

`unified_config.example.json` in this folder:

- cognition = edge, presentation = standard
- fortress = always on, audit = unaudited, vault deployed = false
- frontier enabled = false, photoreal enabled = false
- single store = rust_rusqlite, Room FTS5 = parked/unwired
- on-device inference = LiteRT-LM spike only after APK +
  device verification (locked decision, 2026-10-30)

Downgrading to edge/standard is always allowed. Upgrading an
axis to a cloud value (frontier cognition, photoreal
presentation) is a PROTECTED action: it needs a human approval
in production (operator-key, hash-bound, single-use, expiring —
the mechanism already built in `room/` and `vault/`). In this
scaffold the verifier is injected; the default denies all.

## No silent fallback — the rule that makes unification honest

- Frontier key missing → explicit MissingKeyError, no call.
- Frontier transport missing/failing → explicit error, no call.
  It does NOT fall back to another model, to a cheaper model,
  or to a simulated local answer.
- Photoreal host missing → stream_status = UNAVAILABLE with a
  reason, frames = None. It does NOT show a static image or an
  animation as if it were a stream.
- Edge chat → explicit LocalInferenceUnavailable naming the
  LiteRT-LM gate. It does NOT return a canned "AI" reply.
  (The verified app's Danny chain and the Tokio spike's
  no-provider error follow the same rule; this scaffold does
  not duplicate either engine.)
- Vault balance → None / unknown. The demo-page 418.50 USDC
  figure is not carried into the unified system.

## Roster — unified without merging names

- **Danny** is the flagship lead in the app (index 0, 42-entry
  registry: 10 configured + 32 registry-only at last count).
  Voice still UNCAST — Richard's ElevenLabs pick is the one
  remaining item.
- **Chosen / Chosen One Rich** is the same Host figure: the
  paste's Flutter crew "CHOSEN — BOSS" maps to Chosen One Rich,
  not to a new character. No new roster entry is created.
- **Kiko, Willow, Kai, Reaper** (paste Flutter crew) and
  **Tiffany AI / Kelly AI** (Tier 18 mesh log) are NOT mapped
  into the app registry by this unification. They remain paste
  names, proposal only. Mapping them by guesswork would invent
  roster entries, which the standing rule forbids.
- **Persona register — resolved in a parallel chat the same
  day (2026-10-30), recorded in MEMORY:** DUAL REGISTER.
  OS Danny keeps the paste's operator register; app Danny
  keeps his unfiltered register untouched; reversible on
  Richard's word. This unified doc follows that resolution
  and does not reopen it. Detail: `persona/PERSONA_MAPPING.md`
  and `persona/danny_refusal_policy.json`.

## What is unified, and what is still separate (honestly)

Unified here:
- One session object, one config shape, one health() view,
  one approval rule, one vault status, one stream status.
- The four tier folders under `../all_four/` are now *inputs*
  to this session, not four systems: edge spec → default
  cognition, frontier router → frontier cognition adapter,
  photoreal spec → presentation adapter, fortress brief →
  the always-on layer.

Still separate, by design:
- The verified app (`rich_gang_ai/`) is NOT merged into this
  scaffold. Its Danny chain, Room screen, and release gate
  stay where they are. This unified code is a standalone
  contract for the OS side, in the same spirit as the
  standalone OS tree itself.
- The Room Rust control plane, vault contracts, and voice
  worker are referenced, not re-implemented. Their suites
  (room 21/21, vault 39/39, voice 26/26, workflows 13/13,
  pipelines 8/8 on 2026-10-30; contracts 32/32 after the
  parallel-chat audit-readiness fix to ArbitrageExecutor)
  are not re-run or re-claimed by this folder.
- Provider-key onboarding now has its own kit from the
  parallel chat (`voice/KEY_SETUP.md` + `check_keys.py`,
  baseline 9 required items MISSING). This unified config
  points to that kit instead of duplicating a key list, and
  no key is stored here.

## Gates that unification does NOT waive

1. Professional audit + proven custody before any mainnet
   step. The parallel-chat audit-readiness pass is NOT a
   professional audit.
2. APK build + device verification before any LiteRT-LM
   inference claim (other_tcp switch is still Richard's step
   in a browser where muse.ai loads).
3. GPU host + signalling server + UE5 artist before any
   photoreal stream claim.
4. Provider model IDs confirmed + keys supplied by Richard
   himself + explicit live-call approval before any frontier
   call. Video generation remains NOT_IMPLEMENTED.
5. Any recurring bill (GPU node, frontier tokens, TEE
   service, hardware) needs Richard's separate budget
   approval — "unify them" and "all the above" do not
   authorise spend.
