# Advanced Preparation Pack — All Advanced Tracks — 2026-10-31

Richard said "All the above" on 2026-10-31, after the advanced-only
options. This pack is the preparation for all of them.

## What "All the above" means here — and what it does not

It means: prepare every advanced track, in order, with its state and
its gate written down. It does NOT mean, following the standing rule
from 2026-10-30:

- No payment, spend, or hiring is authorized.
- No key is created, supplied, or used.
- No contract is deployed, no service is provisioned, no trade is
  executed, no capital is moved.
- A blanket "all" is not a per-action approval. Each live step still
  comes back to Richard as that specific action, with silence meaning
  denied.

No live step was taken while building this pack.

## State re-verified tonight (2026-10-31, CDT)

- Voice / provider keys: re-ran `voice/check_keys.py` — still
  9 required items missing, same baseline as 2026-10-30. No provider
  calls were made, and no key values were shown.
- Anchor / Solana tools: `anchor`, `solana`, and
  `solana-test-validator` are absent from this VM's PATH.
- GPU: no `nvidia-smi`, no `/dev/nvidia*` in this VM.
- Real arbitrage engine: paper only, 0 net-positive routes
  (2026-10-23: 87 quotes; 2026-10-31 smoke: 14 quotes).
- Existing OS contracts: Solidity AgentEscrow / ArbitrageExecutor,
  32/32 local Foundry tests, unaudited, not deployed. Vault 39/39.

## Track 1 — Anchor contract to devnet first

Current state:
- The pasted Solana `hsc_executor` / `rich_gang_sovereign` code is
  supplied material only. It has not been built with Anchor here,
  not tested on a local validator here, and not deployed.
- The existing OS contracts are a different stack (Solidity), so
  they do not count as a Solana deployment.

Preparation order (none of these steps is live yet):
1. Install / verify an Anchor toolchain in an isolated directory.
2. Build the pasted contract there, fix compile errors honestly,
   and report them instead of hiding them.
3. Run its Anchor test suite on a local validator.
4. Only then, with Richard's explicit devnet approval and a devnet
   wallet he controls, deploy to devnet with test tokens.

Gate still needed from Richard:
- Devnet wallet choice, and an explicit "deploy to devnet" approval
  for that exact contract. Mainnet is a separate, later gate.

## Track 2 — Live Jito / DEX arbitrage

Current state:
- No exchange account, no API key, no capital, no Jito bundle sent.
- The omni paper simulation ($13,500/month trading) is arithmetic
  on unverified assumptions, not a measured edge.
- The real paper engine, which uses real public quotes plus taker
  fees and withdrawal logistics, has found no net-positive route.

Preparation order:
1. Paper-first: keep running the real engine and require a
   measured, repeatable net-positive route before any live bundle.
2. Define caps, venues, and a per-trade Ed25519 human-approval
   step, with halt as the default on any failure.
3. Only then, with Richard's specific live approval, accounts,
   keys, and capital amount, prepare a single live test.

Gate still needed from Richard:
- Exchange accounts, keys (via the secure flow, never in chat),
  capital amount, venue list, and a per-action live approval.

## Track 3 — Frontier multi-agent orchestrator

Current state:
- Frontier router in `expansion_tier15_18/all_four/frontier/`:
  fixed router with explicit missing-key / no-transport errors,
  5/5 tests on fake transport only, no live calls.
- Video generation is NOT_IMPLEMENTED in that scaffold.
- Provider keys: 9 items missing (see state above). The pasted
  model names, including the `gpt-6-astra` default, are unverified
  in this environment.

Preparation order:
1. Richard picks verified model names his accounts actually have.
2. He supplies keys through the secure flow.
3. Re-run the router against real provider endpoints in a
   read-only / test call first, and report failures honestly.

Gate still needed from Richard:
- Provider accounts, verified model names, keys, and a budget.
  No key is to be pasted in chat.

## Track 4 — UE5 GPU host for pixel streaming

Current state:
- Photoreal spec and stream contract exist in
  `expansion_tier15_18/all_four/photoreal/` and in
  `rich_gang_room_ue5/`. The Flutter pixel-stream client still
  reports UNAVAILABLE. No GPU host, no signalling server, no
  stream, no price has been provisioned or quoted.

Preparation order:
1. Richard picks a provider and GPU type, and a budget row.
2. Provision a host and signalling server only after that pick.
3. Test stream latency and fallback to the standard UI when the
   stream is unavailable, with no silent fallback claim.

Gate still needed from Richard:
- Provider, GPU type, budget, and host row. Cloud GPU also
  conflicts with the $0 / air-gapped posture, so one primary
  posture must be picked first — "all" cannot be the posture.

## Track 5 — Sovereign vault to mainnet / staking

Current state:
- Solidity contracts 32/32 local, vault 39/39, audit-readiness
  pass done. That pass is explicitly NOT a professional audit.
- Open items from that pass: executor admin is owner-direct
  versus vault proposal-gated, storage growth, token assumptions,
  and a non-upgradeable deployment-final design.

Preparation order:
1. Richard engages and pays a professional auditor of his choice.
2. Fix audit findings, then re-run the full local suite.
3. Prove key custody under the operator-key plan, with no real
   key generated or held by an agent.

Gate still needed from Richard:
- Auditor engagement, custody proof, his operator key, and an
  explicit mainnet deployment approval for that exact contract.
  Staking capital is a separate allocation decision, and it
  cannot be the same dollars already counted as trading capital.

## Decisions needed, one per track

1. Anchor: devnet wallet + explicit devnet approval? (mainnet: no)
2. Jito: exchange accounts + keys + capital + venue list?
3. Frontier: verified model names + provider keys + budget?
4. UE5: provider + GPU type + budget + host row?
5. Vault mainnet: auditor + custody proof + explicit mainnet approval?

Answer any one, and that track moves to its next preparation step.
Answering one does not authorize the others.
