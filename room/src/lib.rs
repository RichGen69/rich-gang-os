//! The Room — control plane for Rich Gang OS.
//!
//! Completed from Richard's 2026-10-23 paste, which truncated mid-
//! `route_intent` and contained no signature verification, no registration
//! handler, and no shadow-log implementation at all (see
//! `rich_gang_ai/docs/GAP_AUDIT_NATS_ROOM_VAULT_2026-10-23.md`). This crate
//! is standalone: it is NOT merged into the verified Rich Gang AI app.

pub mod approval;
pub mod capabilities;
pub mod client;
pub mod core;
pub mod envelope;
pub mod nats;
pub mod registry;
pub mod shadow;

pub use approval::{ApprovalRequest, ApprovalStatus, APPROVAL_CLASSES};
pub use capabilities::Capabilities;
pub use core::{IntentOutcome, IntentTransport, RoomCore, RoomError, TransportError};
pub use envelope::Envelope;
pub use registry::{OperatorConfig, RefusalCode};
pub use shadow::{ShadowEvent, ShadowLog};
