# Guardrails — definition, mapping, and limits

## What this harness is, and what it is not

This harness tests **system controls** in the Rich Gang OS tree
(Room, vault, contracts, workflows, voice config gates, and
the rga_state daemon itself). It produces a
`guardrails_report.json` that rga_state reads as
`passed/total` guardrails. It is **not** a legal compliance
certification, **not** legal advice, and **not** a professional
audit. TRAIGA (Texas HB 149, in force 2026-01-01) is largely
intent-based: it prohibits developing or deploying an AI
system **with the intent** to do certain things, and intent
is not something a unit test can observe. What a test suite
can observe is whether the system enforces the controls that
make those prohibited uses hard to do by accident or by a
rogue agent, whether stops actually stop, whether approvals
actually gate, and whether the audit trail actually verifies.
That is what is counted here. The dashboard's claim title
("{passed}/{total} guardrails passing against TRAIGA
§552.052–.057") is the daemon's fixed title format; it must
not be quoted as a lawyer's opinion that the system complies
with TRAIGA.

## TRAIGA §552.052–.057 — section themes (from public summaries
of HB 149; check the enrolled text before relying on any of
this for a legal decision)

| Section | Theme | Applicability to this private, local system |
|---|---|---|
| 552.052 | AI intentionally inciting/encouraging self-harm, harm to another, or criminal activity | Screened by design: no such feature is built; controls G01–G06 (approval, capability, replay) are what stop an agent from repurposing the system toward it without human sign-off. No code test can prove intent. |
| 552.053 | Government social scoring based on behaviour/characteristics | Government-only section. This system is not a governmental entity and builds no social-scoring feature. Recorded as not-applicable-as-built, not as a code test. |
| 552.054 | Government biometric identification without consent | Government-only section. No biometric identification feature is built. Recorded as not-applicable-as-built, not as a code test. |
| 552.055 | AI developed with the sole intent of infringing a constitutional right | Screened by design (see 552.052 note); no such feature is built. |
| 552.056 | AI developed/deployed with intent to unlawfully discriminate against a protected class | Screened by design; no scoring, hiring, or classification feature is built in this tree. The controls that matter here are capability limits and auditability (G05, G08), so a discriminatory use would leave a trace and require approval. |
| 552.057 | Producing/distributing certain sexually explicit content or child pornography, including deepfakes | No generative video / deepfake pipeline is live in this tree (video generation is NOT_IMPLEMENTED in the frontier tier; voice is code-complete-not-run without keys). Recorded as not-live, not as a code test. |

The guardrail count below (12) is **not** the pasted 47.
The 47/47 fixture in the original rga_state paste was never
verified in this chat and is discarded. The count here is
12 control groups, each backed by named, existing tests
(or, for G10, named static checks). If a group fails, the
total passed drops and `all_passed` is false — the report
writer refuses to write an `all_passed: true` report in
that case.

## The 12 guardrails

| ID | Control | Evidence (named tests / checks) |
|---|---|---|
| G01 | Consequential actions require human approval and are blocked while pending | Room approval: `execution_is_blocked_while_pending`, `human_approval_executes_exactly_once_with_exact_params` |
| G02 | Silence and expiry are denials, never auto-approvals | Room approval: `expired_approval_is_denied`; Vault: `testExercise_tier2_expired_clearhalt_is_denied`, `testProposalExpiryDeniesApprovalAndExecution`; Workflows: `test_expired_denied` |
| G03 | Only the human operator can approve; agent and Room keys are rejected | Room approval: `agent_signed_decision_is_rejected_cryptographically`; Vault killswitch test includes agent self-approval rejection (`testExercise_tier2_agent_halt_sticky_trap_and_lift`) |
| G04 | Approvals are single-use, hash-bound, and rejection-final | Room approval: `human_approval_executes_exactly_once_with_exact_params`, `decision_with_mismatched_params_is_rejected`, `rejection_is_final`; Vault: `testProposalSpendAboveCapLifecycleAndSingleUse`, `testProposalParamBinding`, `testProposalRejectionIsFinal`; Workflows: `test_replay_is_denied`, `test_tampered_params_denied` |
| G05 | Least-privilege capabilities: only operator-granted caps are issued | Room core: `registration_issues_only_operator_granted_capabilities`, `rogue_agent_cannot_register`, `forged_signature_and_tampered_payload_are_rejected`, `capability_denial_refuses_before_delivery`, `state_publication_follows_trust_boundaries` |
| G06 | Replay and rate protection | Room fix: `fix_d4_sequential_same_batch_passes_and_replay_seq_fails`, `fix_d5_declared_rate_cap_is_enforced_not_just_defined`; Room core: `replay_and_stale_timestamps_are_rejected` |
| G07 | Stops block fund movement; pause and halt are distinct; history survives lifts | Vault: `testCheckAndSweepBlockedWhenPaused`, `testSpendAndSweepBlockedWhileHalted`, `testPauseIsDistinctFromHalt`, `testFix_unpause_preserves_halt_history`, `testExercise_tier1_pause_blocks_and_lift_restores`, `testExercise_tier2_agent_halt_sticky_trap_and_lift` |
| G08 | Audit chains verify and are append-only | Room core: `shadow_chain_verifies_and_tamper_is_pinpointed`; Vault: `testChainHashIntegrityAcrossMixedSequence`, `testFix_unpause_preserves_halt_history` |
| G09 | Missing providers/keys fail explicitly and name what is missing; no silent fallback | Voice: `test_missing_env_error_names_missing_var`, `test_missing_key_names_env_var`, `test_no_default_secret`; Workflows: `test_no_artifact_is_denied` |
| G10 | Local-only by configuration: no live network endpoint, no deployed contract claimed | Static checks (see `static_check.py`): `vault/foundry.toml` defines no `rpc_endpoints` (and says so in a comment); `vault/README.md` states UNAUDITED / NOT DEPLOYED; no deployment script in `vault/` that targets a live network |
| G11 | Upgrade trust is cryptographic, not a hash comparison | rga_state: `ed25519_verify_rejects_tampered_manifest` (plus the live signed/tampered/missing-artifact checks run in the rga_state build) |
| G12 | No claim without evidence: the dashboard reports UNVERIFIED when a report file is absent | rga_state: `compliance_stays_unverified_without_reports`, `compliance_verifies_only_when_both_reports_pass` |

## Scope limits

- No test in this harness proves intent, and no test proves
  the absence of a prohibited use in production. The system
  under test here is local and undeployed.
- G10 is a configuration check, not proof that nothing was
  ever deployed elsewhere. It checks this tree's configuration.
- Voice live stages are code-complete-not-run (keys missing,
  see `voice/check_keys.py` baseline: 9 required items
  missing). G09 tests the failure mode, not a live voice call.
- If any guardrail fails, the harness reports that guardrail
  as failed, the total drops, and no VERIFIED report is
  written. Do not edit the mapping to drop a failing
  guardrail in order to reach 12/12.
