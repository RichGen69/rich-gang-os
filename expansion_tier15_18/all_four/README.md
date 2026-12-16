# All four premium tiers — built 2026-10-30 on Richard's "All the above"

**What "all" means here, honestly:** all four tiers were built
as far as they can be built without spending money, without
Richard's keys/accounts, without a hired artist or auditor, and
without merging into verified code. The billed / live / hired
parts are listed as gates in each tier folder — they were NOT
done, and "all the above" in chat does not authorise them.

| Tier | Actually built today | Still gated on Richard |
|---|---|---|
| 1. Photoreal Sandbox | UE5 scaffold linked (existing, UE 5.4), stream contract with UNAVAILABLE as the only honest state, cost/decision record | GPU host + signalling server (recurring bill), UE5 artist, editor build + live pass, cast-list resolution |
| 2. Frontier Router | Fixed router (`frontier_router_fixed.py`) with explicit missing-key / no-transport errors, gateway contract fixing the boot()/client mismatch, 5/5 tests with fake transport only | Model IDs confirmed per provider, keys supplied by Richard himself, explicit live-call approval per provider; video generation still NOT_IMPLEMENTED |
| 3. Institutional Fortress | Audit brief + scope + contract hashes (6 files, 2026-10-30), fixed-defect record, hard no-mainnet rule | Professional audit engagement ($15k–$40k paste estimate, 4–6 weeks), TEE custody decision, multi-sig — none engaged/created |
| 4. Sovereign Edge | Edge spec + stdlib posture checker (cloud-free control plane with empty env, rusqlite single store, Room parked, LiteRT-LM after APK) | APK build (other_tcp switch — still Richard's step), device verification, LiteRT-LM spike + model/size pick, any hardware purchase |

**Conflicts preserved, not hidden:** Frontier Cloud (tier 2) and
Photoreal cloud GPU (tier 1) are cloud postures; Sovereign Edge
(tier 4) is an air-gapped posture. They can coexist as *options*
and as *separate modes* (local control plane vs cloud frontier
vs cloud stream), but they cannot all be "the" operating posture
at once. The build order that respects the locks: fortress audit
before any real funds, edge/APK before any on-device inference
claim, and a single primary posture picked before any recurring
cloud bill is started.

**Untouched:** `rich_gang_ai/` verified app and the verified
Rich Gang OS suites (room/vault/contracts/voice/workflows/
pipelines). This folder is additive only. No live provider call,
no deployment, no spend is recorded anywhere in it.

**Unified (2026-10-30, "Unifiy them"):** see
`../unified/` — one session with cognition and presentation as
separate axes, Fortress as an always-on layer, and the four
tiers as inputs to that session, not four systems.
