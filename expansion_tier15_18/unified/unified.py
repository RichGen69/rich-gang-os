"""Rich Gang OS — Unified session.

This unifies the four premium tiers from
`../all_four/` into ONE system, by resolving their conflict
instead of pretending it away.

The conflict was: Frontier Cloud + Photoreal GPU are cloud
postures; Sovereign Edge is an air-gapped posture. They cannot
all be "the" posture at once.

Resolution — two independent axes, one active value each,
plus a layer that is always on:

  * Cognition axis:  "edge" (default) | "frontier"
      - edge: local only. No local LLM runtime exists in this
        scaffold, so chat() in edge mode raises an explicit
        error naming the LiteRT-LM-after-APK gate. It never
        returns a simulated answer.
      - frontier: delegates to an injected frontier router
        (see ../all_four/frontier/frontier_router_fixed.py).
        Requires a provider key (checked by the router) and a
        mode-switch approval (checked here). No silent fallback
        to another model or to a fake local answer on failure.
  * Presentation axis: "standard" (default) | "photoreal"
      - standard: the existing Flutter Room UI. No stream.
      - photoreal: a UE5 Pixel Streaming host. With no host
        configured, stream_status() is UNAVAILABLE with a
        reason — never a static image or animation labelled
        as a stream.
  * Fortress layer: ALWAYS ON, in every mode.
      - Halt is always allowed, needs no approval.
      - Halt lift, cap/threshold changes, guardian/key rotation,
        above-cap spends/sweeps, mode switches TO a cloud axis
        value, and any vault deployment are PROTECTED: they
        require an approval that the injected verifier accepts.
        Default verifier denies everything (silence = denied),
        matching the Room/vault rule. Tests inject a test-only
        verifier; production must inject the real operator-key
        verifier (Ed25519, hash-bound, single-use, expiring —
        as already built in room/ and vault/), never the test one.
      - Vault is UNAUDITED and NOT DEPLOYED in this scaffold.
        vault_status() returns balance=None (unknown), never a
        hardcoded number from a demo page.

Command (from the verified app, not changed here):
  Richard (human approval, ultimate boss) -> Agent Rich,
  Chosen One Rich, Host / Swarm Commander (day-to-day in
  The Room) -> all other agents, with Danny as flagship lead.
  Every agent also works for Richard directly; Rich does not
  stand between Richard and any agent.

No live provider call, no deployment, no spend happens in
this file. Adapters are injected; with none injected, every
cloud/stream path fails explicitly.
"""

# Protected actions — approval required, in every mode.
PROTECTED_ACTIONS = frozenset({
    "halt_lift",
    "cap_change",
    "threshold_change",
    "guardian_change",
    "key_rotation",
    "spend_above_cap",
    "sweep_above_cap",
    "cognition_to_frontier",
    "presentation_to_photoreal",
    "vault_deploy",
})


class UnifiedError(RuntimeError):
    pass


class ApprovalDenied(UnifiedError):
    pass


class LocalInferenceUnavailable(UnifiedError):
    pass


class StreamUnavailable(UnifiedError):
    pass


def _deny_all(approval):
    return False


class UnifiedSession:
    def __init__(self, frontier_router=None, stream_adapter=None,
                 approval_verifier=None):
        self.cognition = "edge"
        self.presentation = "standard"
        self.halted = False
        self.frontier_router = frontier_router
        self.stream_adapter = stream_adapter
        self.approval_verifier = approval_verifier or _deny_all

    # -- Fortress layer -------------------------------------------------
    def halt(self):
        """Halt is immediate and never needs approval."""
        self.halted = True
        return {"halted": True}

    def protected_action(self, action, approval=None):
        if action not in PROTECTED_ACTIONS:
            raise UnifiedError(f"Not a protected action: {action!r}")
        if not self.approval_verifier(approval):
            raise ApprovalDenied(
                f"Protected action denied (no valid approval): {action}"
            )
        if action == "halt_lift":
            self.halted = False
        return {"action": action, "approved": True}

    # -- Mode switches --------------------------------------------------
    def set_cognition(self, value, approval=None):
        if value == "edge":
            self.cognition = "edge"  # downgrading to local is always safe
            return {"cognition": "edge"}
        if value == "frontier":
            self.protected_action("cognition_to_frontier", approval)
            self.cognition = "frontier"
            return {"cognition": "frontier"}
        raise UnifiedError(f"Unknown cognition mode: {value!r}")

    def set_presentation(self, value, approval=None):
        if value == "standard":
            self.presentation = "standard"
            return {"presentation": "standard"}
        if value == "photoreal":
            self.protected_action("presentation_to_photoreal", approval)
            self.presentation = "photoreal"
            return {"presentation": "photoreal"}
        raise UnifiedError(f"Unknown presentation mode: {value!r}")

    # -- Unified entry points -------------------------------------------
    def chat(self, task_type, prompt):
        if self.halted:
            raise UnifiedError("System halted. Lift the halt (protected) first.")
        if self.cognition == "edge":
            raise LocalInferenceUnavailable(
                "No local LLM runtime in this scaffold. On-device "
                "inference is LiteRT-LM, spiked only after the APK "
                "builds and is device-verified. No model was run, "
                "and no simulated answer is returned."
            )
        # frontier
        if self.frontier_router is None:
            raise UnifiedError(
                "Frontier mode selected but no frontier router injected. "
                "No live call was made."
            )
        return self.frontier_router.chat(task_type, prompt)

    def stream_status(self):
        if self.presentation == "standard":
            return {"state": "standard_ui", "stream": "not_applicable"}
        if self.stream_adapter is None:
            return {
                "state": "unavailable",
                "reason": "no_gpu_host_or_signalling_server_configured",
                "frames": None,
            }
        return self.stream_adapter.status()

    def vault_status(self):
        # Deliberately no balance: the vault is unaudited, not
        # deployed, and no demo-page number (e.g. 418.50) is real.
        return {
            "deployed": False,
            "audited": False,
            "balance_usdc": None,
            "balance_note": "unknown — vault not deployed",
            "custody": "unproven — TEE is a diagram label, not a system",
        }

    def health(self):
        return {
            "cognition": self.cognition,
            "presentation": self.presentation,
            "halted": self.halted,
            "fortress_layer": "always_on",
            "command": "Richard -> Agent Rich (Chosen One Rich, Host) -> agents; Danny flagship lead",
            "single_conversation_store": "rust_rusqlite",
            "room_fts5": "parked_unwired",
            "audit_status": "unaudited",
            "stream": self.stream_status(),
            "vault": self.vault_status(),
        }
