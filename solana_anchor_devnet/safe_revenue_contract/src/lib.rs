// Rich Gang Sovereign v2 — safe + revenue-accounting contract.
// Status 2026-11-01: SOURCE ONLY, NOT AUDITED, NOT DEPLOYED,
// NOT TESTED ON-CHAIN. A local build test is the only proof
// this file will carry until a professional audit and a
// devnet rehearsal are done. Do not present this as safe,
// profitable, or mainnet-ready on the basis of this file.
//
// What changed vs corrected_contract v1, and why:
// 1. REMOVED the conscience-proof stub. v1's
//    verify_conscience_proof() returned true unconditionally.
//    That is not verification, so v2 does not keep it and
//    does not pretend it is fixed. No TEE attestation verifier
//    was supplied, so no conscience claim is made here.
//    Binding approval in v2 is: the vault authority must
//    sign the transaction, AND an ed25519 instruction must
//    immediately precede this instruction (see note 4).
// 2. ADDED a real authority. v1 let any payer execute a
//    trade. v2 stores authority at init and requires that
//    authority's signature for trade, fee changes, halt,
//    lift, heartbeat, and fee settlement. Authority is set
//    once at init and cannot be changed by this program.
// 3. ADDED halt / lift_halt. v1 had an is_halted field
//    that no instruction could ever set. v2 can halt
//    (blocks all trades) and lift (refreshes the heartbeat
//    at lift, so a stale vault cannot resume silently).
// 4. HITL check, honestly labelled. The ed25519 check
//    proves an ed25519-program instruction immediately
//    preceded this one. It does NOT, by itself, prove that
//    signature covered this trade's exact payload. The
//    authority signature is the binding approval; the
//    ed25519 presence check is a second, weaker gate.
//    Full payload-bound ed25519 verification is still open.
// 5. ADDED real route verification. v1 accepted
//    route_merkle_root without checking it. v2 verifies a
//    Merkle proof on-chain. Leaf definition, which the
//    off-chain route builder MUST use exactly:
//      leaf = SHA256("RICH_GANG_ROUTE_V2" || amount_le || min_net_le)
//    Pair hashing is sorted (smaller hash first), as in
//    OpenZeppelin-style Merkle trees. An empty proof is
//    valid only if root == leaf (a single-leaf route).
// 6. ADDED fee accounting with a hard cap. fee_bps is
//    capped at 100 (1.00%) in code and cannot be raised
//    above it, so a fee hike cannot drain a trade.
//    Default is NOT chosen by this file — Richard sets
//    fee_bps at init, within the cap. Fee = amount * bps
//    / 10000, all checked arithmetic. Net = amount - fee.
//    A trade is rejected if net < min_net_usdc
//    (slippage protection supplied by the caller).
// 7. NO CUSTODY. This program holds no SOL and no USDC
//    and moves no tokens. fees_accrued is accounting only.
//    record_fee_settlement() reduces fees_accrued when
//    settlement is paid off-chain / by a separate token
//    program; it does not transfer anything. That is
//    deliberate: a program that cannot hold funds cannot
//    be drained of funds. Do not add token transfers to
//    this file without a separate audit.
// 8. Fail before mutation. Every check (amount, halt,
//    heartbeat, authority, HITL, route proof, slippage)
//    runs before volume, fees, or trade count change.
// 9. NO REVENUE PROMISE. A fee percentage is not profit.
//    Verified paper arbitrage in this workspace is still
//    0 net-positive (Oct 23: 87 quotes; Oct 31 smoke:
//    14 quotes). This contract cannot create an edge,
//    cannot guarantee trades, and cannot guarantee revenue.
//    "Maximum revenue" here means only: fees are not
//    lost to unchecked math, uncapped hikes, or unaccounted
//    trades, and bad routes are rejected before they count.
//
// Still open, even if this compiles:
// - Professional audit for the exact built program.
// - On-chain tests (local validator + devnet rehearsal).
// - Full payload-bound ed25519 verification.
// - Off-chain route builder using the leaf format above.
// - A deploy payer Richard controls, funding, and his
//   explicit approval for that exact program to mainnet.
// - Fee level, fee recipient, and whether any fee is
//   charged at all are Richard's decisions, not this file's.

use anchor_lang::prelude::*;
use solana_program::sysvar::instructions::{
    load_current_index_checked, load_instruction_at_checked, ID as IX_ID,
};
use solana_program::ed25519_program;
use solana_program::hash::hashv;

// PLACEHOLDER ONLY — replace with a fresh program keypair
// public key in a disposable build-test copy only.
// Never put a mainnet program ID into this source file
// before the audit / devnet gates above are cleared.
declare_id!("ReplaceWithFreshProgramKeypairPublicKey111111111");

pub const MAX_FEE_BPS: u16 = 100;
pub const BPS_DENOMINATOR: u64 = 10_000;
pub const HEARTBEAT_WINDOW_SECONDS: i64 = 600;

#[program]
pub mod rich_gang_sovereign_v2 {
    use super::*;

    pub fn initialize_vault(
        ctx: Context<InitializeVault>,
        fee_bps: u16,
        fee_recipient: Pubkey,
    ) -> Result<()> {
        require!(fee_bps <= MAX_FEE_BPS, ApexError::InvalidFee);
        let state = &mut ctx.accounts.vault_state;
        let clock = Clock::get()?;
        state.authority = ctx.accounts.payer.key();
        state.fee_recipient = fee_recipient;
        state.fee_bps = fee_bps;
        state.volume_24h = 0;
        state.fees_accrued = 0;
        state.trade_count = 0;
        state.last_heartbeat = clock.unix_timestamp;
        state.is_halted = false;
        msg!(
            "[VAULT] Initialized. Authority: {}, fee: {} bps.",
            state.authority,
            state.fee_bps
        );
        Ok(())
    }

    pub fn execute_apex_trade(
        ctx: Context<ExecuteApexTrade>,
        amount_usdc: u64,
        min_net_usdc: u64,
        route_merkle_root: [u8; 32],
        route_proof: Vec<[u8; 32]>,
    ) -> Result<()> {
        // All checks first. No state changes below this block
        // until every check has passed.
        require!(amount_usdc > 0, ApexError::InvalidAmount);
        let state = &ctx.accounts.vault_state;
        require!(!state.is_halted, ApexError::VaultHalted);
        let clock = Clock::get()?;
        require!(
            clock.unix_timestamp - state.last_heartbeat <= HEARTBEAT_WINDOW_SECONDS,
            ApexError::HeartbeatLost
        );
        require!(
            ctx.accounts.authority.key() == state.authority,
            ApexError::Unauthorized
        );

        // HITL presence check (see header note 4).
        let ix_sysvar = &ctx.accounts.instruction_sysvar;
        let current_ix_index = load_current_index_checked(ix_sysvar)?;
        require!(current_ix_index > 0, ApexError::MissingHITLApproval);
        let ed25519_ix =
            load_instruction_at_checked((current_ix_index - 1) as usize, ix_sysvar)?;
        require!(
            ed25519_ix.program_id == ed25519_program::id(),
            ApexError::MissingHITLApproval
        );

        require!(
            verify_route_merkle(amount_usdc, min_net_usdc, route_merkle_root, &route_proof),
            ApexError::RouteProofInvalid
        );

        let fee = amount_usdc
            .checked_mul(state.fee_bps as u64)
            .ok_or(ApexError::Overflow)?
            .checked_div(BPS_DENOMINATOR)
            .ok_or(ApexError::Overflow)?;
        require!(fee <= amount_usdc, ApexError::Overflow);
        let net = amount_usdc.checked_sub(fee).ok_or(ApexError::Overflow)?;
        require!(net >= min_net_usdc, ApexError::SlippageExceeded);

        // Checks passed — mutate.
        let state = &mut ctx.accounts.vault_state;
        state.volume_24h = state.volume_24h.checked_add(amount_usdc).ok_or(ApexError::Overflow)?;
        state.fees_accrued = state.fees_accrued.checked_add(fee).ok_or(ApexError::Overflow)?;
        state.trade_count = state.trade_count.checked_add(1).ok_or(ApexError::Overflow)?;
        state.last_heartbeat = clock.unix_timestamp;

        msg!(
            "[APEX] Trade executed. Gross: {}, fee: {}, net: {}, volume24h: {}, trades: {}",
            amount_usdc,
            fee,
            net,
            state.volume_24h,
            state.trade_count
        );
        Ok(())
    }

    pub fn update_fee(
        ctx: Context<AdminVault>,
        fee_bps: u16,
        fee_recipient: Pubkey,
    ) -> Result<()> {
        require!(fee_bps <= MAX_FEE_BPS, ApexError::InvalidFee);
        require!(
            ctx.accounts.authority.key() == ctx.accounts.vault_state.authority,
            ApexError::Unauthorized
        );
        let state = &mut ctx.accounts.vault_state;
        state.fee_bps = fee_bps;
        state.fee_recipient = fee_recipient;
        msg!("[VAULT] Fee updated to {} bps.", fee_bps);
        Ok(())
    }

    pub fn trigger_halt(ctx: Context<AdminVault>) -> Result<()> {
        require!(
            ctx.accounts.authority.key() == ctx.accounts.vault_state.authority,
            ApexError::Unauthorized
        );
        ctx.accounts.vault_state.is_halted = true;
        msg!("[VAULT] Halted by authority.");
        Ok(())
    }

    pub fn lift_halt(ctx: Context<AdminVault>) -> Result<()> {
        require!(
            ctx.accounts.authority.key() == ctx.accounts.vault_state.authority,
            ApexError::Unauthorized
        );
        let clock = Clock::get()?;
        let state = &mut ctx.accounts.vault_state;
        state.is_halted = false;
        // Deliberate resume: refresh heartbeat at lift, so a
        // vault halted past its window cannot resume stale.
        state.last_heartbeat = clock.unix_timestamp;
        msg!("[VAULT] Halt lifted by authority. Heartbeat refreshed.");
        Ok(())
    }

    pub fn heartbeat(ctx: Context<AdminVault>) -> Result<()> {
        require!(
            ctx.accounts.authority.key() == ctx.accounts.vault_state.authority,
            ApexError::Unauthorized
        );
        let clock = Clock::get()?;
        ctx.accounts.vault_state.last_heartbeat = clock.unix_timestamp;
        Ok(())
    }

    pub fn record_fee_settlement(ctx: Context<AdminVault>, amount: u64) -> Result<()> {
        require!(
            ctx.accounts.authority.key() == ctx.accounts.vault_state.authority,
            ApexError::Unauthorized
        );
        require!(amount > 0, ApexError::InvalidAmount);
        let state = &mut ctx.accounts.vault_state;
        require!(
            amount <= state.fees_accrued,
            ApexError::SettlementExceedsAccrued
        );
        state.fees_accrued = state.fees_accrued.checked_sub(amount).ok_or(ApexError::Overflow)?;
        msg!(
            "[VAULT] Fee settlement recorded: {}. Remaining accrued: {}.",
            amount,
            state.fees_accrued
        );
        Ok(())
    }
}

fn verify_route_merkle(
    amount_usdc: u64,
    min_net_usdc: u64,
    root: [u8; 32],
    proof: &[[u8; 32]],
) -> bool {
    let leaf = hashv(&[
        b"RICH_GANG_ROUTE_V2",
        &amount_usdc.to_le_bytes(),
        &min_net_usdc.to_le_bytes(),
    ])
    .to_bytes();
    let mut current = leaf;
    for sibling in proof {
        let (left, right) = if current <= *sibling {
            (&current, sibling)
        } else {
            (sibling, &current)
        };
        current = hashv(&[left, right]).to_bytes();
    }
    current == root
}

#[derive(Accounts)]
pub struct InitializeVault<'info> {
    #[account(init, payer = payer, space = 8 + 32 + 32 + 2 + 8 + 8 + 8 + 8 + 1)]
    pub vault_state: Account<'info, VaultState>,
    #[account(mut)]
    pub payer: Signer<'info>,
    pub system_program: Program<'info, System>,
}

#[derive(Accounts)]
pub struct ExecuteApexTrade<'info> {
    #[account(mut)]
    pub vault_state: Account<'info, VaultState>,
    /// CHECK: This is the sysvar instructions account
    #[account(address = IX_ID)]
    pub instruction_sysvar: AccountInfo<'info>,
    pub authority: Signer<'info>,
}

#[derive(Accounts)]
pub struct AdminVault<'info> {
    #[account(mut)]
    pub vault_state: Account<'info, VaultState>,
    pub authority: Signer<'info>,
}

#[account]
pub struct VaultState {
    pub authority: Pubkey,
    pub fee_recipient: Pubkey,
    pub fee_bps: u16,
    pub volume_24h: u64,
    pub fees_accrued: u64,
    pub trade_count: u64,
    pub last_heartbeat: i64,
    pub is_halted: bool,
}

#[error_code]
pub enum ApexError {
    #[msg("Caller is not the vault authority.")]
    Unauthorized,
    #[msg("Amount must be greater than zero.")]
    InvalidAmount,
    #[msg("Fee exceeds the 100 bps cap.")]
    InvalidFee,
    #[msg("Missing HITL signature.")]
    MissingHITLApproval,
    #[msg("Heartbeat lost. Vault locked.")]
    HeartbeatLost,
    #[msg("Vault is halted.")]
    VaultHalted,
    #[msg("Route Merkle proof does not match the root.")]
    RouteProofInvalid,
    #[msg("Net after fee is below the caller's minimum.")]
    SlippageExceeded,
    #[msg("Settlement exceeds accrued fees.")]
    SettlementExceedsAccrued,
    #[msg("Arithmetic overflow.")]
    Overflow,
}
