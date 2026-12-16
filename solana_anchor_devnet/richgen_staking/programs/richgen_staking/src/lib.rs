// RichGen Staking — richgen_staking
// Status 2026-11-15: SOURCE ONLY, NOT AUDITED, NOT DEPLOYED,
// NOT TESTED ON-CHAIN (until the local validator test below
// passes). Localnet only. Do not present this as safe,
// profitable, or mainnet-ready on the basis of this file.
//
// What this program is:
// A staking program for the high-value stakes Richard confirmed
// on 2026-11-15 (design doc PAYOUT_RAIL_DESIGN.md, gap 8 / Q5).
// It is generic over one SPL token mint, supplied as a parameter
// at initialize. The RICHGEN token does NOT exist as a deployed
// mint; no mint address is invented here. Tests create a fresh
// local test mint on localnet and throw it away.
//
// What it does:
// - initialize(mint): creates the config, the stake vault token
//   account, and the reward vault token account. Reward rate
//   defaults to 0 (no rewards accrue until the authority sets
//   a rate). High-value threshold defaults to UNSET (None).
// - stake / unstake: move tokens between the staker and the
//   vault. No lockup, no penalty: any unstake up to the staked
//   balance is allowed at any time (see README).
// - claim: pays out rewards accrued since the staker's last
//   update, from the pre-funded reward vault. The program never
//   mints tokens.
// - set_reward_rate / set_high_value_threshold: authority only.
// - halt / unhalt: authority only. Halt is immediate and blocks
//   stake, unstake, and claim; unhalt restores them.
//
// Reward units (exact): reward_rate is reward base units earned
// per 1 staked base unit per second, scaled by 1e9.
//   pending = staked_amount * reward_rate * elapsed_seconds / 1e9
// Example: 1,000,000 staked base units at rate 1,000 for 3 s
// accrues 1,000,000 * 1,000 * 3 / 1e9 = 3,000 reward base units.
// Rate 0 accrues exactly 0, whatever the elapsed time.
//
// High-value flag: a stake account is flagged is_high_value when
// its TOTAL staked balance is >= the threshold in effect at the
// time of a stake/unstake. The flag is evaluated only on
// stake/unstake; setting the threshold does NOT retroactively
// re-flag existing stakes, and unsetting it (None) does NOT
// clear flags until the next stake/unstake.
//
// Known simplifications (see README for the full list):
// - Rewards accrue lazily per stake account, at the rate in
//   effect when the staker next interacts (stake/unstake/
//   claim), applied to the whole period since their last
//   update. A rate change is NOT snapshotted per staker; if
//   the authority changes the rate, the new rate applies to
//   the full elapsed period since each staker's last update.
// - claim pays the full accrued amount or fails: if the reward
//   vault holds fewer tokens than accrued, the claim fails
//   (state unchanged) and the authority must top up the vault.
// - This program does NOT implement the 2%/3% net-profit split
//   (that is the separate payout program). Staking rewards here
//   are a configurable rate the authority sets; they are NOT
//   the locked 2%/3% deal, and no APY or tier from the
//   UNVERIFIED RichGen landing page is used anywhere.
//
// Still open, even if this compiles and its local tests pass:
// - Professional audit for the exact built program.
// - Devnet rehearsal with test tokens only.
// - A deploy signer Richard controls, funding, and his explicit
//   approval for that exact audited build (the deploy-payer plan
//   was cancelled 2026-11-05; there is currently no payer).
// - The earning source, the asset rewards arrive in, and what
//   counts as a high-value stake are Richard's decisions, not
//   this file's. The threshold default is UNSET, not a number.

use anchor_lang::prelude::*;
use anchor_spl::token::{self, Mint, Token, TokenAccount, Transfer};

// PLACEHOLDER ONLY — disposable build-test keypair, generated
// 2026-11-15 for localnet testing only. Never present this as
// a mainnet program ID, and never reuse it for a real deploy.
declare_id!("76pnZAS5AwKHKiaN8AiomndhoGjrFhn5pYAACQryuSU7");

/// Fixed-point scale for reward_rate: pending rewards are
/// staked * rate * elapsed_seconds / RATE_SCALE.
pub const RATE_SCALE: u128 = 1_000_000_000;

#[program]
pub mod richgen_staking {
    use super::*;

    pub fn initialize(ctx: Context<Initialize>) -> Result<()> {
        let config = &mut ctx.accounts.config;
        config.authority = ctx.accounts.payer.key();
        config.mint = ctx.accounts.mint.key();
        config.reward_rate = 0;
        config.high_value_threshold = None;
        config.total_staked = 0;
        config.is_halted = false;
        config.vault_bump = ctx.bumps.vault_authority;
        msg!(
            "[STAKE] Initialized. Authority: {}, mint: {}, reward_rate: 0, threshold: unset.",
            config.authority,
            config.mint
        );
        Ok(())
    }

    pub fn stake(ctx: Context<Stake>, amount: u64) -> Result<()> {
        require!(amount > 0, StakeError::InvalidAmount);
        require!(!ctx.accounts.config.is_halted, StakeError::StakingHalted);
        let clock = Clock::get()?;
        let rate = ctx.accounts.config.reward_rate;

        let stake_account = &mut ctx.accounts.stake_account;
        // First touch: bind the account to this staker + config.
        // (PDA seeds already bind it; these fields are set every
        // time to the same values, so a re-init cannot rebind it.)
        stake_account.staker = ctx.accounts.staker.key();
        stake_account.config = ctx.accounts.config.key();
        accrue(stake_account, rate, clock.unix_timestamp)?;

        // Move the tokens in first (CPI), then update balances.
        // The whole transaction is atomic: a failed transfer
        // rolls the accrual back too.
        let cpi_ctx = CpiContext::new(
            ctx.accounts.token_program.to_account_info(),
            Transfer {
                from: ctx.accounts.staker_token_account.to_account_info(),
                to: ctx.accounts.vault.to_account_info(),
                authority: ctx.accounts.staker.to_account_info(),
            },
        );
        token::transfer(cpi_ctx, amount)?;

        let stake_account = &mut ctx.accounts.stake_account;
        stake_account.amount = stake_account
            .amount
            .checked_add(amount)
            .ok_or(StakeError::Overflow)?;
        stake_account.last_update = clock.unix_timestamp;
        stake_account.is_high_value = is_high_value(
            ctx.accounts.config.high_value_threshold,
            stake_account.amount,
        );
        let config = &mut ctx.accounts.config;
        config.total_staked = config
            .total_staked
            .checked_add(amount)
            .ok_or(StakeError::Overflow)?;
        msg!(
            "[STAKE] Staked {}. Total staked: {}, high_value: {}.",
            amount,
            stake_account.amount,
            stake_account.is_high_value
        );
        Ok(())
    }

    pub fn unstake(ctx: Context<Unstake>, amount: u64) -> Result<()> {
        require!(amount > 0, StakeError::InvalidAmount);
        require!(!ctx.accounts.config.is_halted, StakeError::StakingHalted);
        require!(
            amount <= ctx.accounts.stake_account.amount,
            StakeError::InsufficientStake
        );
        let clock = Clock::get()?;
        let rate = ctx.accounts.config.reward_rate;

        let stake_account = &mut ctx.accounts.stake_account;
        accrue(stake_account, rate, clock.unix_timestamp)?;

        let config_key = ctx.accounts.config.key();
        let seeds: &[&[u8]] = &[
            b"vault-authority",
            config_key.as_ref(),
            &[ctx.accounts.config.vault_bump],
        ];
        let signer_seeds = &[seeds];
        let cpi_ctx = CpiContext::new_with_signer(
            ctx.accounts.token_program.to_account_info(),
            Transfer {
                from: ctx.accounts.vault.to_account_info(),
                to: ctx.accounts.staker_token_account.to_account_info(),
                authority: ctx.accounts.vault_authority.to_account_info(),
            },
            signer_seeds,
        );
        token::transfer(cpi_ctx, amount)?;

        let stake_account = &mut ctx.accounts.stake_account;
        stake_account.amount = stake_account
            .amount
            .checked_sub(amount)
            .ok_or(StakeError::Overflow)?;
        stake_account.last_update = clock.unix_timestamp;
        stake_account.is_high_value = is_high_value(
            ctx.accounts.config.high_value_threshold,
            stake_account.amount,
        );
        let config = &mut ctx.accounts.config;
        config.total_staked = config
            .total_staked
            .checked_sub(amount)
            .ok_or(StakeError::Overflow)?;
        msg!(
            "[STAKE] Unstaked {}. Remaining staked: {}, high_value: {}.",
            amount,
            stake_account.amount,
            stake_account.is_high_value
        );
        Ok(())
    }

    pub fn claim(ctx: Context<Claim>) -> Result<()> {
        require!(!ctx.accounts.config.is_halted, StakeError::StakingHalted);
        let clock = Clock::get()?;
        let rate = ctx.accounts.config.reward_rate;

        let stake_account = &mut ctx.accounts.stake_account;
        accrue(stake_account, rate, clock.unix_timestamp)?;
        let owed = stake_account.rewards_accrued;
        if owed > 0 {
            require!(
                ctx.accounts.reward_vault.amount >= owed,
                StakeError::InsufficientRewardFunds
            );
            let config_key = ctx.accounts.config.key();
            let seeds: &[&[u8]] = &[
                b"vault-authority",
                config_key.as_ref(),
                &[ctx.accounts.config.vault_bump],
            ];
            let signer_seeds = &[seeds];
            let cpi_ctx = CpiContext::new_with_signer(
                ctx.accounts.token_program.to_account_info(),
                Transfer {
                    from: ctx.accounts.reward_vault.to_account_info(),
                    to: ctx.accounts.staker_token_account.to_account_info(),
                    authority: ctx.accounts.vault_authority.to_account_info(),
                },
                signer_seeds,
            );
            token::transfer(cpi_ctx, owed)?;
        }
        let stake_account = &mut ctx.accounts.stake_account;
        stake_account.rewards_accrued = 0;
        stake_account.last_update = clock.unix_timestamp;
        msg!("[STAKE] Claimed {} reward tokens.", owed);
        Ok(())
    }

    pub fn set_reward_rate(ctx: Context<Admin>, reward_rate: u64) -> Result<()> {
        require!(
            ctx.accounts.authority.key() == ctx.accounts.config.authority,
            StakeError::Unauthorized
        );
        ctx.accounts.config.reward_rate = reward_rate;
        msg!("[STAKE] Reward rate set to {}.", reward_rate);
        Ok(())
    }

    pub fn set_high_value_threshold(
        ctx: Context<Admin>,
        threshold: Option<u64>,
    ) -> Result<()> {
        require!(
            ctx.accounts.authority.key() == ctx.accounts.config.authority,
            StakeError::Unauthorized
        );
        ctx.accounts.config.high_value_threshold = threshold;
        match threshold {
            Some(t) => msg!("[STAKE] High-value threshold set to {}.", t),
            None => msg!("[STAKE] High-value threshold unset."),
        }
        Ok(())
    }

    pub fn halt(ctx: Context<Admin>) -> Result<()> {
        require!(
            ctx.accounts.authority.key() == ctx.accounts.config.authority,
            StakeError::Unauthorized
        );
        ctx.accounts.config.is_halted = true;
        msg!("[STAKE] Halted by authority.");
        Ok(())
    }

    pub fn unhalt(ctx: Context<Admin>) -> Result<()> {
        require!(
            ctx.accounts.authority.key() == ctx.accounts.config.authority,
            StakeError::Unauthorized
        );
        ctx.accounts.config.is_halted = false;
        msg!("[STAKE] Halt lifted by authority.");
        Ok(())
    }
}

/// Accrue pending rewards into rewards_accrued for the elapsed
/// time since the stake's last update, at the given rate.
/// Uses u128 intermediates so amount * rate * elapsed cannot
/// overflow u64; the result must still fit in u64.
fn accrue(stake: &mut StakeAccount, rate: u64, now: i64) -> Result<()> {
    if stake.amount == 0 || rate == 0 || now <= stake.last_update {
        return Ok(());
    }
    let elapsed = (now - stake.last_update) as u128;
    let pending = (stake.amount as u128)
        .checked_mul(rate as u128)
        .and_then(|v| v.checked_mul(elapsed))
        .and_then(|v| v.checked_div(RATE_SCALE))
        .ok_or(StakeError::Overflow)?;
    let pending_u64: u64 = pending.try_into().map_err(|_| StakeError::Overflow)?;
    stake.rewards_accrued = stake
        .rewards_accrued
        .checked_add(pending_u64)
        .ok_or(StakeError::Overflow)?;
    Ok(())
}

fn is_high_value(threshold: Option<u64>, total_staked: u64) -> bool {
    match threshold {
        Some(t) => total_staked >= t,
        None => false,
    }
}

#[derive(Accounts)]
pub struct Initialize<'info> {
    #[account(
        init,
        payer = payer,
        space = 8 + 32 + 32 + 8 + 9 + 8 + 1 + 1
    )]
    pub config: Account<'info, StakingConfig>,
    /// CHECK: PDA that owns the vault token accounts. It holds no
    /// data and signs only via seeds; verified by the seeds below.
    #[account(seeds = [b"vault-authority", config.key().as_ref()], bump)]
    pub vault_authority: UncheckedAccount<'info>,
    #[account(
        init,
        payer = payer,
        seeds = [b"vault", config.key().as_ref()],
        bump,
        token::mint = mint,
        token::authority = vault_authority,
    )]
    pub vault: Account<'info, TokenAccount>,
    #[account(
        init,
        payer = payer,
        seeds = [b"reward-vault", config.key().as_ref()],
        bump,
        token::mint = mint,
        token::authority = vault_authority,
    )]
    pub reward_vault: Account<'info, TokenAccount>,
    pub mint: Account<'info, Mint>,
    #[account(mut)]
    pub payer: Signer<'info>,
    pub token_program: Program<'info, Token>,
    pub system_program: Program<'info, System>,
}

#[derive(Accounts)]
pub struct Stake<'info> {
    #[account(mut)]
    pub config: Account<'info, StakingConfig>,
    #[account(
        init_if_needed,
        payer = staker,
        space = 8 + 32 + 32 + 8 + 8 + 8 + 1 + 1,
        seeds = [b"stake", config.key().as_ref(), staker.key().as_ref()],
        bump,
    )]
    pub stake_account: Account<'info, StakeAccount>,
    #[account(mut)]
    pub staker: Signer<'info>,
    #[account(mut, token::mint = config.mint, token::authority = staker)]
    pub staker_token_account: Account<'info, TokenAccount>,
    #[account(
        mut,
        seeds = [b"vault", config.key().as_ref()],
        bump,
        token::mint = config.mint,
        token::authority = vault_authority,
    )]
    pub vault: Account<'info, TokenAccount>,
    /// CHECK: PDA that owns the vault token accounts; verified by seeds.
    #[account(seeds = [b"vault-authority", config.key().as_ref()], bump = config.vault_bump)]
    pub vault_authority: UncheckedAccount<'info>,
    pub token_program: Program<'info, Token>,
    pub system_program: Program<'info, System>,
}

#[derive(Accounts)]
pub struct Unstake<'info> {
    #[account(mut)]
    pub config: Account<'info, StakingConfig>,
    #[account(
        mut,
        seeds = [b"stake", config.key().as_ref(), staker.key().as_ref()],
        bump = stake_account.bump,
    )]
    pub stake_account: Account<'info, StakeAccount>,
    #[account(mut)]
    pub staker: Signer<'info>,
    #[account(mut, token::mint = config.mint, token::authority = staker)]
    pub staker_token_account: Account<'info, TokenAccount>,
    #[account(
        mut,
        seeds = [b"vault", config.key().as_ref()],
        bump,
        token::mint = config.mint,
        token::authority = vault_authority,
    )]
    pub vault: Account<'info, TokenAccount>,
    /// CHECK: PDA that owns the vault token accounts; verified by seeds.
    #[account(seeds = [b"vault-authority", config.key().as_ref()], bump = config.vault_bump)]
    pub vault_authority: UncheckedAccount<'info>,
    pub token_program: Program<'info, Token>,
}

#[derive(Accounts)]
pub struct Claim<'info> {
    #[account(mut)]
    pub config: Account<'info, StakingConfig>,
    #[account(
        mut,
        seeds = [b"stake", config.key().as_ref(), staker.key().as_ref()],
        bump = stake_account.bump,
    )]
    pub stake_account: Account<'info, StakeAccount>,
    #[account(mut)]
    pub staker: Signer<'info>,
    #[account(mut, token::mint = config.mint, token::authority = staker)]
    pub staker_token_account: Account<'info, TokenAccount>,
    #[account(
        mut,
        seeds = [b"reward-vault", config.key().as_ref()],
        bump,
        token::mint = config.mint,
        token::authority = vault_authority,
    )]
    pub reward_vault: Account<'info, TokenAccount>,
    /// CHECK: PDA that owns the vault token accounts; verified by seeds.
    #[account(seeds = [b"vault-authority", config.key().as_ref()], bump = config.vault_bump)]
    pub vault_authority: UncheckedAccount<'info>,
    pub token_program: Program<'info, Token>,
}

#[derive(Accounts)]
pub struct Admin<'info> {
    #[account(mut)]
    pub config: Account<'info, StakingConfig>,
    pub authority: Signer<'info>,
}

#[account]
pub struct StakingConfig {
    pub authority: Pubkey,
    pub mint: Pubkey,
    pub reward_rate: u64,
    pub high_value_threshold: Option<u64>,
    pub total_staked: u64,
    pub is_halted: bool,
    pub vault_bump: u8,
}

#[account]
pub struct StakeAccount {
    pub staker: Pubkey,
    pub config: Pubkey,
    pub amount: u64,
    pub rewards_accrued: u64,
    pub last_update: i64,
    pub is_high_value: bool,
    pub bump: u8,
}

#[error_code]
pub enum StakeError {
    #[msg("Caller is not the staking authority.")]
    Unauthorized,
    #[msg("Amount must be greater than zero.")]
    InvalidAmount,
    #[msg("Staking is halted.")]
    StakingHalted,
    #[msg("Unstake amount exceeds staked balance.")]
    InsufficientStake,
    #[msg("Reward vault holds fewer tokens than accrued rewards.")]
    InsufficientRewardFunds,
    #[msg("Arithmetic overflow.")]
    Overflow,
}
