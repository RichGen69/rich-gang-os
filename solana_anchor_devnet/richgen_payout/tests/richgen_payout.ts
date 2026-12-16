import * as anchor from "@coral-xyz/anchor";
import { Program } from "@coral-xyz/anchor";
import { RichgenPayout } from "../target/types/richgen_payout";
import {
  createAssociatedTokenAccountInstruction,
  createInitializeMintInstruction,
  createMintToInstruction,
  getAssociatedTokenAddressSync,
  MINT_SIZE,
  TOKEN_PROGRAM_ID,
} from "@solana/spl-token";
import {
  Keypair,
  LAMPORTS_PER_SOL,
  PublicKey,
  SystemProgram,
  SYSVAR_CLOCK_PUBKEY,
  Transaction,
} from "@solana/web3.js";
import { assert } from "chai";

// Richard's receiving wallet (PUBLIC address only, from the
// design doc). Receiving only; never a deploy payer. Used here
// only as the owner_payout parameter — no private key exists
// for it anywhere in this repo.
const RICHARD_WALLET = new PublicKey(
  "6xeAcsjkTsQz8FGMTDhTUu6DTvKP2p1gKxfrEmtGBGca"
);

describe("richgen_payout", () => {
  anchor.setProvider(anchor.AnchorProvider.env());
  const provider = anchor.getProvider() as anchor.AnchorProvider;
  const connection = provider.connection;
  const program = anchor.workspace
    .richgenPayout as Program<RichgenPayout>;

  // Read the chain clock (unix_timestamp lives at offset 32
  // in the clock sysvar account data).
  async function chainNow(): Promise<number> {
    const info = await connection.getAccountInfo(SYSVAR_CLOCK_PUBKEY);
    assert.isNotNull(info, "clock sysvar missing");
    return Number(info!.data.readBigInt64LE(32));
  }

  function payoutPda(authority: PublicKey): PublicKey {
    return PublicKey.findProgramAddressSync(
      [Buffer.from("payout-vault"), authority.toBuffer()],
      program.programId
    )[0];
  }

  function registryPda(payoutState: PublicKey): PublicKey {
    return PublicKey.findProgramAddressSync(
      [Buffer.from("agent-registry"), payoutState.toBuffer()],
      program.programId
    )[0];
  }

  async function newAuthority(): Promise<Keypair> {
    const kp = Keypair.generate();
    const sig = await connection.requestAirdrop(
      kp.publicKey,
      2 * LAMPORTS_PER_SOL
    );
    await connection.confirmTransaction(sig, "confirmed");
    return kp;
  }

  async function initVault(
    authority: Keypair,
    deployedAtOverride: number
  ): Promise<{ payoutState: PublicKey; registry: PublicKey }> {
    const payoutState = payoutPda(authority.publicKey);
    const registry = registryPda(payoutState);
    await program.methods
      .initializePayout(RICHARD_WALLET, new anchor.BN(deployedAtOverride))
      .accounts({
        // payoutState is a PDA (seeds: "payout-vault", authority)
        // — Anchor resolves it from `authority`, so it is not
        // passed here.
        authority: authority.publicKey,
        // systemProgram is auto-resolved by Anchor.
      })
      .signers([authority])
      .rpc();
    await program.methods
      .initializeRegistry()
      .accounts({
        // registry is a PDA (seeds: "agent-registry", payoutState)
        // — Anchor resolves it from `payoutState`.
        payoutState,
        authority: authority.publicKey,
        // systemProgram is auto-resolved by Anchor.
      })
      .signers([authority])
      .rpc();
    return { payoutState, registry };
  }

  function evidence(n: number): number[] {
    const arr = new Array<number>(32).fill(0);
    arr[0] = n;
    return arr;
  }

  async function recordProfit(
    authority: Keypair,
    payoutState: PublicKey,
    registry: PublicKey,
    netProfit: number,
    grossVolume: number,
    converted: boolean,
    assetMint: PublicKey
  ) {
    return program.methods
      .recordSettledProfit(
        new anchor.BN(netProfit),
        new anchor.BN(grossVolume),
        converted,
        assetMint,
        evidence(1)
      )
      .accounts({ payoutState, registry, authority: authority.publicKey })
      .signers([authority])
      .rpc();
  }

  async function expectError(promise: Promise<unknown>, needle: string) {
    try {
      await promise;
      assert.fail(`expected error containing "${needle}"`);
    } catch (err: any) {
      const msg = String(err?.message ?? err);
      assert.include(msg, needle, `error should mention ${needle}: ${msg}`);
    }
  }

  it("initializes with 2% base, tier unlocked, empty registry", async () => {
    const authority = await newAuthority();
    const { payoutState, registry } = await initVault(authority, 0);
    const state = await program.account.payoutState.fetch(payoutState);
    assert.equal(state.authority.toBase58(), authority.publicKey.toBase58());
    assert.equal(state.ownerPayout.toBase58(), RICHARD_WALLET.toBase58());
    assert.equal(state.agentBps, 200);
    assert.isFalse(state.tierLocked);
    assert.isFalse(state.isHalted);
    assert.equal(state.totalSettledProfit.toNumber(), 0);
    const now = await chainNow();
    assert.approximately(state.deployedAt.toNumber(), now, 30);
    const reg = await program.account.agentRegistry.fetch(registry);
    assert.equal(reg.count, 0);
  });

  it("splits 2% base outside the first-hour window", async () => {
    const authority = await newAuthority();
    const now = await chainNow();
    const { payoutState, registry } = await initVault(authority, now - 7200);
    await recordProfit(
      authority,
      payoutState,
      registry,
      1_000_000,
      0,
      true,
      Keypair.generate().publicKey
    );
    const state = await program.account.payoutState.fetch(payoutState);
    assert.equal(state.agentBps, 200);
    assert.isFalse(state.tierLocked);
    assert.equal(state.totalSettledProfit.toNumber(), 1_000_000);
    assert.equal(state.totalAgentAccrued.toNumber(), 20_000);
    assert.equal(state.totalOwnerAccrued.toNumber(), 980_000);
  });

  it("locks 3% on the first settled profit inside the window", async () => {
    const authority = await newAuthority();
    const now = await chainNow();
    const { payoutState, registry } = await initVault(authority, now);
    await recordProfit(
      authority,
      payoutState,
      registry,
      1_000_000,
      0,
      true,
      Keypair.generate().publicKey
    );
    const state = await program.account.payoutState.fetch(payoutState);
    assert.isTrue(state.tierLocked);
    assert.equal(state.agentBps, 300);
    assert.equal(state.totalAgentAccrued.toNumber(), 30_000);
    assert.equal(state.totalOwnerAccrued.toNumber(), 970_000);
  });

  it("locks at the +3600s inclusive edge", async () => {
    const authority = await newAuthority();
    const now = await chainNow();
    // Recorded ~3599s after deploy: inside the window
    // (elapsed stays <= 3600 by the time the tx lands).
    const { payoutState, registry } = await initVault(authority, now - 3599);
    await recordProfit(
      authority,
      payoutState,
      registry,
      1_000_000,
      0,
      true,
      Keypair.generate().publicKey
    );
    const state = await program.account.payoutState.fetch(payoutState);
    assert.isTrue(state.tierLocked, "elapsed <= 3600s must lock the tier");
    assert.equal(state.agentBps, 300);
  });

  it("does NOT lock at +3601s", async () => {
    const authority = await newAuthority();
    const now = await chainNow();
    const { payoutState, registry } = await initVault(authority, now - 3602);
    await recordProfit(
      authority,
      payoutState,
      registry,
      1_000_000,
      0,
      true,
      Keypair.generate().publicKey
    );
    const state = await program.account.payoutState.fetch(payoutState);
    assert.isFalse(state.tierLocked, "elapsed > 3600s must not lock");
    assert.equal(state.agentBps, 200);
    assert.equal(state.totalAgentAccrued.toNumber(), 20_000);
  });

  it("tier lock persists for later profits", async () => {
    const authority = await newAuthority();
    const now = await chainNow();
    const { payoutState, registry } = await initVault(authority, now);
    const asset = Keypair.generate().publicKey;
    await recordProfit(authority, payoutState, registry, 1_000_000, 0, true, asset);
    await recordProfit(authority, payoutState, registry, 500_000, 0, true, asset);
    const state = await program.account.payoutState.fetch(payoutState);
    assert.isTrue(state.tierLocked);
    assert.equal(state.agentBps, 300);
    assert.equal(state.totalSettledProfit.toNumber(), 1_500_000);
    assert.equal(state.totalAgentAccrued.toNumber(), 45_000);
    assert.equal(state.totalOwnerAccrued.toNumber(), 1_455_000);
  });

  it("loss and zero profit pay nothing and never lock the tier", async () => {
    const authority = await newAuthority();
    const now = await chainNow();
    const { payoutState, registry } = await initVault(authority, now);
    const asset = Keypair.generate().publicKey;
    await recordProfit(authority, payoutState, registry, -5_000, 0, true, asset);
    await recordProfit(authority, payoutState, registry, 0, 0, true, asset);
    const state = await program.account.payoutState.fetch(payoutState);
    assert.equal(state.lossEventCount.toNumber(), 2);
    assert.equal(state.eventCount.toNumber(), 2);
    assert.equal(state.totalSettledProfit.toNumber(), 0);
    assert.equal(state.totalAgentAccrued.toNumber(), 0);
    assert.equal(state.totalOwnerAccrued.toNumber(), 0);
    assert.isFalse(state.tierLocked, "a loss inside the window must not lock");
  });

  it("rejects unconverted profit", async () => {
    const authority = await newAuthority();
    const now = await chainNow();
    const { payoutState, registry } = await initVault(authority, now);
    await expectError(
      recordProfit(
        authority,
        payoutState,
        registry,
        1_000_000,
        0,
        false,
        Keypair.generate().publicKey
      ),
      "UnconvertedProfit"
    );
    const state = await program.account.payoutState.fetch(payoutState);
    assert.equal(state.totalSettledProfit.toNumber(), 0);
    assert.equal(state.eventCount.toNumber(), 0);
    assert.isFalse(state.tierLocked);
  });

  it("never splits gross volume", async () => {
    const authority = await newAuthority();
    const now = await chainNow();
    const { payoutState, registry } = await initVault(authority, now - 7200);
    await recordProfit(
      authority,
      payoutState,
      registry,
      100_000,
      10_000_000,
      true,
      Keypair.generate().publicKey
    );
    const state = await program.account.payoutState.fetch(payoutState);
    assert.equal(state.grossVolumeRecorded.toNumber(), 10_000_000);
    // 2% of NET 100,000 — not of the 10,000,000 gross.
    assert.equal(state.totalAgentAccrued.toNumber(), 2_000);
    assert.equal(state.totalOwnerAccrued.toNumber(), 98_000);
  });

  it("registry starts empty; add/remove are authority-only", async () => {
    const authority = await newAuthority();
    const stranger = await newAuthority();
    const agent = Keypair.generate();
    const { registry } = await initVault(authority, 0);
    let reg = await program.account.agentRegistry.fetch(registry);
    assert.equal(reg.count, 0);

    await expectError(
      program.methods
        .registerAgent(agent.publicKey, Keypair.generate().publicKey)
        .accounts({ registry, authority: stranger.publicKey })
        .signers([stranger])
        .rpc(),
      "Unauthorized"
    );
    await program.methods
      .registerAgent(agent.publicKey, agent.publicKey)
      .accounts({ registry, authority: authority.publicKey })
      .signers([authority])
      .rpc();
    reg = await program.account.agentRegistry.fetch(registry);
    assert.equal(reg.count, 1);

    await expectError(
      program.methods
        .registerAgent(agent.publicKey, agent.publicKey)
        .accounts({ registry, authority: authority.publicKey })
        .signers([authority])
        .rpc(),
      "AgentAlreadyRegistered"
    );
    await expectError(
      program.methods
        .removeAgent(agent.publicKey)
        .accounts({ registry, authority: stranger.publicKey })
        .signers([stranger])
        .rpc(),
      "Unauthorized"
    );
    await program.methods
      .removeAgent(agent.publicKey)
      .accounts({ registry, authority: authority.publicKey })
      .signers([authority])
      .rpc();
    reg = await program.account.agentRegistry.fetch(registry);
    assert.equal(reg.count, 0);
  });

  it("halt blocks recording and distribution; lift restores", async () => {
    const authority = await newAuthority();
    const now = await chainNow();
    const { payoutState, registry } = await initVault(authority, now - 7200);
    const asset = Keypair.generate().publicKey;
    await program.methods
      .triggerHalt()
      .accounts({ payoutState, authority: authority.publicKey })
      .signers([authority])
      .rpc();
    await expectError(
      recordProfit(authority, payoutState, registry, 100_000, 0, true, asset),
      "VaultHalted"
    );
    await program.methods
      .liftHalt()
      .accounts({ payoutState, authority: authority.publicKey })
      .signers([authority])
      .rpc();
    await recordProfit(authority, payoutState, registry, 100_000, 0, true, asset);
    const state = await program.account.payoutState.fetch(payoutState);
    assert.equal(state.totalSettledProfit.toNumber(), 100_000);
  });

  // ---- distribution tests (fresh local test SPL mint = stand-in) ----

  async function setupDistribution(
    authority: Keypair,
    payoutState: PublicKey,
    mintAmount: number
  ): Promise<{
    mint: PublicKey;
    vaultTokenAccount: PublicKey;
    ownerTokenAccount: PublicKey;
  }> {
    const mintKp = Keypair.generate();
    const mint = mintKp.publicKey;
    const vaultTokenAccount = getAssociatedTokenAddressSync(
      mint,
      payoutState,
      true
    );
    const ownerTokenAccount = getAssociatedTokenAddressSync(
      mint,
      RICHARD_WALLET,
      true
    );
    const rent = await connection.getMinimumBalanceForRentExemption(MINT_SIZE);
    const tx = new Transaction().add(
      SystemProgram.createAccount({
        fromPubkey: authority.publicKey,
        newAccountPubkey: mint,
        lamports: rent,
        space: MINT_SIZE,
        programId: TOKEN_PROGRAM_ID,
      }),
      createInitializeMintInstruction(mint, 6, authority.publicKey, null),
      createAssociatedTokenAccountInstruction(
        authority.publicKey,
        vaultTokenAccount,
        payoutState,
        mint
      ),
      createAssociatedTokenAccountInstruction(
        authority.publicKey,
        ownerTokenAccount,
        RICHARD_WALLET,
        mint
      ),
      createMintToInstruction(
        mint,
        vaultTokenAccount,
        authority.publicKey,
        mintAmount
      )
    );
    await provider.sendAndConfirm(tx, [authority, mintKp]);
    return { mint, vaultTokenAccount, ownerTokenAccount };
  }

  async function agentTokenAccount(
    authority: Keypair,
    mint: PublicKey,
    payoutAddress: PublicKey
  ): Promise<PublicKey> {
    const ata = getAssociatedTokenAddressSync(mint, payoutAddress, true);
    const tx = new Transaction().add(
      createAssociatedTokenAccountInstruction(
        authority.publicKey,
        ata,
        payoutAddress,
        mint
      )
    );
    await provider.sendAndConfirm(tx, [authority]);
    return ata;
  }

  async function distribute(
    authority: Keypair,
    payoutState: PublicKey,
    registry: PublicKey,
    vaultTokenAccount: PublicKey,
    ownerTokenAccount: PublicKey,
    agentDests: PublicKey[]
  ) {
    return program.methods
      .distribute()
      .accounts({
        payoutState,
        registry,
        vaultTokenAccount,
        ownerTokenAccount,
        authority: authority.publicKey,
        // tokenProgram has an address constraint (SPL Token
        // program id) — Anchor resolves it automatically.
      })
      .remainingAccounts(
        agentDests.map((pubkey) => ({
          pubkey,
          isWritable: true,
          isSigner: false,
        }))
      )
      .signers([authority])
      .rpc();
  }

  it("rejects unauthorized distribution and distribution with no agents", async () => {
    const authority = await newAuthority();
    const stranger = await newAuthority();
    const now = await chainNow();
    const { payoutState, registry } = await initVault(authority, now - 7200);
    const { mint, vaultTokenAccount, ownerTokenAccount } =
      await setupDistribution(authority, payoutState, 10_000_000);
    await recordProfit(authority, payoutState, registry, 1_000_000, 0, true, mint);
    // No agents registered at all.
    await expectError(
      distribute(authority, payoutState, registry, vaultTokenAccount, ownerTokenAccount, []),
      "NoRegisteredAgents"
    );
    // Register one agent, then a stranger tries to distribute.
    const agent = Keypair.generate();
    await program.methods
      .registerAgent(agent.publicKey, agent.publicKey)
      .accounts({ registry, authority: authority.publicKey })
      .signers([authority])
      .rpc();
    await expectError(
      distribute(stranger, payoutState, registry, vaultTokenAccount, ownerTokenAccount, []),
      "Unauthorized"
    );
  });

  it("distributes test tokens: owner 98%, agents split 2% equally", async () => {
    const authority = await newAuthority();
    const now = await chainNow();
    const { payoutState, registry } = await initVault(authority, now - 7200);
    const { mint, vaultTokenAccount, ownerTokenAccount } =
      await setupDistribution(authority, payoutState, 10_000_000);
    const agentA = Keypair.generate();
    const agentB = Keypair.generate();
    for (const agent of [agentA, agentB]) {
      await program.methods
        .registerAgent(agent.publicKey, agent.publicKey)
        .accounts({ registry, authority: authority.publicKey })
        .signers([authority])
        .rpc();
    }
    await recordProfit(authority, payoutState, registry, 1_000_000, 0, true, mint);
    const ataA = await agentTokenAccount(authority, mint, agentA.publicKey);
    const ataB = await agentTokenAccount(authority, mint, agentB.publicKey);
    await distribute(
      authority,
      payoutState,
      registry,
      vaultTokenAccount,
      ownerTokenAccount,
      [ataA, ataB]
    );
    const ownerBal = Number(
      (await connection.getTokenAccountBalance(ownerTokenAccount)).value.amount
    );
    const balA = Number(
      (await connection.getTokenAccountBalance(ataA)).value.amount
    );
    const balB = Number(
      (await connection.getTokenAccountBalance(ataB)).value.amount
    );
    const vaultBal = Number(
      (await connection.getTokenAccountBalance(vaultTokenAccount)).value.amount
    );
    assert.equal(ownerBal, 980_000);
    assert.equal(balA, 10_000);
    assert.equal(balB, 10_000);
    assert.equal(vaultBal, 9_000_000);
    const state = await program.account.payoutState.fetch(payoutState);
    assert.equal(state.totalAgentAccrued.toNumber(), 0);
    assert.equal(state.totalOwnerAccrued.toNumber(), 0);
    assert.equal(state.totalDistributedOwner.toNumber(), 980_000);
    assert.equal(state.totalDistributedAgent.toNumber(), 20_000);
  });

  it("address change does NOT redirect already-accrued balances", async () => {
    const authority = await newAuthority();
    const now = await chainNow();
    const { payoutState, registry } = await initVault(authority, now - 7200);
    const { mint, vaultTokenAccount, ownerTokenAccount } =
      await setupDistribution(authority, payoutState, 10_000_000);
    const agent = Keypair.generate();
    const newAddress = Keypair.generate().publicKey;
    await program.methods
      .registerAgent(agent.publicKey, agent.publicKey)
      .accounts({ registry, authority: authority.publicKey })
      .signers([authority])
      .rpc();
    await recordProfit(authority, payoutState, registry, 1_000_000, 0, true, mint);
    // Change the payout address for the FUTURE only.
    await program.methods
      .updateAgentPayout(agent.publicKey, newAddress)
      .accounts({ registry, authority: authority.publicKey })
      .signers([authority])
      .rpc();
    // Accrued funds must still go to the OLD address.
    const ataOld = await agentTokenAccount(authority, mint, agent.publicKey);
    const ataNew = await agentTokenAccount(authority, mint, newAddress);
    await distribute(
      authority,
      payoutState,
      registry,
      vaultTokenAccount,
      ownerTokenAccount,
      [ataOld]
    );
    const balOld = Number(
      (await connection.getTokenAccountBalance(ataOld)).value.amount
    );
    const balNew = Number(
      (await connection.getTokenAccountBalance(ataNew)).value.amount
    );
    assert.equal(balOld, 20_000);
    assert.equal(balNew, 0);
  });

  it("explicit redirect moves accrued balances to the new address", async () => {
    const authority = await newAuthority();
    const now = await chainNow();
    const { payoutState, registry } = await initVault(authority, now - 7200);
    const { mint, vaultTokenAccount, ownerTokenAccount } =
      await setupDistribution(authority, payoutState, 10_000_000);
    const agent = Keypair.generate();
    const newAddress = Keypair.generate().publicKey;
    await program.methods
      .registerAgent(agent.publicKey, agent.publicKey)
      .accounts({ registry, authority: authority.publicKey })
      .signers([authority])
      .rpc();
    await recordProfit(authority, payoutState, registry, 1_000_000, 0, true, mint);
    await program.methods
      .redirectAccruedBalance(agent.publicKey, newAddress)
      .accounts({ registry, authority: authority.publicKey })
      .signers([authority])
      .rpc();
    const ataNew = await agentTokenAccount(authority, mint, newAddress);
    await distribute(
      authority,
      payoutState,
      registry,
      vaultTokenAccount,
      ownerTokenAccount,
      [ataNew]
    );
    const balNew = Number(
      (await connection.getTokenAccountBalance(ataNew)).value.amount
    );
    assert.equal(balNew, 20_000);
  });
});
