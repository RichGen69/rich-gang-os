//! Capability model — completed from the paste.
//!
//! The paste's struct and the `danny()` / `aquarius()` presets are kept
//! verbatim in shape. What the paste never had: a way to look a capability
//! up by the string name used on the wire, set intersection (the Room issues
//! `requested ∩ operator-granted`, never more than the operator granted),
//! and a `room()` preset for the control plane itself.

use serde::{Deserialize, Serialize};

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize, Default)]
pub struct Capabilities {
    pub sign_tx: bool,
    pub spend_usdc: bool,
    pub execute_halt: bool,
    pub request_halt: bool,
    pub write_audit_chain: bool,
    pub read_audit_chain: bool,
    pub read_vault: bool,
    pub render_ui: bool,
    pub manage_voice_session: bool,
    pub issue_refusal: bool,
}

impl Capabilities {
    pub fn none() -> Self {
        Self::default()
    }

    pub fn danny() -> Self {
        Self {
            sign_tx: true,
            spend_usdc: true,
            execute_halt: true,
            request_halt: true,
            write_audit_chain: true,
            read_audit_chain: true,
            read_vault: true,
            render_ui: false,
            manage_voice_session: false,
            issue_refusal: true,
        }
    }

    pub fn aquarius() -> Self {
        Self {
            sign_tx: false,
            spend_usdc: false,
            execute_halt: false,
            request_halt: true,
            write_audit_chain: false,
            read_audit_chain: true,
            read_vault: true,
            render_ui: true,
            manage_voice_session: true,
            issue_refusal: true,
        }
    }

    /// The Room's own capability set. The Room routes and enforces; per the
    /// architecture's trust boundaries it has NO path to the vault: it cannot
    /// sign, spend, or halt. It may request a halt and read the audit chain.
    pub fn room() -> Self {
        Self {
            sign_tx: false,
            spend_usdc: false,
            execute_halt: false,
            request_halt: true,
            write_audit_chain: false,
            read_audit_chain: true,
            read_vault: false,
            render_ui: false,
            manage_voice_session: false,
            issue_refusal: true,
        }
    }

    /// Capability lookup by the wire name used in envelopes / intents.
    /// Unknown names are never allowed.
    pub fn allows(&self, cap: &str) -> bool {
        match cap {
            "sign_tx" => self.sign_tx,
            "spend_usdc" => self.spend_usdc,
            "execute_halt" => self.execute_halt,
            "request_halt" => self.request_halt,
            "write_audit_chain" => self.write_audit_chain,
            "read_audit_chain" => self.read_audit_chain,
            "read_vault" => self.read_vault,
            "render_ui" => self.render_ui,
            "manage_voice_session" => self.manage_voice_session,
            "issue_refusal" => self.issue_refusal,
            _ => false,
        }
    }

    pub fn set(&mut self, cap: &str, value: bool) {
        match cap {
            "sign_tx" => self.sign_tx = value,
            "spend_usdc" => self.spend_usdc = value,
            "execute_halt" => self.execute_halt = value,
            "request_halt" => self.request_halt = value,
            "write_audit_chain" => self.write_audit_chain = value,
            "read_audit_chain" => self.read_audit_chain = value,
            "read_vault" => self.read_vault = value,
            "render_ui" => self.render_ui = value,
            "manage_voice_session" => self.manage_voice_session = value,
            "issue_refusal" => self.issue_refusal = value,
            _ => {}
        }
    }

    /// Names of every capability currently granted.
    pub fn granted_names(&self) -> Vec<&'static str> {
        Self::ALL
            .iter()
            .copied()
            .filter(|name| self.allows(name))
            .collect()
    }

    /// Names present in `self` but absent from `other` (escalation attempts).
    pub fn excess_over(&self, other: &Capabilities) -> Vec<&'static str> {
        Self::ALL
            .iter()
            .copied()
            .filter(|name| self.allows(name) && !other.allows(name))
            .collect()
    }

    /// Intersection: capabilities present in both. The Room issues
    /// `requested ∩ operator-granted` at registration.
    pub fn intersect(&self, other: &Capabilities) -> Capabilities {
        let mut out = Capabilities::none();
        for name in Self::ALL {
            out.set(name, self.allows(name) && other.allows(name));
        }
        out
    }

    pub const ALL: [&'static str; 10] = [
        "sign_tx",
        "spend_usdc",
        "execute_halt",
        "request_halt",
        "write_audit_chain",
        "read_audit_chain",
        "read_vault",
        "render_ui",
        "manage_voice_session",
        "issue_refusal",
    ];
}
