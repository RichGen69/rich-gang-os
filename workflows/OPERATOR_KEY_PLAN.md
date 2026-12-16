# Operator-key custody plan — replacing the demo key with Richard's real key

**Status: PLAN ONLY. No real operator key has been generated, and the
demo key has NOT been deleted** — demos still use it, and deleting it
now would break the approval-gate demonstrations without replacing
them with anything. This plan is the deliverable; the key itself is
Richard's to generate and hold, by the steps below, when he is ready.

## Why this key matters more than any other key in the tree

The operator key is the human-approval key. It is the ONLY key that can:

- approve Room actions (`room.approval.decision` — the Room rejects
  agent keys and its own key on that subject),
- approve vault proposals on-chain (`approveProposal` — owner only),
- pass a workflow's `RICHARD_APPROVAL_REQUIRED` gate (the runner holds
  only the public key and cannot sign).

Whoever holds this key can approve spends above cap, cap changes, key
rotations, guardian changes, and halt lifts. It cannot move funds by
itself and it cannot impose a halt — but it is the single key whose
compromise turns every approval gate into an open door. Custody of
this key IS the security of the human-approval system. There is no
technical substitute for holding it properly.

## What exists today (demo only — must be replaced, never reused)

- `workflows/state/demo_keys/operator_secret.hex` (mode 0600) and
  `operator_pubkey.hex`, generated in this sandbox by
  `workflows/operator_keygen.py` (Ed25519, `secrets.token_bytes(32)`).
- The Room demo config `room/config/operator.example.json` pins a
  DEMO `operator_public_key` (locally generated example keys, seeds
  7/9/21 — labelled as such in the file).
- Every trace that consumed a demo approval labels it LOCAL DEMO.

The demo secret lives on a shared VM filesystem. Treat it as
**already known to the environment**: it must never approve a real
action, and the rotation procedure below deletes it as its final step.

## The plan — generating Richard's real operator key

Do this offline, on a machine Richard controls, with no one watching
and no clipboard or chat involved at any step.

1. **Generate offline.** On an air-gapped or freshly-booted machine,
   generate a fresh Ed25519 keypair with a reputable tool (the
   workflow tree's `ed25519_rfc8032.py` primitives, `ssh-keygen`,
   or a hardware wallet's Ed25519 support — any tool whose output is
   a standard 32-byte Ed25519 secret and 32-byte public key). Do NOT
   reuse any existing key (no SSH key, no exchange API key, no
   wallet key): this key's only job is operator approval.
2. **Record the public key + fingerprint.** The public key is not
   secret — it is what gets pinned in configs. Record its
   fingerprint (`key_fingerprint` in `workflows/approval.py`) and
   verify it character-for-character when pinning it later. A
   single-character error pins the wrong key and locks Richard out
   of his own approvals.
3. **Store the secret in exactly one custody option** (trade-offs
   stated plainly — Richard picks one; this plan does not pick for
   him):

   | Option | Pros | Cons |
   |---|---|---|
   | Hardware security key / hardware wallet with Ed25519 support | Secret never leaves the device; signing happens on-device; loss of the machine does not lose the key | Costs money; needs a backup plan (see §5); device must support raw Ed25519 signing of the approval payload |
   | Encrypted USB + strong passphrase, stored offline (safe / lockbox) | Cheap; fully offline; simple to understand | Passphrase loss = key loss; USB can degrade — keep two copies in separate locations |
   | Paper backup (secret hex printed, sealed) + encrypted digital copy | Immune to digital theft; survives device loss | Paper can be read by anyone who finds it; must be sealed and stored like cash; transcription errors possible — verify by re-deriving the public key from the paper copy |
   | Password manager vault (reputable, with hardware second factor) | Convenient; backed up; access-controlled | The vault becomes the target; a vault breach exposes the key; still better than a plaintext file on a shared VM |

   **Never acceptable:** the secret in this repo, in any chat, in an
   email, in a cloud note, on a phone screenshot, or on any machine
   that also runs agents. The current demo secret's location (a
   sandbox state directory) is exactly the pattern the real key must
   never follow.

4. **Pin the public key.** In each place that verifies approvals,
   replace ONLY the public key value — never paste the secret
   anywhere near a config:
   - Room: `operator_public_key` in the operator config (format:
     base64, as in `room/config/operator.example.json` — convert the
     hex public key to base64; verify the fingerprint matches step 2
     after conversion).
   - Workflows: `workflows/state/operator_pubkey.hex` — a NEW file
     holding only the real public key in hex (the runner reads the
     public key; it must never be given the secret).
   - Vault (on-chain): the owner address is set at deployment and
     is immutable — pinning here means deploying the vault with the
     owner address derived from Richard's real key material, which
     is a deployment-time decision, not a config edit. Do not deploy
     the vault until this is settled.
5. **Back up before first use.** Make the backup FIRST (second copy
   in a separate location, per the chosen option), then verify the
   backup by re-deriving the public key from it and comparing
   fingerprints. A key with no verified backup is a future lockout:
   if the only copy is lost, no approval can ever be granted again
   — halts could never be lifted, caps never changed, rotations
   never approved. The vault's owner is immutable, so a lost owner
   key can strand a deployed vault permanently. This is the highest
   consequence in the whole plan and the reason step 5 comes before
   any real use.
6. **Prove it end-to-end (still no real funds).** With the real
   public key pinned in a LOCAL config only: file a test approval
   request, sign it with the real secret offline, verify the Room
   and the workflow runner both accept it, then confirm an agent
   key's signature is still rejected. This proves the pinning
   without risking anything real.
7. **Rotate out the demo key.** Only after step 6 passes:
   - Replace the demo public key in every config with the real one
     (step 4).
   - Delete `workflows/state/demo_keys/operator_secret.hex` and
     `operator_pubkey.hex` from the sandbox, and record the
     deletion (date, files, operator) in the demo-keys README — the
     deletion itself is logged, so a future reader can see the demo
     key is gone rather than wondering whether it still exists.
   - Re-run the approval test suites (`workflows/test_approval.py`,
     Room `approval_tests`) against the new pinning to confirm the
     gate still works and the demo key no longer verifies anything.

## Rotation after the real key is live

- **Planned rotation:** generate a new keypair by the same offline
  steps; pin the new public key via an approved action (Room: an
  approved `capability_grant`-class decision is NOT the mechanism —
  operator-key rotation is itself an owner action in the Room config
  and, on-chain, a `KeyRotation`-style owner action where
  applicable); verify the new key with a test approval; then revoke
  the old key by removing its pinning everywhere and recording the
  revocation. Never have two live operator keys longer than the
  rotation window.
- **Emergency rotation (compromise suspected):** FIRST halt
  everything the key can approve (halts are immediate and need no
  approval — that property exists for exactly this moment), THEN
  rotate by the planned steps, then lift halts only with the new
  key. A compromised operator key must be treated as a full
  approval-gate breach until rotation completes.
- **Guardian as backstop (vault only):** the vault's guardian can
  halt but cannot approve. If the operator key is lost (not
  compromised), the guardian cannot rescue approvals — only a new
  deployment with a new owner can. This is why step 5 (verified
  backup) is non-negotiable.

## Checklist — Richard's steps, in order (nothing here is done yet)

- [ ] Generate a fresh Ed25519 keypair offline (never reuse an existing key)
- [ ] Record public key + fingerprint; verify character-for-character
- [ ] Choose a custody option from the table above; store the secret accordingly
- [ ] Make a second copy in a separate location; verify it by re-deriving the public key
- [ ] Pin the public key in Room config and workflow state (hex for workflows, base64 for Room)
- [ ] Settle the vault owner address (deployment-time, immutable) before any deployment
- [ ] Prove end-to-end locally with a test approval (real key, no real funds)
- [ ] Delete the demo key material; log the deletion
- [ ] Re-run approval suites against the new pinning

Until every box is checked, the system stays in its current honest
state: approval gates demonstrated with a labelled demo key, and no
real action approved by anyone.
