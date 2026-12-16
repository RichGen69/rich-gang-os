import * as anchor from "@coral-xyz/anchor";
import { Program } from "@coral-xyz/anchor";
import { RichgenStaking } from "../target/types/richgen_staking";
import {
  createMint,
  getAccount,
  getOrCreateAssociatedTokenAccount,
  mintTo,
} from "@solana/spl-token";
import { Keypair, LAMPORTS_PER_SOL, PublicKey } from "@solana/web3.js";
import { assert } from "chai";

// NOTE on .accounts() calls: Anchor 0.31 auto-derives PDA accounts from
// the IDL seeds, so PDA accounts (vault, rewardVault, vaultAuthority,
// stakeAccount) are NOT passed here — only the non-PDA accounts are.
// The PDA addresses themselves are still derived explicitly in this file
// (findProgramAddressSync) for balance reads and account fetches.

const RATE_SCALE = 1_000_000_000n;
const DECIMALS = 6;

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

async function expectError(p: Promise<any>, code: string) {
  try {
    await p;
  } catch (e: any) {
    const errCode = e?.error?.errorCode?.code as string | undefined;
    const text = String(e?.message ?? e);
    if (errCode === code || text.includes(code)) return;
    throw new Error(`expected error ${code}, got ${errCode ?? text}`);
  }
  throw new Error(`expected error ${code}, but the call succeeded`);
}

describe("richgen_staking", () => {
  anchor.setProvider(anchor.AnchorProvider.env());
  const provider = anchor.getProvider() as anchor.AnchorProvider;
  const program = anchor.workspace.richgenStaking as Program<RichgenStaking>;
  const authority = provider.wallet.publicKey;

  let mint: PublicKey;
  let config: Keypair;
  let vaultAuthority: PublicKey;
  let vault: PublicKey;
  let rewardVault: PublicKey;

  async function makeStaker(fund: bigint): Promise<{
    keypair: Keypair;
    ata: PublicKey;
  }> {
    const kp = Keypair.generate();
    const sig = await provider.connection.requestAirdrop(
      kp.publicKey,
      2 * LAMPORTS_PER_SOL
    );
    await provider.connection.confirmTransaction(sig);
    const ata = (
      await getOrCreateAssociatedTokenAccount(
        provider.connection,
        (provider.wallet as any).payer,
        mint,
        kp.publicKey
      )
    ).address;
    await mintTo(
      provider.connection,
      (provider.wallet as any).payer,
      mint,
      ata,
      authority,
      fund
    );
    return { keypair: kp, ata };
  }

  async function tokenBalance(addr: PublicKey): Promise<bigint> {
    return (await getAccount(provider.connection, addr)).amount;
  }

  function stakePda(staker: PublicKey): PublicKey {
    return PublicKey.findProgramAddressSync(
      [
        Buffer.from("stake"),
        config.publicKey.toBuffer(),
        staker.toBuffer(),
      ],
      program.programId
    )[0];
  }

  async function blockTimeOf(sig: string): Promise<number> {
    for (let i = 0; i < 20; i++) {
      const tx = await provider.connection.getTransaction(sig, {
        commitment: "confirmed",
      });
      if (tx?.slot !== undefined && tx.slot !== null) {
        const t = await provider.connection.getBlockTime(tx.slot);
        if (t !== null) return t;
      }
      await sleep(500);
    }
    throw new Error("could not resolve block time for " + sig);
  }

  before(async () => {
    mint = await createMint(
      provider.connection,
      (provider.wallet as any).payer,
      authority,
      null,
      DECIMALS
    );
    config = Keypair.generate();
    [vaultAuthority] = PublicKey.findProgramAddressSync(
      [Buffer.from("vault-authority"), config.publicKey.toBuffer()],
      program.programId
    );
    [vault] = PublicKey.findProgramAddressSync(
      [Buffer.from("vault"), config.publicKey.toBuffer()],
      program.programId
    );
    [rewardVault] = PublicKey.findProgramAddressSync(
      [Buffer.from("reward-vault"), config.publicKey.toBuffer()],
      program.programId
    );
    await program.methods
      .initialize()
      .accounts({
        config: config.publicKey,
        mint,
        payer: authority,
          })
      .signers([config])
      .rpc();
    // Pre-fund the reward vault so claims can pay out.
    await mintTo(
      provider.connection,
      (provider.wallet as any).payer,
      mint,
      rewardVault,
      authority,
      100_000_000n
    );
  });

  it("initializes with rate 0, threshold unset, not halted", async () => {
    const cfg = await program.account.stakingConfig.fetch(config.publicKey);
    assert.equal(cfg.authority.toBase58(), authority.toBase58());
    assert.equal(cfg.mint.toBase58(), mint.toBase58());
    assert.equal(cfg.rewardRate.toNumber(), 0);
    assert.equal(cfg.highValueThreshold, null);
    assert.equal(cfg.totalStaked.toNumber(), 0);
    assert.equal(cfg.isHalted, false);
    assert.equal(await tokenBalance(vault), 0n);
    assert.equal(await tokenBalance(rewardVault), 100_000_000n);
  });

  it("stake/unstake round-trip with exact token balances", async () => {
    const { keypair: staker, ata } = await makeStaker(10_000_000n);
    const pda = stakePda(staker.publicKey);
    const stakeIx = {
      config: config.publicKey,
      staker: staker.publicKey,
      stakerTokenAccount: ata,
    };
    const unstakeIx = {
      config: config.publicKey,
      staker: staker.publicKey,
      stakerTokenAccount: ata,
    };

    await program.methods
      .stake(new anchor.BN(1_000_000))
      .accounts(stakeIx)
      .signers([staker])
      .rpc();
    assert.equal(await tokenBalance(ata), 9_000_000n);
    assert.equal(await tokenBalance(vault), 1_000_000n);
    let stake = await program.account.stakeAccount.fetch(pda);
    assert.equal(stake.amount.toNumber(), 1_000_000);
    let cfg = await program.account.stakingConfig.fetch(config.publicKey);
    assert.equal(cfg.totalStaked.toNumber(), 1_000_000);

    await program.methods
      .unstake(new anchor.BN(400_000))
      .accounts(unstakeIx)
      .signers([staker])
      .rpc();
    assert.equal(await tokenBalance(ata), 9_400_000n);
    assert.equal(await tokenBalance(vault), 600_000n);

    await program.methods
      .unstake(new anchor.BN(600_000))
      .accounts(unstakeIx)
      .signers([staker])
      .rpc();
    assert.equal(await tokenBalance(ata), 10_000_000n);
    assert.equal(await tokenBalance(vault), 0n);
    stake = await program.account.stakeAccount.fetch(pda);
    assert.equal(stake.amount.toNumber(), 0);
    cfg = await program.account.stakingConfig.fetch(config.publicKey);
    assert.equal(cfg.totalStaked.toNumber(), 0);
  });

  it("claim accrues zero at the default rate 0", async () => {
    const { keypair: staker, ata } = await makeStaker(10_000_000n);
    const pda = stakePda(staker.publicKey);
    const stakeIx = {
      config: config.publicKey,
      staker: staker.publicKey,
      stakerTokenAccount: ata,
    };
    const unstakeIx = {
      config: config.publicKey,
      staker: staker.publicKey,
      stakerTokenAccount: ata,
    };
    const claimIx = {
      config: config.publicKey,
      staker: staker.publicKey,
      stakerTokenAccount: ata,
    };
    await program.methods
      .stake(new anchor.BN(1_000_000))
      .accounts(stakeIx)
      .signers([staker])
      .rpc();
    await sleep(2000);
    await program.methods
      .claim()
      .accounts(claimIx)
      .signers([staker])
      .rpc();
    // No rewards at rate 0: user balance is exactly stake-out only.
    assert.equal(await tokenBalance(ata), 9_000_000n);
    const stake = await program.account.stakeAccount.fetch(pda);
    assert.equal(stake.rewardsAccrued.toNumber(), 0);
    // Clean up: unstake everything.
    await program.methods
      .unstake(new anchor.BN(1_000_000))
      .accounts(unstakeIx)
      .signers([staker])
      .rpc();
    assert.equal(await tokenBalance(ata), 10_000_000n);
  });

  it("claim accrues exactly at the configured rate", async () => {
    const { keypair: staker, ata } = await makeStaker(10_000_000n);
    const pda = stakePda(staker.publicKey);
    const stakeIx = {
      config: config.publicKey,
      staker: staker.publicKey,
      stakerTokenAccount: ata,
    };
    const unstakeIx = {
      config: config.publicKey,
      staker: staker.publicKey,
      stakerTokenAccount: ata,
    };
    const claimIx = {
      config: config.publicKey,
      staker: staker.publicKey,
      stakerTokenAccount: ata,
    };
    await program.methods
      .setRewardRate(new anchor.BN(1_000))
      .accounts({ config: config.publicKey, authority })
      .rpc();
    await program.methods
      .stake(new anchor.BN(1_000_000))
      .accounts(stakeIx)
      .signers([staker])
      .rpc();
    await sleep(3000);
    const before = await program.account.stakeAccount.fetch(pda);
    const lastUpdate = before.lastUpdate.toNumber();
    const sig = await program.methods
      .claim()
      .accounts(claimIx)
      .signers([staker])
      .rpc();
    const claimTime = await blockTimeOf(sig);
    const elapsed = BigInt(claimTime - lastUpdate);
    assert.isAtLeast(Number(elapsed), 2, "wait did not register on-chain");
    const expected =
      (1_000_000n * 1_000n * elapsed) / RATE_SCALE;
    assert.isTrue(expected > 0n);
    assert.equal(await tokenBalance(ata), 9_000_000n + expected);
    const after = await program.account.stakeAccount.fetch(pda);
    assert.equal(after.rewardsAccrued.toNumber(), 0);
    // Reset rate to 0 so later tests are not affected.
    await program.methods
      .setRewardRate(new anchor.BN(0))
      .accounts({ config: config.publicKey, authority })
      .rpc();
    // Clean up: unstake everything.
    await program.methods
      .unstake(new anchor.BN(1_000_000))
      .accounts(unstakeIx)
      .signers([staker])
      .rpc();
    assert.equal(await tokenBalance(ata), 10_000_000n + expected);
  });

  it("unstake rules: zero and over-balance rejected, full unstake allowed", async () => {
    const { keypair: staker, ata } = await makeStaker(10_000_000n);
    const pda = stakePda(staker.publicKey);
    const stakeIx = {
      config: config.publicKey,
      staker: staker.publicKey,
      stakerTokenAccount: ata,
    };
    const unstakeIx = {
      config: config.publicKey,
      staker: staker.publicKey,
      stakerTokenAccount: ata,
    };
    // Zero-amount stake is rejected.
    await expectError(
      program.methods
        .stake(new anchor.BN(0))
        .accounts(stakeIx)
        .signers([staker])
        .rpc(),
      "InvalidAmount"
    );
    await program.methods
      .stake(new anchor.BN(500_000))
      .accounts(stakeIx)
      .signers([staker])
      .rpc();
    // Zero-amount unstake is rejected.
    await expectError(
      program.methods
        .unstake(new anchor.BN(0))
        .accounts(unstakeIx)
        .signers([staker])
        .rpc(),
      "InvalidAmount"
    );
    // Unstaking more than staked is rejected.
    await expectError(
      program.methods
        .unstake(new anchor.BN(500_001))
        .accounts(unstakeIx)
        .signers([staker])
        .rpc(),
      "InsufficientStake"
    );
    // Full unstake is allowed: no lockup, no penalty.
    await program.methods
      .unstake(new anchor.BN(500_000))
      .accounts(unstakeIx)
      .signers([staker])
      .rpc();
    assert.equal(await tokenBalance(ata), 10_000_000n);
    assert.equal(await tokenBalance(vault), 0n);
    // pda is only used for fetches; keep the reference explicit.
    assert.isTrue(pda.toBase58().length > 0);
  });

  it("threshold flagging once set: below not flagged, at/above flagged", async () => {
    await program.methods
      .setHighValueThreshold(new anchor.BN(500_000))
      .accounts({ config: config.publicKey, authority })
      .rpc();
    const { keypair: staker, ata } = await makeStaker(10_000_000n);
    const pda = stakePda(staker.publicKey);
    const stakeIx = {
      config: config.publicKey,
      staker: staker.publicKey,
      stakerTokenAccount: ata,
    };
    const unstakeIx = {
      config: config.publicKey,
      staker: staker.publicKey,
      stakerTokenAccount: ata,
    };
    await program.methods
      .stake(new anchor.BN(400_000))
      .accounts(stakeIx)
      .signers([staker])
      .rpc();
    let stake = await program.account.stakeAccount.fetch(pda);
    assert.equal(stake.isHighValue, false);
    // Cumulative 500,000 == threshold -> flagged.
    await program.methods
      .stake(new anchor.BN(100_000))
      .accounts(stakeIx)
      .signers([staker])
      .rpc();
    stake = await program.account.stakeAccount.fetch(pda);
    assert.equal(stake.isHighValue, true);
    // Drop 1 below threshold -> flag clears.
    await program.methods
      .unstake(new anchor.BN(1))
      .accounts(unstakeIx)
      .signers([staker])
      .rpc();
    stake = await program.account.stakeAccount.fetch(pda);
    assert.equal(stake.isHighValue, false);
    // Unset threshold: a fresh large stake is not flagged.
    await program.methods
      .setHighValueThreshold(null)
      .accounts({ config: config.publicKey, authority })
      .rpc();
    const fresh = await makeStaker(10_000_000n);
    const freshPda = stakePda(fresh.keypair.publicKey);
    await program.methods
      .stake(new anchor.BN(1_000_000))
      .accounts({
        config: config.publicKey,
        staker: fresh.keypair.publicKey,
        stakerTokenAccount: fresh.ata,
          })
      .signers([fresh.keypair])
      .rpc();
    const freshStake = await program.account.stakeAccount.fetch(freshPda);
    assert.equal(freshStake.isHighValue, false);
  });

  it("halt blocks stake/unstake/claim and unhalt restores them", async () => {
    const { keypair: staker, ata } = await makeStaker(10_000_000n);
    const pda = stakePda(staker.publicKey);
    const stakeIx = {
      config: config.publicKey,
      staker: staker.publicKey,
      stakerTokenAccount: ata,
    };
    const unstakeIx = {
      config: config.publicKey,
      staker: staker.publicKey,
      stakerTokenAccount: ata,
    };
    const claimIx = {
      config: config.publicKey,
      staker: staker.publicKey,
      stakerTokenAccount: ata,
    };
    await program.methods
      .stake(new anchor.BN(100_000))
      .accounts(stakeIx)
      .signers([staker])
      .rpc();
    // Unauthorized halt is rejected.
    const attacker = Keypair.generate();
    await expectError(
      program.methods
        .halt()
        .accounts({ config: config.publicKey, authority: attacker.publicKey })
        .signers([attacker])
        .rpc(),
      "Unauthorized"
    );
    // Authority halts.
    await program.methods
      .halt()
      .accounts({ config: config.publicKey, authority })
      .rpc();
    const cfg = await program.account.stakingConfig.fetch(config.publicKey);
    assert.equal(cfg.isHalted, true);
    await expectError(
      program.methods.stake(new anchor.BN(1)).accounts(stakeIx).signers([staker]).rpc(),
      "StakingHalted"
    );
    await expectError(
      program.methods.unstake(new anchor.BN(1)).accounts(unstakeIx).signers([staker]).rpc(),
      "StakingHalted"
    );
    await expectError(
      program.methods.claim().accounts(claimIx).signers([staker]).rpc(),
      "StakingHalted"
    );
    // Unhalt restores all three.
    await program.methods
      .unhalt()
      .accounts({ config: config.publicKey, authority })
      .rpc();
    await program.methods
      .stake(new anchor.BN(1))
      .accounts(stakeIx)
      .signers([staker])
      .rpc();
    await program.methods
      .unstake(new anchor.BN(1))
      .accounts(unstakeIx)
      .signers([staker])
      .rpc();
    await program.methods
      .claim()
      .accounts(claimIx)
      .signers([staker])
      .rpc();
    // Clean up.
    await program.methods
      .unstake(new anchor.BN(100_000))
      .accounts(unstakeIx)
      .signers([staker])
      .rpc();
    assert.equal(await tokenBalance(ata), 10_000_000n);
    assert.isTrue(pda.toBase58().length > 0);
  });

  it("unauthorized set_reward_rate / set_high_value_threshold rejected", async () => {
    const attacker = Keypair.generate();
    await expectError(
      program.methods
        .setRewardRate(new anchor.BN(999))
        .accounts({ config: config.publicKey, authority: attacker.publicKey })
        .signers([attacker])
        .rpc(),
      "Unauthorized"
    );
    await expectError(
      program.methods
        .setHighValueThreshold(new anchor.BN(1))
        .accounts({ config: config.publicKey, authority: attacker.publicKey })
        .signers([attacker])
        .rpc(),
      "Unauthorized"
    );
    // Rate unchanged by the rejected attempts.
    const cfg = await program.account.stakingConfig.fetch(config.publicKey);
    assert.equal(cfg.rewardRate.toNumber(), 0);
    assert.equal(cfg.highValueThreshold, null);
  });
});
