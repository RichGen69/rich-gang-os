# Tier 15 / Tier 18 bundle — intake and audit, 2026-10-30

Status: **PROPOSAL ONLY — NOT BUILT, NOT MERGED, NOT DEPLOYED, NOT VERIFIED.**
This file records Richard's 2026-10-30 paste ("Resume / Add all this") in
audited form. It does NOT change the verified Rich Gang OS tree
(room 21/21, vault 39/39, contracts 31/31, voice 26/26, D8 19/19,
workflows 13/13, pipelines 8/8 on the 2026-10-30 re-verification).
No file in `room/`, `vault/`, `contracts/`, `voice/`, `workflows/`,
`pipelines/`, or `arbitrage/` was edited by this intake. No live provider
was called, no key was supplied or stored, no contract was deployed,
no GPU / TPU / cloud resource was provisioned, and no money was spent.

Standing law applied: no mock data, no mock math, no hallucination.
Anything below marked UNVERIFIED is a claim from the paste, not a fact
established in this environment. Invented figures were not relabelled
as demo/concept — they are listed as invented/unverified and kept out
of production code.

## 1. The premium menu — the four choices, and why "all" is not a choice

| Choice | Paste claim | Audit note |
|---|---|---|
| 1. Photoreal Sandbox — UE5 + MetaHuman + Pixel Streaming | 4K60, Lumen, sub-100ms, AWS g5.2xlarge ~$0.50–$1.00/GPU-hr, ~$360–$720/mo for one dedicated node, needs a UE5 artist | Cost is an estimate, not a quote. No GPU, UE5 project, MetaHuman rig, or artist exists here. The existing Room UI work is a React/Three.js scaffold + a Flutter pixel-stream client reporting UNAVAILABLE — not a UE5 stream. Sub-100ms is a target, never measured here. |
| 2. Infinite Brain — frontier API routing | GPT-4o / Claude 3.5 Sonnet / o1-preview in the menu text; ~$500–$2,000/mo | Estimate, not a bill. Conflicts with Choice 4's zero-cloud posture (see below). No API keys are on record for this router. |
| 3. Institutional Fortress — audit + TEE + ZK | Spearbit / Trail of Bits audit $15,000–$40,000 one-time + $1,000/mo TEE, 4–6 weeks | Estimate and timeline from the paste only. The vault in this tree is explicitly UNAUDITED. TEE custody here is still a diagram label, not a system. This is the only choice that addresses real funds, and it is a prerequisite, not an add-on, before any mainnet money. |
| 4. Sovereign Edge — air-gapped hardware | Mac Studio M3 Ultra or Threadripper / RTX 4090 rig $5,000–$8,000 one-time, $0/mo, Llama 3.1 405B or Qwen 2.5 72B via Ollama | One-time hardware estimate only. Directly conflicts with Choices 1 and 2 (cloud GPU + cloud frontier APIs) and with the paste's own "$0.00 local" HTML header. A 405B model on a single listed rig is a paste claim, not a tested configuration here. No model was downloaded or run. |

**Conflict that needs Richard's pick:** Choices 2 and 4 cannot both be
the operating posture — cloud frontier routing vs air-gapped zero-cloud.
Choice 1 (cloud GPU 24/7) also breaks the air-gapped posture. "Add all
this" therefore cannot mean "deploy all four at once" without a budget
and a posture decision. The intake below preserves all four as options;
the build step must pick one primary posture first.

## 2. Frontier router — `reasoning/frontier_router.py` (UPDATED in paste)

Paste model table, all **UNVERIFIED as available model IDs in this
environment** — do not call them until each is confirmed against its
provider's own docs/account, with a key Richard supplies himself:

- reasoning: anthropic / `claude-opus-5.5`, 8192 tokens
- fast: openai / `gpt-6.1-sol`, 4096
- vision: google / `gemini-4-argon`, 4096
- edge: nvidia / `nvidia/nemotron-3.5-bolt-74b`, 4096
- open_weight: moonshot / `kimi-k3.1-pro`, 8192

Video table, also UNVERIFIED: `veo-3.1` (cinematic), `kling-4.0`
(action), `runway-gen-4.5` (filmmaking), `nvidia-cosmos` (simulation).

Code defects / gaps in the pasted router as supplied:
- `_call_anthropic`, `_call_openai`, `_call_google`, `_call_moonshot`,
  `_submit_higgsfield`, `_submit_runway` are referenced but not supplied
  ("other methods remain unchanged") — the file as pasted does not run
  end-to-end.
- NVIDIA Cosmos endpoint `https://api.nvidia.com/v1/cosmos/generate`
  with `{prompt, resolution: 1080p, duration_seconds: 10}` is
  UNVERIFIED — treat as a guessed endpoint until confirmed from NVIDIA
  docs, not as a working API.
- The NVIDIA NIM test snippet uses a placeholder key
  `nvapi-your-key-here` and a local Docker image tag that was not
  pulled or run here. No NVIDIA key is on record.
- The router's `temperature: 0.2` and token caps are paste choices,
  not tuned/measured values.

## 3. Tier 15 gateway, orchestration, CI — and the F1–F8 fixes

Original Tier 15 `api/main.py` defects F1–F8 as listed in the paste are
plausible on their face (module-level AsyncClient, unchecked NATS
publish, unrestricted LiveKit rooms, unconditional systemctl,
depends_on without healthchecks, missing frontend Dockerfile,
cargo-audit not installed, flutter test without pub get). The pasted
"fixed" versions improve F1–F3, F5–F8 in form, but are **still not a
runnable stack as pasted**:

- Fixed `api/main.py` calls `orchestrator.boot()` and
  `FrontierRouter(client=http_client)`, while the pasted orchestrator
  defines `verify_systems()` (not `boot()`) and the pasted router's
  `__init__` takes no client argument and creates its own AsyncClient.
  Those two files do not fit together without a further edit.
- Fixed LiveKit minting restricts rooms to
  `{danny-1on1, aquarius-1on1, the-room-observation}` — an improvement
  over minting any room — but authentication is still a single shared
  `API_SECRET` equality check. That is not per-user auth, and it does
  not by itself fix SEC-01: it moves minting server-side (good
  direction), but only if the secret actually stays server-side and
  the gateway is actually deployed. It is not deployed here.
- Fixed `docker-compose.yml` adds healthchecks, but: the NATS
  healthcheck uses `wget` against `:8222/healthz` (whether that binary
  exists in the `nats:latest` image was not verified here), and the
  Postgres password is hardcoded in the paste as `danny_secret`.
  That value must never be used as a real password; a real deployment
  needs a generated secret in `.env`, not in the compose file.
- `requirements.txt` pins are paste pins (fastapi 0.110.0, etc.);
  they were not installed or tested here.
- CI fixes (install cargo-audit, `flutter pub get` before test) are
  sensible, but the pipeline was not run here — no CI pass is claimed.
- `.env.example` in the paste is a template of placeholders only.
  No real key was entered. The `Makefile` (`make boot`) was not run:
  `docker-compose up` would provision NATS/Postgres/API/Room and is
  a deployment step needing Richard's explicit go-ahead, not an
  intake step.

Go-live checklist in the paste (Sepolia deploy, $100 USDC soak,
48-hour soak, mainnet deploy, Gnosis Safe, Cloud Burst, LiveAvatar
production tier) is **NOT executed and NOT approved by this intake**.
Phase 3 in particular requires Choice 3 (audit) first. Nothing in
this intake authorises mainnet funds.

## 4. Flutter home screen (`home_screen.dart`)

This is a **UI mockup, not a wired screen**, as pasted:

- `vaultBalanceProvider` is hardcoded to `500.00`; `liveRoomProvider`
  is hardcoded to `'active'`.
- Header shows `3,280` diamonds, the feed shows `2.4K` viewers,
  `NO MERCY — LIVE EDIT`, `128 BPM` — all hardcoded strings, not
  telemetry. Under the no-mock-data rule these must never ship as
  if they were live values.
- Avatar assets `assets/avatars/{kiko,willow,chosen,kai,reaper,rg}.jpg`
  and `assets/images/chosen_live_room.jpg` are referenced but do not
  exist in this tree as those files. The roster names (Kiko, Willow,
  Chosen, Kai, Reaper, RG) also do not match the verified app roster
  (Danny leads; Dan, Rich, Crazy Kelly, Freddy, Tammy, Sally, Leo,
  Capricorn, Aquarius are configured) — a register/identity conflict
  to resolve before any adoption, not a silent rename.
- Riverpod providers are labelled "simplified for illustration" in
  the paste itself. The mapping note (Vault tab = DannyAISweepVault
  on Base Mainnet) is a design mapping, not a wired integration.

## 5. Willow quantum circuit + GPU / QPU dispatch

- `willow_pipeline.py` as pasted targets `cirq_google.devices.Willow105`
  and `cirq_google.WILLOW` (FSimGate(pi/2, pi/9)) with PhasedXZ gates.
  This was **not executed here**: no Cirq install, GCP project, or
  Willow access is on record, and no hardware job was submitted.
  The local-simulation histogram in the paste is a simulation claim,
  not a result produced here.
- GPU dispatch (`qsimcirq`, `use_gpu=True`, `gpu_mode=1`) and the
  GKE H100 cluster command (`gcloud container clusters create
  quantum-gpu-cluster ... --accelerator type=nvidia-tesla-h100,count=8`)
  were not run. That command would provision billed cloud resources.
- The hybrid diagram (Room AI crew → GKE GPU cluster + Quantum
  Engine → combined dashboard) is an architecture sketch, not a
  running system.
- No quantum result is claimed for Rich Gang OS from this bundle.

## 6. Tier 18 photonic ring + HTML dashboards

### Rust SPSC ring — two versions pasted, one with a real bug
- First version (`SpscPphotonicRing`, note the typo in the name):
  `push` does `head.store((head + 1).wrapping_add(1), ...)` and `pop`
  does the same for tail — each step advances by **2, not 1**.
  That wastes half the 1024 slots and breaks the full-check
  `((head + 1) & MASK) == (tail & MASK)`, which assumes a step of 1.
  Do not adopt this version. The second ("photonic bus") version uses
  `wrapping_add(1)` correctly for head/tail.
- Both versions allocate with raw `alloc` + `Box::from_raw` and
  `UnsafeCell` — unsafe code that needs a safety audit (initialisation,
  drop of uninitialised slots, Send/Sync justification) before any
  production use. The existing verified app ring (`ring_ipc.rs`,
  protocol v2 with CRC-32, `ring_path` disabled by shipped config)
  is a different, tested design; this Tier 18 ring is not a drop-in
  replacement for it.
- "Sub-picosecond" / "0.0004 ms" bus latency in the paste and HTML
  is **not a measurement**. No latency was measured for this ring
  here, and picosecond-scale in-memory transfer is a marketing
  figure, not a CPU cache latency. The HTML header's
  `FFI STATUS: 0 (SUCCESS)` and `BUS LATENCY: 0.0004 ms` are
  hardcoded display strings.
- `tier18_ffi_execute` (cmd 1/2 → 0, else −1, panic → −99) is a stub
  dispatcher, not an execution engine. It proves panic containment
  shape only.

### Tier 18 HTML (quantum lattice + vault + mesh)
- Hardcoded: vault `418.50 USDC / $500 Target` (83.7%), "Force Sweep"
  and "Halt" buttons that only show browser `alert()`s — they do not
  call any contract. Mesh log lines (Tiffany/Kelly) and the
  "Directive acknowledged" reply are scripted strings. No on-chain
  action happens from this page.
- The Three.js torus + 600 particles and the SPSC canvas are
  visualisations, not telemetry from a running ring.

### THE ROOM HTML (gold / obsidian command center)
- Also a **demo UI, not a connected app**: 5 tabs (Talk, Chat, Crew,
  Memory, Settings) are real tab-switching JS, but the content is
  mock — FTS5 search filters a 4-row `mockDatabase` in JS, chat
  replies are scripted ("Instruction processed through local FTS5
  RAG..."), ring-buffer canvas is an animation, TPU controls
  ("256 Active", "Healthy", "Auto-Sync") are static labels, and the
  header claims `$0.00 (Local)` and `MediaPipe GPU: Active` without
  any backend proving either.
- The manifest snippet (`THE ROOM // Rich Gang`, theme `#ffb300`)
  is a PWA manifest fragment only; no PWA was built or installed here.
- Crew cards (Chosen, Kiko, Willow, Kai, Reaper) repeat the same
  roster-name conflict as §4. The "Chosen" boss framing also
  conflicts with the established chain of command (Richard → Agent
  Rich → all other agents; Danny is the flagship copy in the app).
  Do not merge roster names without Richard resolving that.

## 7. Sovereign daemon + Room FTS5 + TPU JobSet (closing paste)

- Tokio daemon snippets: the "response" is a **simulated string**
  (`CHOZEN_AI_KERNEL_RESPONSE: Processed prompt under 0.05ms`) —
  explicitly a simulation in the paste itself, not inference.
  `num_cpus` is used but no Cargo manifest is supplied; unused
  imports (`sleep`, `Duration`, `Arc`, `tokio::fs`) are present.
  Sub-0.05ms is a paste assertion, not a measurement here, and it
  contradicts the voice latency budgets already on record as
  unverified targets. This is a separate spike-shaped sketch, not
  the verified `spikes/v5_007_tokio_sovereign_kernel/` (which
  honestly returns a no-provider error for inference).
- Kotlin Room FTS5 snippet: `@Fts5` entity with a `rowid` column
  and a DAO that inserts the FTS row manually is the shape that
  **already needed fixes** in the verified app work (FTS primary-key
  and contentEntity trigger fixes, query sanitising, KSP version).
  As pasted it is uncompiled and unwired. **Update from a parallel
  chat the same day (locked decision, 2026-10-30): Rust rusqlite is
  the single conversation store; Room stays parked and unwired —
  do not run both as live writers. On-device inference, when spiked,
  is LiteRT-LM, not MediaPipe, and only after the APK builds and is
  device-verified.** So this paste's Room snippet and its MediaPipe
  LLM Inference claims are parked/superseded, not adopted.
- GKE TPU v6e JobSet + cluster-toolkit blueprint: topology `4x4`,
  `ct6e-standard-4t`, region `us-east5`, `authorized_cidr: 0.0.0.0/0`.
  The open CIDR is insecure as pasted and must be restricted before
  any use. No cluster was created, no quota was checked, no cost
  was quoted. The MTC CSI driver (`checkpoint.gke.io`) and JobSet
  API version are paste claims, not verified against a live cluster.
- The blueprint's Principle 1 ("zero-cloud, $0.00 overhead") directly
  contradicts its Principle 4 (elastic TPU cloud scaling) and the
  Tier 15/Choice 1–2 cloud items above. That tension is preserved
  here, not smoothed over: pick a posture (§1) before building.

## 8. What this intake deliberately did NOT do

- No merge into `rich_gang_ai/` (verified app) or into the verified
  Rich Gang OS suites. No test count changed. No APK, contract
  deployment, Docker boot, cloud provisioning, or provider call.
- No key, secret, voice ID, avatar ID, wallet address, or GCP
  project was invented, entered, or stored. Placeholder strings in
  the paste (`nvapi-your-key-here`, `sk-...`, `danny_secret`,
  `0xYourDeployedVaultAddress`) remain placeholders.
- No cost was committed: Choice 1–4 figures are paste estimates.
  Any spend needs Richard's explicit approval for that item, with
  a real quote/account, not this intake.
- No persona merge: the paste's "Chosen" boss / Kiko / Willow /
  Kai / Reaper crew, and the Tier 18 "Tiffany AI / Kelly AI" mesh
  lines, are not merged into Danny's flagship definition or the
  42-entry registry. The persona-register decision (calm operator
  vs unfiltered/unhinged Danny) is still open.

## 9. Sane next build order, if Richard picks a posture

1. Pick ONE posture: (a) Sovereign Edge, (b) Frontier Cloud, or
   (c) Photoreal Sandbox — they cannot all be primary.
2. If any real funds are ever in scope: Choice 3 audit + custody
   first. No mainnet step before that, regardless of posture.
3. Fix the Tier 15 gateway fit (orchestrator `boot()` vs
   `verify_systems()`, router client injection) and run it locally
   with dummy keys only, behind localhost, before any cloud step.
4. Replace every hardcoded dashboard number with a real source or
   an explicit "unavailable" state — the Flutter screen and both
   HTML dashboards need that pass before they are shown as products.
5. Resolve roster names (Chosen crew vs Danny-led 42 registry)
   and the Room-vs-rusqlite writer decision before wiring any
   FTS5/ring/dashboard code into a shipped build.

## Source note

The paste itself is very long and multi-author in style (menu,
router, Tier 15, defect table + fixes, SITREP, Dockerfiles,
.env.example, Makefile, Flutter screen, Willow, Tier 18 ring + HTML,
TPU blueprint, Room HTML, sovereign daemon, Room FTS5, JobSet).
This audit summarises it by section rather than re-pasting it
verbatim, so the file stays checkable. The section-by-section
claims above are the intake record; the original paste remains in
the conversation transcript for reference.
