// RichGen Payout Rail — richgen_payout.
// Status 2026-11-15: SOURCE ONLY, NOT AUDITED, NOT DEPLOYED,
// NOT TESTED ON-CHAIN until the local validator tests in
// tests/richgen_payout.ts pass. Localnet only. The program ID
// in Anchor.toml / declare_id! is a DISPOSABLE test ID.
// Never present it as a mainnet ID.
//
// Implements PAYOUT_RAIL_DESIGN.md section (c) (Option A:
// off-chain computation, on-chain attestation). The authority
// attests a settled, CONVERTED net-profit event; the program
// computes the 2%/3% split from the recorded net profit only.
//
// Locked deal terms (Richard, 2026-11-15):
// - Agents get 2% of NET PROFIT actually made and converted
//   (never gross volume, never fees), 3% if money is made
//   within the first hour after deployment. Richard keeps
//   98% (97% at the 3% tier).
// - Net profit = realized proceeds - cost basis - direct
//   costs. Computed OFF-CHAIN by the earning engine; this
//   program trusts the authority's signature, not the
//   arithmetic (Option A). It records NO conversion
//   mechanism on-chain: there is none in the design.
// - First-hour window measured from first vault
//   initialization (deployed_at, set once at init), and the
//   trigger counts by RECORDING time (what the chain can
//   see), per the design recommendation. Both choices are
//   Richard's call to confirm; they are stated here and in
//   the README, not hidden.
// - Earning source, asset in, convert-into, payout asset,
//   and agent wallet addresses are all still OPEN /
//   UNSET. No agent address is invented here: the registry
//   starts EMPTY.
//
// Honest limits:
// - No custody claim beyond the test token vault used in
//   tests: distribution moves SPL tokens out of a vault
//   token account owned by this program's PDA, on localnet
//   only, with a fresh stand-in test mint. The real payout
//   asset is an open question.
// - Address changes never redirect already-accrued
//   balances: update_agent_payout changes only the address
//   used for FUTURE accruals/distributions. Accrued
//   balances keep their own accrued_payout_address, which
//   changes ONLY via the explicit authority-signed
//   redirect_accrued_balance instruction.
// - Per-event details (asset, evidence reference) are
//   emitted as an Anchor event and in logs; the chain
//   stores totals, not a per-event history account.
// - Agent share recorded while NO agent is active is held
//   as unallocated_agent_accrued and split equally among
//   the agents active at distribution time (remainder dust
//   to the first active agent, registry order). Agents earn
//   only on profit recorded while they are active, except
//   for this unallocated remainder, which is a documented
//   rule, not a silent redirect.

use anchor_lang::prelude::*;
use anchor_lang::solana_program::{
    instruction::{AccountMeta, Instruction},
    program::invoke_signed,
};

// DISPOSABLE TEST ID ONLY — fresh keypair generated for this
// local build/test. Never a mainnet ID.
declare_id!("B45gWgZrhtgVPBZDvabaEgv6dYqiQrsJb6ZXHCpDG2VU");

pub const BASE_AGENT_BPS: u16 = 200; // 2%
pub const FIRST_HOUR_AGENT_BPS: u16 = 300; // 3%
pub const FIRST_HOUR_WINDOW_SECONDS: i64 = 3600;
pub const BPS_DENOMINATOR: u64 = 10_000;
pub const MAX_AGENTS: usize = 8;

/// SPL Token program ID ("TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA").
/// Hard-coded as bytes so the program needs no anchor-spl /
/// spl-token dependency (keeps the dependency set identical to
/// the working v2 program, which builds under the pinned
/// Solana Rust 1.79 SBF toolchain).
pub const TOKEN_PROGRAM_ID: Pubkey = Pubkey::new_from_array([
    6, 221, 246, 225, 215, 101, 161, 147, 217, 203, 225, 70, 206, 235, 121, 172, 28, 180, 133, 237,
    95, 91, 55, 145, 58, 140, 245, 133, 126, 255, 0, 169,
]);

/// Parse an SPL token account's (mint, owner, amount) from its
/// raw data: mint 0..32, owner 32..64, amount 64..72 (LE u64).
fn parse_token_account(info: &AccountInfo) -> Result<(Pubkey, Pubkey, u64)> {
    require!(
        *info.owner == TOKEN_PROGRAM_ID,
        PayoutError::InvalidTokenAccount
    );
    let data = info.try_borrow_data()?;
    require!(data.len() >= 72, PayoutError::InvalidTokenAccount);
    let mint = Pubkey::new_from_array(
        data[0..32]
            .try_into()
            .map_err(|_| PayoutError::InvalidTokenAccount)?,
    );
    let owner = Pubkey::new_from_array(
        data[32..64]
            .try_into()
            .map_err(|_| PayoutError::InvalidTokenAccount)?,
    );
    let amount = u64::from_le_bytes(
        data[64..72]
            .try_into()
            .map_err(|_| PayoutError::InvalidTokenAccount)?,
    );
    Ok((mint, owner, amount))
}

/// Build an SPL Token `transfer` instruction (instruction 3)
/// by hand, so no spl-token crate is needed. The invoke itself
/// is inlined at each call site (see distribute): passing
/// AccountInfos from both `ctx.accounts` and
/// `ctx.remaining_accounts` through a shared helper forces
/// one lifetime on two elided lifetimes and does not compile
/// under Anchor 0.31's `#[program]` macro.
fn token_transfer_ix(vault_key: &Pubkey, dest_key: &Pubkey, authority_key: &Pubkey, amount: u64) -> Instruction {
    let mut data = vec![3u8];
    data.extend_from_slice(&amount.to_le_bytes());
    Instruction {
        program_id: TOKEN_PROGRAM_ID,
        accounts: vec![
            AccountMeta::new(*vault_key, false),
            AccountMeta::new(*dest_key, false),
            AccountMeta::new_readonly(*authority_key, true),
        ],
        data,
    }
}

#[program]
pub mod richgen_payout {
    use super::*;

    /// Initialize the payout vault. `owner_payout` is Richard's
    /// receiving wallet (public address only, passed in by the
    /// caller — never a deploy payer). `deployed_at_override`:
    /// 0 = use the chain clock (production path); non-zero =
    /// use the supplied timestamp, which MUST NOT be in the
    /// future. The non-zero path exists ONLY so tests can place
    /// the first-hour window deterministically on a wall-clock
    /// validator (no warp RPC exists); it is labelled a test
    /// path in the README and must never be used to backdate a
    /// real deployment.
    pub fn initialize_payout(
        ctx: Context<InitializePayout>,
        owner_payout: Pubkey,
        deployed_at_override: i64,
    ) -> Result<()> {
        let clock = Clock::get()?;
        let deployed_at = if deployed_at_override == 0 {
            clock.unix_timestamp
        } else {
            require!(
                deployed_at_override <= clock.unix_timestamp,
                PayoutError::InvalidDeployedAt
            );
            deployed_at_override
        };
        let state = &mut ctx.accounts.payout_state;
        state.authority = ctx.accounts.authority.key();
        state.owner_payout = owner_payout;
        state.deployed_at = deployed_at;
        state.agent_bps = BASE_AGENT_BPS;
        state.tier_locked = false;
        state.bump = ctx.bumps.payout_state;
        state.total_settled_profit = 0;
        state.total_agent_accrued = 0;
        state.total_owner_accrued = 0;
        state.total_distributed_agent = 0;
        state.total_distributed_owner = 0;
        state.unallocated_agent_accrued = 0;
        state.gross_volume_recorded = 0;
        state.event_count = 0;
        state.loss_event_count = 0;
        state.is_halted = false;
        msg!(
            "[PAYOUT] Initialized. Authority: {}, owner: {}, deployed_at: {}, agent bps: {}.",
            state.authority,
            state.owner_payout,
            state.deployed_at,
            state.agent_bps
        );
        Ok(())
    }

    /// Initialize the (empty) agent registry for a payout vault.
    pub fn initialize_registry(ctx: Context<InitializeRegistry>) -> Result<()> {
        require!(
            ctx.accounts.authority.key() == ctx.accounts.payout_state.authority,
            PayoutError::Unauthorized
        );
        let registry = &mut ctx.accounts.registry;
        registry.authority = ctx.accounts.authority.key();
        registry.payout_state = ctx.accounts.payout_state.key();
        registry.count = 0;
        msg!("[PAYOUT] Agent registry initialized (empty).");
        Ok(())
    }

    /// Record a settled, converted net-profit event (Option A
    /// attestation). `net_profit` is signed: <= 0 is a loss /
    /// zero event — recorded, pays nothing, never locks the
    /// tier. `converted` MUST be true: unconverted profit is
    /// rejected, never split. `gross_volume` is recorded for
    /// accounting only and NEVER enters the split.
    /// `asset_mint` identifies the asset the profit was
    /// converted into; `evidence_ref` is an off-chain
    /// conversion-evidence reference (e.g. a hash of the
    /// settlement record). Neither is verified on-chain.
    pub fn record_settled_profit(
        ctx: Context<RecordSettledProfit>,
        net_profit: i64,
        gross_volume: u64,
        converted: bool,
        asset_mint: Pubkey,
        evidence_ref: [u8; 32],
    ) -> Result<()> {
        require!(
            ctx.accounts.authority.key() == ctx.accounts.payout_state.authority,
            PayoutError::Unauthorized
        );
        let state = &mut ctx.accounts.payout_state;
        require!(!state.is_halted, PayoutError::VaultHalted);
        require!(converted, PayoutError::UnconvertedProfit);

        let clock = Clock::get()?;
        let now = clock.unix_timestamp;

        // Gross volume is accounting only — it never enters
        // the split, however large it is.
        state.gross_volume_recorded = state
            .gross_volume_recorded
            .checked_add(gross_volume)
            .ok_or(PayoutError::Overflow)?;
        state.event_count = state
            .event_count
            .checked_add(1)
            .ok_or(PayoutError::Overflow)?;

        // Loss / zero: recorded, pays nothing, no tier lock.
        if net_profit <= 0 {
            state.loss_event_count = state
                .loss_event_count
                .checked_add(1)
                .ok_or(PayoutError::Overflow)?;
            msg!(
                "[PAYOUT] Loss/zero event recorded (net: {}). No payout, no tier lock.",
                net_profit
            );
            return Ok(());
        }
        let net = net_profit as u64;

        // First-hour tier lock: first settled, converted
        // profit with amount > 0 recorded inside
        // [deployed_at, deployed_at + 3600] (inclusive).
        // Recording time is what the chain can see.
        if !state.tier_locked && now <= state.deployed_at + FIRST_HOUR_WINDOW_SECONDS {
            state.tier_locked = true;
            state.agent_bps = FIRST_HOUR_AGENT_BPS;
            msg!("[PAYOUT] First-hour tier LOCKED at 3% (300 bps).");
        }

        let agent_share = net
            .checked_mul(state.agent_bps as u64)
            .ok_or(PayoutError::Overflow)?
            .checked_div(BPS_DENOMINATOR)
            .ok_or(PayoutError::Overflow)?;
        let owner_share = net.checked_sub(agent_share).ok_or(PayoutError::Overflow)?;

        state.total_settled_profit = state
            .total_settled_profit
            .checked_add(net)
            .ok_or(PayoutError::Overflow)?;
        state.total_agent_accrued = state
            .total_agent_accrued
            .checked_add(agent_share)
            .ok_or(PayoutError::Overflow)?;
        state.total_owner_accrued = state
            .total_owner_accrued
            .checked_add(owner_share)
            .ok_or(PayoutError::Overflow)?;

        // Allocate the agent share across agents active NOW.
        // Remainder dust goes to the first active agent so the
        // per-entry sum always equals the vault total. If no
        // agent is active, the share is held as unallocated
        // and split among agents active at distribution time.
        let registry = &mut ctx.accounts.registry;
        let mut active: Vec<usize> = Vec::new();
        for (i, entry) in registry.entries.iter().enumerate() {
            if entry.active {
                active.push(i);
            }
        }
        if active.is_empty() {
            state.unallocated_agent_accrued = state
                .unallocated_agent_accrued
                .checked_add(agent_share)
                .ok_or(PayoutError::Overflow)?;
            msg!("[PAYOUT] No active agents; agent share held as unallocated.");
        } else {
            let n = active.len() as u64;
            let per_agent = agent_share / n;
            let remainder = agent_share % n;
            for (pos, idx) in active.iter().enumerate() {
                let mut share = per_agent;
                if pos == 0 {
                    share = share.checked_add(remainder).ok_or(PayoutError::Overflow)?;
                }
                registry.entries[*idx].accrued = registry.entries[*idx]
                    .accrued
                    .checked_add(share)
                    .ok_or(PayoutError::Overflow)?;
            }
        }

        emit!(ProfitRecorded {
            net_profit: net,
            gross_volume,
            asset_mint,
            evidence_ref,
            converted,
            agent_bps_applied: state.agent_bps,
            agent_share,
            owner_share,
            recorded_at: now,
            tier_locked: state.tier_locked,
        });
        msg!(
            "[PAYOUT] Settled profit recorded. Net: {}, agent ({} bps): {}, owner: {}.",
            net,
            state.agent_bps,
            agent_share,
            owner_share
        );
        Ok(())
    }

    /// Register an agent. Authority only. Starts empty; no
    /// address is ever invented — the caller supplies both the
    /// agent identity and its payout address.
    pub fn register_agent(
        ctx: Context<ManageRegistry>,
        agent_id: Pubkey,
        payout_address: Pubkey,
    ) -> Result<()> {
        require!(
            ctx.accounts.authority.key() == ctx.accounts.registry.authority,
            PayoutError::Unauthorized
        );
        let registry = &mut ctx.accounts.registry;
        for entry in registry.entries.iter() {
            require!(
                !(entry.active && entry.agent_id == agent_id),
                PayoutError::AgentAlreadyRegistered
            );
        }
        let clock = Clock::get()?;
        for entry in registry.entries.iter_mut() {
            if !entry.active && entry.agent_id == Pubkey::default() {
                entry.agent_id = agent_id;
                entry.payout_address = payout_address;
                // Accrued balances, when they exist, are paid
                // to this address unless explicitly redirected.
                entry.accrued_payout_address = payout_address;
                entry.accrued = 0;
                entry.added_at = clock.unix_timestamp;
                entry.change_count = 0;
                entry.active = true;
                registry.count = registry.count.checked_add(1).ok_or(PayoutError::Overflow)?;
                msg!("[PAYOUT] Agent registered: {}.", agent_id);
                return Ok(());
            }
        }
        // Reuse a tombstoned (removed) slot if a fresh slot
        // is unavailable.
        for entry in registry.entries.iter_mut() {
            if !entry.active {
                entry.agent_id = agent_id;
                entry.payout_address = payout_address;
                entry.accrued_payout_address = payout_address;
                entry.accrued = 0;
                entry.added_at = clock.unix_timestamp;
                entry.change_count = 0;
                entry.active = true;
                registry.count = registry.count.checked_add(1).ok_or(PayoutError::Overflow)?;
                msg!("[PAYOUT] Agent registered (reused slot): {}.", agent_id);
                return Ok(());
            }
        }
        Err(PayoutError::RegistryFull.into())
    }

    /// Remove an agent. Authority only. The entry is kept as
    /// a tombstone (history preserved); any balance it already
    /// accrued stays recorded and remains payable to its
    /// accrued_payout_address at distribution — removal stops
    /// FUTURE accrual only, it does not confiscate or
    /// redirect what was already earned.
    pub fn remove_agent(ctx: Context<ManageRegistry>, agent_id: Pubkey) -> Result<()> {
        require!(
            ctx.accounts.authority.key() == ctx.accounts.registry.authority,
            PayoutError::Unauthorized
        );
        let registry = &mut ctx.accounts.registry;
        for entry in registry.entries.iter_mut() {
            if entry.active && entry.agent_id == agent_id {
                entry.active = false;
                registry.count = registry.count.checked_sub(1).ok_or(PayoutError::Overflow)?;
                msg!("[PAYOUT] Agent removed: {}.", agent_id);
                return Ok(());
            }
        }
        Err(PayoutError::AgentNotFound.into())
    }

    /// Change an agent's payout address for FUTURE accruals
    /// and distributions. Authority only. This MUST NOT
    /// redirect already-accrued balances: accrued keeps its
    /// own accrued_payout_address, changed ONLY by the
    /// explicit redirect_accrued_balance instruction.
    pub fn update_agent_payout(
        ctx: Context<ManageRegistry>,
        agent_id: Pubkey,
        new_payout_address: Pubkey,
    ) -> Result<()> {
        require!(
            ctx.accounts.authority.key() == ctx.accounts.registry.authority,
            PayoutError::Unauthorized
        );
        let registry = &mut ctx.accounts.registry;
        for entry in registry.entries.iter_mut() {
            if entry.active && entry.agent_id == agent_id {
                entry.payout_address = new_payout_address;
                entry.change_count = entry.change_count.checked_add(1).ok_or(PayoutError::Overflow)?;
                msg!(
                    "[PAYOUT] Agent payout address updated (future only; accrued untouched): {}.",
                    agent_id
                );
                return Ok(());
            }
        }
        Err(PayoutError::AgentNotFound.into())
    }

    /// EXPLICIT, authority-signed redirection of an agent's
    /// already-accrued balance to a new payout address. This
    /// is the ONLY instruction that changes where accrued
    /// funds go. It exists so an address change can never
    /// silently steal accrued payouts.
    pub fn redirect_accrued_balance(
        ctx: Context<ManageRegistry>,
        agent_id: Pubkey,
        new_payout_address: Pubkey,
    ) -> Result<()> {
        require!(
            ctx.accounts.authority.key() == ctx.accounts.registry.authority,
            PayoutError::Unauthorized
        );
        let registry = &mut ctx.accounts.registry;
        for entry in registry.entries.iter_mut() {
            if entry.agent_id == agent_id && entry.agent_id != Pubkey::default() {
                entry.accrued_payout_address = new_payout_address;
                entry.change_count = entry.change_count.checked_add(1).ok_or(PayoutError::Overflow)?;
                msg!(
                    "[PAYOUT] Accrued balance redirect (explicit, authority-signed): {} -> {}.",
                    agent_id,
                    new_payout_address
                );
                return Ok(());
            }
        }
        Err(PayoutError::AgentNotFound.into())
    }

    /// Distribute accrued payouts in TEST tokens on localnet.
    /// Authority only. Pays the owner its accrued share and
    /// each agent its accrued share, from the vault token
    /// account (owned by this program's PDA). Agent
    /// destination token accounts are passed as remaining
    /// accounts, in registry order, one per due entry (an
    /// entry is due if it has accrued > 0, or is active while
    /// unallocated agent share exists). Each destination is
    /// verified: owner must equal the entry's
    /// accrued_payout_address and mint must match the vault
    /// mint. Refuses when the caller is not authority, when
    /// no agents are registered, when nothing is accrued,
    /// and while halted. Never splits gross volume or
    /// unconverted profit — those never enter the accrued
    /// totals in the first place.
    pub fn distribute<'info>(
        ctx: Context<'_, '_, '_, 'info, Distribute<'info>>,
    ) -> Result<()> {
        // The 4th lifetime ('info) is shared by the accounts
        // struct AND the remaining-accounts elements (see
        // anchor-lang Context), so the CPI below can mix
        // ctx.accounts token accounts with remaining-accounts
        // destinations. The other lifetimes stay elided: the
        // #[program] macro cannot handle all four named.
        // Copy the scalars out first: no long-lived borrow of
        // payout_state is held while the transfers run, so the
        // PDA signer seeds and the to_account_info() calls
        // cannot collide with the final mutation below.
        let vault_authority = ctx.accounts.payout_state.authority;
        let owner_payout = ctx.accounts.payout_state.owner_payout;
        let payout_bump = ctx.accounts.payout_state.bump;
        let payout_state_key = ctx.accounts.payout_state.key();
        let is_halted = ctx.accounts.payout_state.is_halted;
        let owner_due = ctx.accounts.payout_state.total_owner_accrued;
        let agent_due_total = ctx.accounts.payout_state.total_agent_accrued;
        let unallocated = ctx.accounts.payout_state.unallocated_agent_accrued;

        require!(
            ctx.accounts.authority.key() == vault_authority,
            PayoutError::Unauthorized
        );
        require!(!is_halted, PayoutError::VaultHalted);

        // Snapshot the registry entries (copies) for the due
        // computation; the registry is mutated only at the end.
        let entries: [AgentEntry; MAX_AGENTS] = ctx.accounts.registry.entries;
        let active_count = entries.iter().filter(|e| e.active).count() as u64;
        require!(
            active_count > 0 || entries.iter().any(|e| e.accrued > 0),
            PayoutError::NoRegisteredAgents
        );
        require!(
            owner_due > 0 || agent_due_total > 0,
            PayoutError::NothingToDistribute
        );

        // Build the due list in registry order.
        let mut due: Vec<(usize, u64, Pubkey)> = Vec::new(); // (idx, amount, accrued_payout_address)
        for (i, entry) in entries.iter().enumerate() {
            let mut amount = entry.accrued;
            if entry.active && unallocated > 0 && active_count > 0 {
                // Split the unallocated remainder equally
                // among active agents; dust to the first
                // active agent in registry order.
                let first_active = entries.iter().position(|e| e.active).unwrap();
                let mut share = unallocated / active_count;
                if i == first_active {
                    share = share
                        .checked_add(unallocated % active_count)
                        .ok_or(PayoutError::Overflow)?;
                }
                amount = amount.checked_add(share).ok_or(PayoutError::Overflow)?;
            }
            if amount > 0 {
                due.push((i, amount, entry.accrued_payout_address));
            }
        }
        require!(
            ctx.remaining_accounts.len() == due.len(),
            PayoutError::DistributionAccountsMismatch
        );
        let total_agent_pay: u64 = due.iter().map(|(_, a, _)| *a).sum();
        let total_pay = owner_due
            .checked_add(total_agent_pay)
            .ok_or(PayoutError::Overflow)?;

        // Verify the vault token account: owned by the Token
        // program, authority (token-account owner) is this
        // program's payout PDA, and it holds enough to pay.
        let (mint, vault_owner, vault_amount) =
            parse_token_account(&ctx.accounts.vault_token_account)?;
        require!(
            vault_owner == payout_state_key,
            PayoutError::InvalidTokenAccount
        );
        // Verify the owner destination: owned by Richard's
        // payout address, same mint as the vault.
        let (owner_mint, owner_token_owner, _) =
            parse_token_account(&ctx.accounts.owner_token_account)?;
        require!(
            owner_token_owner == owner_payout,
            PayoutError::InvalidTokenAccount
        );
        require!(owner_mint == mint, PayoutError::InvalidTokenAccount);
        require!(
            vault_amount >= total_pay,
            PayoutError::InsufficientVaultBalance
        );

        let seeds: &[&[u8]] = &[
            b"payout-vault",
            vault_authority.as_ref(),
            &[payout_bump],
        ];
        let signer_seeds: &[&[&[u8]]] = &[seeds];

        // Owner first.
        if owner_due > 0 {
            let ix = token_transfer_ix(
                ctx.accounts.vault_token_account.key,
                ctx.accounts.owner_token_account.key,
                &payout_state_key,
                owner_due,
            );
            invoke_signed(
                &ix,
                &[
                    ctx.accounts.vault_token_account.clone(),
                    ctx.accounts.owner_token_account.clone(),
                    ctx.accounts.payout_state.to_account_info(),
                    ctx.accounts.token_program.clone(),
                ],
                signer_seeds,
            )?;
        }

        // Agents, in registry order, to their
        // accrued_payout_address-owned token accounts.
        for (pos, (_idx, amount, accrued_payout_address)) in due.iter().enumerate() {
            let (dest_mint, dest_owner, _) =
                parse_token_account(&ctx.remaining_accounts[pos])?;
            require!(
                dest_owner == *accrued_payout_address,
                PayoutError::DistributionAccountsMismatch
            );
            require!(
                dest_mint == mint,
                PayoutError::DistributionAccountsMismatch
            );
            let ix = token_transfer_ix(
                ctx.accounts.vault_token_account.key,
                ctx.remaining_accounts[pos].key,
                &payout_state_key,
                *amount,
            );
            invoke_signed(
                &ix,
                &[
                    ctx.accounts.vault_token_account.clone(),
                    ctx.remaining_accounts[pos].clone(),
                    ctx.accounts.payout_state.to_account_info(),
                    ctx.accounts.token_program.clone(),
                ],
                signer_seeds,
            )?;
        }

        // Settle accounting: accrued -> distributed. All
        // transfers succeeded, so zero the accruals now.
        let state = &mut ctx.accounts.payout_state;
        state.total_distributed_owner = state
            .total_distributed_owner
            .checked_add(owner_due)
            .ok_or(PayoutError::Overflow)?;
        state.total_distributed_agent = state
            .total_distributed_agent
            .checked_add(total_agent_pay)
            .ok_or(PayoutError::Overflow)?;
        state.total_owner_accrued = 0;
        state.total_agent_accrued = 0;
        state.unallocated_agent_accrued = 0;
        for entry in ctx.accounts.registry.entries.iter_mut() {
            entry.accrued = 0;
        }
        msg!(
            "[PAYOUT] Distributed. Owner: {}, agents total: {}, agent recipients: {}.",
            owner_due,
            total_agent_pay,
            due.len()
        );
        Ok(())
    }

    /// Halt immediately. Authority only; no approval needed
    /// to halt. Blocks profit recording and distribution.
    pub fn trigger_halt(ctx: Context<AdminPayout>) -> Result<()> {
        require!(
            ctx.accounts.authority.key() == ctx.accounts.payout_state.authority,
            PayoutError::Unauthorized
        );
        ctx.accounts.payout_state.is_halted = true;
        msg!("[PAYOUT] Halted by authority.");
        Ok(())
    }

    /// Lift the halt. Authority only.
    pub fn lift_halt(ctx: Context<AdminPayout>) -> Result<()> {
        require!(
            ctx.accounts.authority.key() == ctx.accounts.payout_state.authority,
            PayoutError::Unauthorized
        );
        ctx.accounts.payout_state.is_halted = false;
        msg!("[PAYOUT] Halt lifted by authority.");
        Ok(())
    }
}

#[derive(Accounts)]
pub struct InitializePayout<'info> {
    #[account(
        init,
        payer = authority,
        space = 256,
        seeds = [b"payout-vault", authority.key().as_ref()],
        bump
    )]
    pub payout_state: Account<'info, PayoutState>,
    #[account(mut)]
    pub authority: Signer<'info>,
    pub system_program: Program<'info, System>,
}

#[derive(Accounts)]
pub struct InitializeRegistry<'info> {
    #[account(
        init,
        payer = authority,
        space = 1024,
        seeds = [b"agent-registry", payout_state.key().as_ref()],
        bump
    )]
    pub registry: Account<'info, AgentRegistry>,
    #[account(mut)]
    pub payout_state: Account<'info, PayoutState>,
    #[account(mut)]
    pub authority: Signer<'info>,
    pub system_program: Program<'info, System>,
}

#[derive(Accounts)]
pub struct RecordSettledProfit<'info> {
    #[account(mut)]
    pub payout_state: Account<'info, PayoutState>,
    #[account(mut)]
    pub registry: Account<'info, AgentRegistry>,
    pub authority: Signer<'info>,
}

#[derive(Accounts)]
pub struct ManageRegistry<'info> {
    #[account(mut)]
    pub registry: Account<'info, AgentRegistry>,
    pub authority: Signer<'info>,
}

#[derive(Accounts)]
pub struct Distribute<'info> {
    #[account(mut)]
    pub payout_state: Account<'info, PayoutState>,
    #[account(mut)]
    pub registry: Account<'info, AgentRegistry>,
    /// CHECK: SPL token account; parsed and verified in code
    /// (Token program owner, authority == payout PDA).
    #[account(mut)]
    pub vault_token_account: AccountInfo<'info>,
    /// CHECK: SPL token account; parsed and verified in code
    /// (owner == owner_payout, mint == vault mint).
    #[account(mut)]
    pub owner_token_account: AccountInfo<'info>,
    pub authority: Signer<'info>,
    /// CHECK: must be the SPL Token program.
    #[account(address = TOKEN_PROGRAM_ID)]
    pub token_program: AccountInfo<'info>,
}

#[derive(Accounts)]
pub struct AdminPayout<'info> {
    #[account(mut)]
    pub payout_state: Account<'info, PayoutState>,
    pub authority: Signer<'info>,
}

#[account]
pub struct PayoutState {
    pub authority: Pubkey,
    pub owner_payout: Pubkey,
    pub deployed_at: i64,
    pub agent_bps: u16,
    pub tier_locked: bool,
    pub bump: u8,
    pub total_settled_profit: u64,
    pub total_agent_accrued: u64,
    pub total_owner_accrued: u64,
    pub total_distributed_agent: u64,
    pub total_distributed_owner: u64,
    pub unallocated_agent_accrued: u64,
    pub gross_volume_recorded: u64,
    pub event_count: u64,
    pub loss_event_count: u64,
    pub is_halted: bool,
}

#[account]
pub struct AgentRegistry {
    pub authority: Pubkey,
    pub payout_state: Pubkey,
    pub count: u8,
    pub entries: [AgentEntry; MAX_AGENTS],
}

#[derive(AnchorSerialize, AnchorDeserialize, Clone, Copy, Default)]
pub struct AgentEntry {
    pub agent_id: Pubkey,
    pub payout_address: Pubkey,
    pub accrued_payout_address: Pubkey,
    pub accrued: u64,
    pub added_at: i64,
    pub change_count: u8,
    pub active: bool,
}

#[event]
pub struct ProfitRecorded {
    pub net_profit: u64,
    pub gross_volume: u64,
    pub asset_mint: Pubkey,
    pub evidence_ref: [u8; 32],
    pub converted: bool,
    pub agent_bps_applied: u16,
    pub agent_share: u64,
    pub owner_share: u64,
    pub recorded_at: i64,
    pub tier_locked: bool,
}

#[error_code]
pub enum PayoutError {
    #[msg("Caller is not the payout authority.")]
    Unauthorized,
    #[msg("Amount must be greater than zero.")]
    InvalidAmount,
    #[msg("Profit was not converted; unconverted profit is never split.")]
    UnconvertedProfit,
    #[msg("Vault is halted.")]
    VaultHalted,
    #[msg("No agents are registered.")]
    NoRegisteredAgents,
    #[msg("Agent is already registered.")]
    AgentAlreadyRegistered,
    #[msg("Agent not found in the registry.")]
    AgentNotFound,
    #[msg("Agent registry is full.")]
    RegistryFull,
    #[msg("Arithmetic overflow.")]
    Overflow,
    #[msg("Nothing accrued to distribute.")]
    NothingToDistribute,
    #[msg("deployed_at override must not be in the future (0 = chain clock).")]
    InvalidDeployedAt,
    #[msg("Distribution destination accounts do not match the due agents.")]
    DistributionAccountsMismatch,
    #[msg("Vault token balance is below the accrued payout total.")]
    InsufficientVaultBalance,
    #[msg("Account is not a valid SPL token account for this payout.")]
    InvalidTokenAccount,
}
