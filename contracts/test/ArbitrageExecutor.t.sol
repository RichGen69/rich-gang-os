// SPDX-License-Identifier: MIT
pragma solidity 0.8.24;

import {TestBase} from "./TestBase.sol";
import {ArbitrageExecutor} from "../contracts/ArbitrageExecutor.sol";
import {LocalTestAdapter} from "../contracts/LocalTestAdapter.sol";
import {TestERC20} from "../contracts/TestERC20.sol";

contract ArbitrageExecutorTest is TestBase {
    uint256 internal constant U = 10 ** 6;

    address internal agent = address(0x2001);
    address internal guardian = address(0x2002);
    address internal stranger = address(0x2003);
    address internal venue = address(0x3001); // venue id (owner-chosen label)

    TestERC20 internal tokenIn;
    TestERC20 internal tokenOut;
    ArbitrageExecutor internal exec;
    LocalTestAdapter internal adapter;

    function setUp() public {
        tokenIn = new TestERC20("Test USD In", "TIN", 6);
        tokenOut = new TestERC20("Test USD Out", "TOUT", 6);
        exec = new ArbitrageExecutor(agent, guardian);
        adapter = new LocalTestAdapter();
        tokenIn.mint(address(exec), 100_000 * U);
        tokenOut.mint(address(adapter), 100_000 * U);
    }

    /// Run a full proposal on `target` as the owner (propose -> approve -> execute).
    function _runProposalOn(ArbitrageExecutor target, ArbitrageExecutor.ProposalKind kind, bytes memory payload)
        internal
        returns (uint256 id)
    {
        id = target.propose(kind, payload);
        target.approveProposal(id);
        target.executeProposal(id);
    }

    /// Run a full proposal on the main executor as the owner.
    function _runProposal(ArbitrageExecutor.ProposalKind kind, bytes memory payload)
        internal
        returns (uint256 id)
    {
        return _runProposalOn(exec, kind, payload);
    }

    function _configure() internal {
        // Admin config now travels the proposal path (fix 2026-11-14):
        // allowlist both tokens, then configure the venue adapter.
        _runProposal(
            ArbitrageExecutor.ProposalKind.TokenAllowlist, abi.encode(address(tokenIn), true)
        );
        _runProposal(
            ArbitrageExecutor.ProposalKind.TokenAllowlist, abi.encode(address(tokenOut), true)
        );
        _runProposal(
            ArbitrageExecutor.ProposalKind.VenueAdapter, abi.encode(venue, address(adapter))
        );
    }

    // ------------------------------------------------- default-state refusal
    function testDefaultStateRefusesEverything() public {
        // Nothing allowlisted, no adapter: the FIRST failing gate wins.
        (bool ok, bytes32 reason) = exec.preflight(address(tokenIn), address(tokenOut), venue, 100 * U);
        assertFalse(ok, "preflight must fail in default state");
        assertEq(reason, bytes32("TOKEN_IN_NOT_ALLOWED"), "token gate fires first");

        _runProposal(
            ArbitrageExecutor.ProposalKind.TokenAllowlist, abi.encode(address(tokenIn), true)
        );
        _runProposal(
            ArbitrageExecutor.ProposalKind.TokenAllowlist, abi.encode(address(tokenOut), true)
        );
        (ok, reason) = exec.preflight(address(tokenIn), address(tokenOut), venue, 100 * U);
        assertFalse(ok, "preflight must still fail with no adapter");
        assertEq(reason, bytes32("NO_ADAPTER_CONFIGURED"), "no adapter = refused");

        vm.prank(agent);
        vm.expectRevert(ArbitrageExecutor.NoAdapterConfigured.selector);
        exec.executeTrade(address(tokenIn), address(tokenOut), venue, 100 * U, 0);
    }

    function testStrangerCannotExecute() public {
        _configure();
        vm.prank(stranger);
        vm.expectRevert(ArbitrageExecutor.NotAuthorized.selector);
        exec.executeTrade(address(tokenIn), address(tokenOut), venue, 100 * U, 0);
    }

    // ------------------------------------------------------- local execution
    function testLocalTradeThroughTestAdapter() public {
        _configure();
        adapter.setRate(2, 1); // 1 in -> 2 out, fixture rate
        (bool ok, bytes32 reason) = exec.preflight(address(tokenIn), address(tokenOut), venue, 100 * U);
        assertTrue(ok, "preflight passes once configured");
        assertEq(reason, bytes32("OK"), "reason OK");

        uint256 inBefore = tokenIn.balanceOf(address(exec));
        uint256 outBefore = tokenOut.balanceOf(address(exec));
        vm.prank(agent);
        uint256 out = exec.executeTrade(address(tokenIn), address(tokenOut), venue, 100 * U, 200 * U);
        assertEq(out, 200 * U, "amountOut at fixture rate");
        assertEq(tokenIn.balanceOf(address(exec)), inBefore - 100 * U, "tokenIn spent");
        assertEq(tokenOut.balanceOf(address(exec)), outBefore + 200 * U, "tokenOut received");
        assertEq(exec.totalTrades(), 1, "trade counted");
        assertEq(exec.tradedInLast24h(), 100 * U, "daily window recorded the trade");
    }

    function testSlippageRevertsAndRollsBack() public {
        _configure();
        adapter.setRate(1, 2); // 100 in -> 50 out
        uint256 inBefore = tokenIn.balanceOf(address(exec));
        vm.prank(agent);
        vm.expectRevert(ArbitrageExecutor.SlippageExceeded.selector);
        exec.executeTrade(address(tokenIn), address(tokenOut), venue, 100 * U, 51 * U);
        assertEq(tokenIn.balanceOf(address(exec)), inBefore, "rollback: nothing moved");
        assertEq(exec.totalTrades(), 0, "rollback: trade not counted");
    }

    function testAdapterFailureReverts() public {
        _configure();
        adapter.setFailMode(true);
        vm.prank(agent);
        vm.expectRevert(ArbitrageExecutor.AdapterFailed.selector);
        exec.executeTrade(address(tokenIn), address(tokenOut), venue, 100 * U, 0);
    }

    function testRemovingAdapterRefusesAgain() public {
        _configure();
        // Adapter removal is itself a proposal-gated admin action.
        _runProposal(
            ArbitrageExecutor.ProposalKind.VenueAdapter, abi.encode(venue, address(0))
        );
        (bool ok, bytes32 reason) = exec.preflight(address(tokenIn), address(tokenOut), venue, 100 * U);
        assertFalse(ok, "removing the adapter un-configures the venue");
        assertEq(reason, bytes32("NO_ADAPTER_CONFIGURED"), "refused again");
    }

    // ------------------------------------------------------------------ caps
    function testPerTradeCap() public {
        _configure();
        uint256 tooBig = exec.MAX_SINGLE_TRADE() + 1;
        (bool ok, bytes32 reason) = exec.preflight(address(tokenIn), address(tokenOut), venue, tooBig);
        assertFalse(ok, "over single cap refused");
        assertEq(reason, bytes32("EXCEEDS_SINGLE_CAP"), "single cap reason");
        vm.prank(agent);
        vm.expectRevert(ArbitrageExecutor.ExceedsSingleCap.selector);
        exec.executeTrade(address(tokenIn), address(tokenOut), venue, tooBig, 0);
    }

    function testDailyCapAndWindowRollOff() public {
        _configure();
        _runProposal(
            ArbitrageExecutor.ProposalKind.CapChange, abi.encode(exec.DAILY_CAP_HARD_MIN())
        ); // 1000 units-of-U
        adapter.setRate(1, 1);
        vm.prank(agent);
        exec.executeTrade(address(tokenIn), address(tokenOut), venue, 600 * U, 0);
        vm.prank(agent);
        vm.expectRevert(ArbitrageExecutor.ExceedsDailyCap.selector);
        exec.executeTrade(address(tokenIn), address(tokenOut), venue, 500 * U, 0);

        vm.warp(block.timestamp + 24 hours + 1);
        vm.prank(agent);
        exec.executeTrade(address(tokenIn), address(tokenOut), venue, 500 * U, 0);
        assertEq(exec.totalTrades(), 2, "trade allowed after window rolls off");
    }

    function testDailyCapBoundsEnforced() public {
        // Bounds are enforced at proposal time: an out-of-bounds cap can
        // never even become an approvable proposal (was: direct
        // setDailyTradeCap reverted; the bound now binds at propose).
        uint256 belowMin = exec.DAILY_CAP_HARD_MIN() - 1;
        uint256 aboveMax = exec.DAILY_CAP_HARD_MAX() + 1;
        vm.expectRevert(ArbitrageExecutor.DailyCapOutOfBounds.selector);
        exec.propose(ArbitrageExecutor.ProposalKind.CapChange, abi.encode(belowMin));
        vm.expectRevert(ArbitrageExecutor.DailyCapOutOfBounds.selector);
        exec.propose(ArbitrageExecutor.ProposalKind.CapChange, abi.encode(aboveMax));
        assertEq(exec.dailyTradeCap(), exec.DAILY_CAP_DEFAULT(), "default cap unchanged");
        assertEq(exec.proposalCount(), 0, "no proposal created for out-of-bounds cap");
    }

    function testInsufficientBalanceRefused() public {
        // A fresh executor with a tiny balance, fully configured otherwise:
        // the balance gate is the one that must fire.
        ArbitrageExecutor small = new ArbitrageExecutor(agent, guardian);
        tokenIn.mint(address(small), 10 * U);
        _runProposalOn(
            small, ArbitrageExecutor.ProposalKind.TokenAllowlist, abi.encode(address(tokenIn), true)
        );
        _runProposalOn(
            small, ArbitrageExecutor.ProposalKind.TokenAllowlist, abi.encode(address(tokenOut), true)
        );
        _runProposalOn(
            small, ArbitrageExecutor.ProposalKind.VenueAdapter, abi.encode(venue, address(adapter))
        );
        (bool ok2, bytes32 reason2) = small.preflight(address(tokenIn), address(tokenOut), venue, 100 * U);
        assertFalse(ok2, "small balance refused");
        assertEq(reason2, bytes32("INSUFFICIENT_BALANCE"), "balance reason");
    }

    // -------------------------------------------------------------- halt/pause
    function testHaltLatchSurvivesUnpause() public {
        _configure();
        adapter.setRate(1, 1);
        vm.prank(guardian);
        exec.emergencyHalt(keccak256("test-halt"));

        vm.prank(agent);
        vm.expectRevert(ArbitrageExecutor.IsHalted.selector);
        exec.executeTrade(address(tokenIn), address(tokenOut), venue, 100 * U, 0);

        // Unpause now requires an approved proposal; it clears only the
        // operational pause, never the halt latch.
        _runProposal(ArbitrageExecutor.ProposalKind.Unpause, new bytes(0));
        (bool ok, bytes32 reason) = exec.preflight(address(tokenIn), address(tokenOut), venue, 100 * U);
        assertFalse(ok, "still halted after unpause");
        assertEq(reason, bytes32("HALTED"), "halt latch reported");

        (bytes32 chain, uint256 events, , , , , uint256 halts, bytes32 lastReason, uint256 lastAt) =
            exec.auditState();
        assertEq(halts, 1, "one halt recorded");
        assertEq(lastReason, keccak256("test-halt"), "halt reason preserved");
        assertTrue(lastAt > 0, "halt time preserved");
        assertTrue(events > 0 && chain != bytes32(0), "audit chain live");

        _runProposal(ArbitrageExecutor.ProposalKind.ClearHalt, new bytes(0));
        // History still preserved after clearing the latch.
        (, , , , , , uint256 haltsAfter, bytes32 reasonAfter, ) = exec.auditState();
        assertEq(haltsAfter, 1, "clearing does not erase history");
        assertEq(reasonAfter, keccak256("test-halt"), "reason survives clearHalt");

        vm.prank(agent);
        exec.executeTrade(address(tokenIn), address(tokenOut), venue, 100 * U, 0);
        assertEq(exec.totalTrades(), 1, "trading resumes after clearHalt");
    }

    function testPauseBlocksAndUnpauseReleases() public {
        _configure();
        exec.pause(); // pause() stays a direct owner call, as in the vault
        (bool ok, bytes32 reason) = exec.preflight(address(tokenIn), address(tokenOut), venue, 100 * U);
        assertFalse(ok, "paused refused");
        assertEq(reason, bytes32("PAUSED"), "pause reason");
        // ...but lifting it requires an approved Unpause proposal.
        _runProposal(ArbitrageExecutor.ProposalKind.Unpause, new bytes(0));
        (ok, ) = exec.preflight(address(tokenIn), address(tokenOut), venue, 100 * U);
        assertTrue(ok, "unpaused passes preflight");
    }

    function testHaltByStrangerReverts() public {
        vm.prank(stranger);
        vm.expectRevert(ArbitrageExecutor.NotAuthorized.selector);
        exec.emergencyHalt(keccak256("nope"));
    }

    // ------------------------------------------------------------------ admin
    function testAdminGuards() public {
        // Strangers cannot propose, approve, reject, or pause; the agent
        // can propose but can NEVER approve (owner-only approval).
        vm.prank(stranger);
        vm.expectRevert(ArbitrageExecutor.NotAuthorized.selector);
        exec.propose(ArbitrageExecutor.ProposalKind.CapChange, abi.encode(2000 * U));
        vm.prank(stranger);
        vm.expectRevert(ArbitrageExecutor.NotAuthorized.selector);
        exec.approveProposal(0);
        vm.prank(stranger);
        vm.expectRevert(ArbitrageExecutor.NotAuthorized.selector);
        exec.rejectProposal(0);
        vm.prank(stranger);
        vm.expectRevert(ArbitrageExecutor.NotAuthorized.selector);
        exec.pause();

        vm.prank(agent);
        uint256 id = exec.propose(
            ArbitrageExecutor.ProposalKind.KeyRotation, abi.encode(stranger)
        );
        vm.prank(agent);
        vm.expectRevert(ArbitrageExecutor.NotAuthorized.selector);
        exec.approveProposal(id);

        // A stranger cannot execute even after the owner approves.
        exec.approveProposal(id);
        vm.prank(stranger);
        vm.expectRevert(ArbitrageExecutor.NotAuthorized.selector);
        exec.executeProposal(id);
        assertEq(exec.agentKey(), agent, "unexecuted rotation changed nothing");
    }

    // ------------------------------------- FIX: boundary-tested preflight
    // The vault's fixed policies mirrored here are only worth anything if
    // the boundaries are exact: at-cap passes, one unit over refuses.
    function testTradeExactlyAtSingleCapPasses() public {
        _configure();
        adapter.setRate(1, 1);
        uint256 cap = exec.MAX_SINGLE_TRADE();
        (bool ok, ) = exec.preflight(address(tokenIn), address(tokenOut), venue, cap);
        assertTrue(ok, "trade exactly at the single cap passes preflight");
        vm.prank(agent);
        exec.executeTrade(address(tokenIn), address(tokenOut), venue, cap, 0);
        assertEq(exec.totalTrades(), 1, "at-cap trade executed");
    }

    function testDailyCapExactBoundary() public {
        _configure();
        adapter.setRate(1, 1);
        _runProposal(
            ArbitrageExecutor.ProposalKind.CapChange, abi.encode(exec.DAILY_CAP_HARD_MIN())
        ); // exactly 1000 * U
        vm.prank(agent);
        exec.executeTrade(address(tokenIn), address(tokenOut), venue, 600 * U, 0);
        vm.prank(agent);
        exec.executeTrade(address(tokenIn), address(tokenOut), venue, 400 * U, 0);
        // Window total is now EXACTLY at the cap: one more raw unit refuses.
        (bool ok, bytes32 reason) = exec.preflight(address(tokenIn), address(tokenOut), venue, 1);
        assertFalse(ok, "one unit over the daily cap refused");
        assertEq(reason, bytes32("EXCEEDS_DAILY_CAP"), "daily-cap boundary reason");
        vm.prank(agent);
        vm.expectRevert(ArbitrageExecutor.ExceedsDailyCap.selector);
        exec.executeTrade(address(tokenIn), address(tokenOut), venue, 1, 0);
    }

    function testHaltHistoryAppendOnlyAcrossTwoHalts() public {
        _configure();
        vm.prank(guardian);
        exec.emergencyHalt(keccak256("first"));
        _runProposal(ArbitrageExecutor.ProposalKind.ClearHalt, new bytes(0));
        vm.prank(agent);
        exec.emergencyHalt(keccak256("second"));

        (, , , , , , uint256 halts, bytes32 lastReason, ) = exec.auditState();
        assertEq(halts, 2, "both halts recorded");
        assertEq(lastReason, keccak256("second"), "last halt is the second");

        (address by0, bytes32 reason0, ) = exec.haltRecords(0);
        assertEq(by0, guardian, "first halt record: by guardian");
        assertEq(reason0, keccak256("first"), "first halt record NOT overwritten");
        (address by1, bytes32 reason1, ) = exec.haltRecords(1);
        assertEq(by1, agent, "second halt record: by agent");
        assertEq(reason1, keccak256("second"), "second halt record stored");
    }

    function testAgentKeyRotation() public {
        _configure();
        adapter.setRate(1, 1);
        address newAgent = address(0x2009);
        // Key rotation now travels the proposal path.
        _runProposal(
            ArbitrageExecutor.ProposalKind.KeyRotation, abi.encode(newAgent)
        );
        vm.prank(agent);
        vm.expectRevert(ArbitrageExecutor.NotAuthorized.selector);
        exec.executeTrade(address(tokenIn), address(tokenOut), venue, 100 * U, 0);
        vm.prank(newAgent);
        exec.executeTrade(address(tokenIn), address(tokenOut), venue, 100 * U, 0);
        assertEq(exec.totalTrades(), 1, "new key can trade");
    }

    // Audit-readiness fix 2026-10-30: no residual adapter allowance may
    // survive a trade, and the next trade must still work (re-approval
    // from zero, which USDT-style tokens require).
    function testAllowanceResetAfterTrade() public {
        _configure();
        adapter.setRate(1, 1);
        vm.prank(agent);
        exec.executeTrade(address(tokenIn), address(tokenOut), venue, 100 * U, 0);
        assertEq(
            tokenIn.allowance(address(exec), address(adapter)),
            0,
            "adapter allowance must be zero after the trade"
        );
        vm.prank(agent);
        exec.executeTrade(address(tokenIn), address(tokenOut), venue, 100 * U, 0);
        assertEq(exec.totalTrades(), 2, "second trade re-approves from zero");
        assertEq(
            tokenIn.allowance(address(exec), address(adapter)),
            0,
            "adapter allowance must be zero after the second trade too"
        );
    }

    // --------------------------- FIX 2026-11-14 (i): proposal-gated admin
    // The direct owner-only admin entry points were removed. A low-level
    // call to any removed selector must fail (the contract has no
    // fallback, so the call reverts). pause() is deliberately NOT in
    // this list: it stays a direct owner call, as in the vault.
    function testProposalGating_removedDirectAdminSelectorsRevert() public {
        (bool okToken,) = address(exec).call(
            abi.encodeWithSignature("setTokenAllowed(address,bool)", address(tokenIn), true)
        );
        assertFalse(okToken, "direct setTokenAllowed must revert (removed)");
        (bool okVenue,) = address(exec).call(
            abi.encodeWithSignature("setVenueAdapter(address,address)", venue, address(adapter))
        );
        assertFalse(okVenue, "direct setVenueAdapter must revert (removed)");
        (bool okCap,) = address(exec).call(
            abi.encodeWithSignature("setDailyTradeCap(uint256)", 2000 * U)
        );
        assertFalse(okCap, "direct setDailyTradeCap must revert (removed)");
        (bool okKey,) = address(exec).call(
            abi.encodeWithSignature("updateAgentKey(address)", address(0x2009))
        );
        assertFalse(okKey, "direct updateAgentKey must revert (removed)");
        (bool okGuardian,) = address(exec).call(
            abi.encodeWithSignature("setGuardian(address)", address(0x2010))
        );
        assertFalse(okGuardian, "direct setGuardian must revert (removed)");
        (bool okUnpause,) = address(exec).call(abi.encodeWithSignature("unpause()"));
        assertFalse(okUnpause, "direct unpause must revert (removed)");
        (bool okClear,) = address(exec).call(abi.encodeWithSignature("clearHalt()"));
        assertFalse(okClear, "direct clearHalt must revert (removed)");

        // None of the rejected calls changed anything.
        assertFalse(exec.tokenAllowed(address(tokenIn)), "allowlist unchanged");
        assertEq(exec.dailyTradeCap(), exec.DAILY_CAP_DEFAULT(), "cap unchanged");
        assertEq(exec.agentKey(), agent, "agent key unchanged");
        assertEq(exec.guardian(), guardian, "guardian unchanged");
        assertEq(exec.proposalCount(), 0, "no proposals created by rejected calls");
    }

    // Propose -> owner approves -> execute -> effect applied, exactly
    // once; executing before approval reverts.
    function testProposalTokenAllowlistLifecycleAndSingleUse() public {
        uint256 id = exec.propose(
            ArbitrageExecutor.ProposalKind.TokenAllowlist, abi.encode(address(tokenIn), true)
        );

        // Blocked while pending — even for the proposer (owner here).
        vm.expectRevert(ArbitrageExecutor.ProposalNotApproved.selector);
        exec.executeProposal(id);

        exec.approveProposal(id);
        exec.executeProposal(id);
        assertTrue(exec.tokenAllowed(address(tokenIn)), "allowlist applied via proposal");

        // Single-use: consumed, forever.
        vm.expectRevert(ArbitrageExecutor.ProposalAlreadyExecuted.selector);
        exec.executeProposal(id);
    }

    // Cap change, key rotation (agent-proposed, owner-approved, agent-
    // executed), and guardian change all travel the same proposal path.
    function testProposalCapChangeKeyRotationGuardianChangeViaProposals() public {
        _runProposal(
            ArbitrageExecutor.ProposalKind.CapChange, abi.encode(2000 * U)
        );
        assertEq(exec.dailyTradeCap(), 2000 * U, "cap set via proposal");

        address newAgent = address(0x2009);
        vm.prank(agent);
        uint256 id = exec.propose(
            ArbitrageExecutor.ProposalKind.KeyRotation, abi.encode(newAgent)
        );
        exec.approveProposal(id);
        vm.prank(agent);
        exec.executeProposal(id);
        assertEq(exec.agentKey(), newAgent, "key rotated via proposal");

        address newGuardian = address(0x2010);
        _runProposal(
            ArbitrageExecutor.ProposalKind.GuardianChange, abi.encode(newGuardian)
        );
        assertEq(exec.guardian(), newGuardian, "guardian set via proposal");
    }

    // The agent key can NEVER approve a proposal — not even its own.
    function testProposalAgentCannotApprove() public {
        vm.prank(agent);
        uint256 id = exec.propose(
            ArbitrageExecutor.ProposalKind.CapChange, abi.encode(2000 * U)
        );
        vm.prank(agent);
        vm.expectRevert(ArbitrageExecutor.NotAuthorized.selector);
        exec.approveProposal(id);

        // Owner approval + proposer execution still works.
        exec.approveProposal(id);
        vm.prank(agent);
        exec.executeProposal(id);
        assertEq(exec.dailyTradeCap(), 2000 * U, "approved cap applied");
    }

    function testProposalRejectionIsFinal() public {
        uint256 id = exec.propose(
            ArbitrageExecutor.ProposalKind.KeyRotation, abi.encode(address(0x2009))
        );
        exec.rejectProposal(id);
        vm.expectRevert(ArbitrageExecutor.ProposalFinal.selector);
        exec.approveProposal(id);
        vm.expectRevert(ArbitrageExecutor.ProposalWasRejected.selector);
        exec.executeProposal(id);
        assertEq(exec.agentKey(), agent, "rejected rotation never applied");
    }

    function testProposalExpiryDeniesApprovalAndExecution() public {
        uint256 id = exec.propose(
            ArbitrageExecutor.ProposalKind.CapChange, abi.encode(2000 * U)
        );
        vm.roll(block.number + 7201); // past PROPOSAL_TTL_BLOCKS
        vm.expectRevert(ArbitrageExecutor.ProposalExpired.selector);
        exec.approveProposal(id);

        uint256 id2 = exec.propose(
            ArbitrageExecutor.ProposalKind.CapChange, abi.encode(2000 * U)
        );
        exec.approveProposal(id2);
        vm.roll(block.number + 7201);
        vm.expectRevert(ArbitrageExecutor.ProposalExpired.selector);
        exec.executeProposal(id2);
        assertEq(exec.dailyTradeCap(), exec.DAILY_CAP_DEFAULT(), "expired approvals change nothing");
    }

    // Approval binds to the exact hashed parameters: approving one cap
    // cannot execute a different proposed cap.
    function testProposalParamBinding() public {
        uint256 a = exec.propose(
            ArbitrageExecutor.ProposalKind.CapChange, abi.encode(2000 * U)
        );
        uint256 b = exec.propose(
            ArbitrageExecutor.ProposalKind.CapChange, abi.encode(3000 * U)
        );
        (, , bytes32 hashA, , , , , ) = exec.proposalState(a);
        (, , bytes32 hashB, , , , , ) = exec.proposalState(b);
        assertNe(hashA, hashB, "distinct params hash distinctly");

        exec.approveProposal(a);
        exec.executeProposal(a);
        assertEq(exec.dailyTradeCap(), 2000 * U, "exactly the approved params executed");
        vm.expectRevert(ArbitrageExecutor.ProposalNotApproved.selector);
        exec.executeProposal(b);
    }

    // Halting stays immediate; LIFTING waits for an approved proposal.
    function testProposalHaltLiftRequiresApproval() public {
        _configure();
        adapter.setRate(1, 1);
        uint256 proposalsBeforeHalt = exec.proposalCount();
        vm.prank(agent);
        exec.emergencyHalt(keccak256("stop-now")); // halting is immediate...
        assertTrue(exec.halted(), "halt latched immediately, no approval needed");
        assertEq(exec.proposalCount(), proposalsBeforeHalt, "no proposal needed to halt");

        uint256 u = exec.propose(ArbitrageExecutor.ProposalKind.Unpause, new bytes(0));
        vm.expectRevert(ArbitrageExecutor.ProposalNotApproved.selector);
        exec.executeProposal(u); // ...but LIFTING it waits for the human.
        exec.approveProposal(u);
        exec.executeProposal(u);
        assertFalse(exec.paused(), "pause cleared by approved Unpause");
        assertTrue(exec.halted(), "halt latch survives unpause");

        uint256 c = exec.propose(ArbitrageExecutor.ProposalKind.ClearHalt, new bytes(0));
        vm.expectRevert(ArbitrageExecutor.ProposalNotApproved.selector);
        exec.executeProposal(c);
        exec.approveProposal(c);
        exec.executeProposal(c);
        assertFalse(exec.halted(), "halt lifted after approval + execution");
        assertEq(exec.haltCount(), 1, "halt history preserved through the lift");

        vm.prank(agent);
        exec.executeTrade(address(tokenIn), address(tokenOut), venue, 100 * U, 0);
        assertEq(exec.totalTrades(), 1, "trading resumes after approved lift");
    }

    // pause() stays immediate (vault keeps it immediate too): a direct
    // owner pause applies with zero proposals on record.
    function testPauseStaysImmediateNoProposalNeeded() public {
        exec.pause();
        assertTrue(exec.paused(), "pause applied immediately");
        assertEq(exec.proposalCount(), 0, "no proposals were needed to pause");
    }

    // -------------------------- FIX 2026-11-14 (ii): window pruning
    // Observable: tradeWindowEntry(0) reads (0, 0) after pruning (the
    // slot was freed) and tradeWindowStats() shows head advanced / live 0,
    // while tradedInLast24h() and totalTrades are unchanged by the prune.
    function testPruneTradeWindowFreesExpiredEntriesAfterWarpAndExplicitPrune() public {
        _configure();
        adapter.setRate(1, 1);
        vm.prank(agent);
        exec.executeTrade(address(tokenIn), address(tokenOut), venue, 100 * U, 0);
        vm.prank(agent);
        exec.executeTrade(address(tokenIn), address(tokenOut), venue, 100 * U, 0);
        assertEq(exec.tradedInLast24h(), 200 * U, "window total before warp");
        (uint256 stored, uint256 head, uint256 live) = exec.tradeWindowStats();
        assertEq(stored, 2, "stored entries before prune");
        assertEq(head, 0, "head before prune");
        assertEq(live, 2, "live entries before prune");

        vm.warp(block.timestamp + 24 hours + 1);
        assertEq(exec.tradedInLast24h(), 0, "window rolled off logically");

        // Explicit prune frees the slots.
        exec.pruneTradeWindow();
        (uint256 t0, uint256 a0) = exec.tradeWindowEntry(0);
        assertEq(t0, 0, "pruned trade time slot freed (reads 0)");
        assertEq(a0, 0, "pruned trade amount slot freed (reads 0)");
        (stored, head, live) = exec.tradeWindowStats();
        assertEq(stored, 2, "stored length unchanged (array never shortens)");
        assertEq(head, 2, "head advanced past pruned entries");
        assertEq(live, 0, "no live entries remain");

        // Cap accounting unchanged by pruning: full cap room, new trade works.
        vm.prank(agent);
        exec.executeTrade(address(tokenIn), address(tokenOut), venue, 100 * U, 0);
        assertEq(exec.tradedInLast24h(), 100 * U, "only the new trade counts after prune");
        assertEq(exec.totalTrades(), 3, "lifetime trade count unaffected by prune");
    }

    // Same observable, but the prune happens automatically inside the
    // next trade (_recordTrade) with no explicit prune call.
    function testPruneOnTradeFreesExpiredEntriesWithoutExplicitPrune() public {
        _configure();
        adapter.setRate(1, 1);
        vm.prank(agent);
        exec.executeTrade(address(tokenIn), address(tokenOut), venue, 100 * U, 0);
        vm.warp(block.timestamp + 24 hours + 1);
        assertEq(exec.tradedInLast24h(), 0, "old trade aged out");

        vm.prank(agent);
        exec.executeTrade(address(tokenIn), address(tokenOut), venue, 100 * U, 0);
        (uint256 t0, uint256 a0) = exec.tradeWindowEntry(0);
        assertEq(t0, 0, "auto-pruned trade time slot freed (reads 0)");
        assertEq(a0, 0, "auto-pruned trade amount slot freed (reads 0)");
        assertEq(exec.tradedInLast24h(), 100 * U, "only the new trade counts");
    }
}
