// SPDX-License-Identifier: MIT
pragma solidity 0.8.24;

import {DannyAISweepVault} from "../contracts/DannyAISweepVault.sol";
import {MockERC20} from "../contracts/MockERC20.sol";

/// Minimal cheatcode interface — avoids an external forge-std dependency.
interface Vm {
    function warp(uint256 newTimestamp) external;
    function roll(uint256 newHeight) external;
    function prank(address msgSender) external;
    function expectRevert(bytes4 revertData) external;
    function expectRevert() external;
}

/// Tiny assertion base (reverts with a label on failure = test failure).
abstract contract TestBase {
    Vm internal constant vm = Vm(0x7109709ECfa91a80626fF3989D68f67F5b1DD12D);

    function assertTrue(bool c, string memory m) internal pure {
        if (!c) revert(m);
    }
    function assertFalse(bool c, string memory m) internal pure {
        if (c) revert(m);
    }
    function assertEq(uint256 a, uint256 b, string memory m) internal pure {
        if (a != b) revert(m);
    }
    function assertEq(address a, address b, string memory m) internal pure {
        if (a != b) revert(m);
    }
    function assertEq(bytes32 a, bytes32 b, string memory m) internal pure {
        if (a != b) revert(m);
    }
    function assertNe(bytes32 a, bytes32 b, string memory m) internal pure {
        if (a == b) revert(m);
    }
}

contract DannyAISweepVaultTest is TestBase {
    uint256 internal constant USDC = 10 ** 6;
    uint256 internal constant T0 = 1_700_000_000;

    address internal constant AGENT = address(0xA11CE);
    address internal constant AGENT2 = address(0xB0B);
    address internal constant GUARDIAN = address(0x600D);
    address internal constant STRANGER = address(0xBAD);
    address internal constant RECIPIENT = address(0xCAFE);
    address internal constant RESCUE_TO = address(0xD00D);

    MockERC20 internal usdc;
    DannyAISweepVault internal vault; // owner = this contract, guardian unset

    function setUp() public {
        vm.warp(T0);
        usdc = new MockERC20("Mock USD Coin", "mUSDC", 6);
        vault = new DannyAISweepVault(address(usdc), AGENT, address(0));
    }

    function _fund(uint256 amount) internal {
        usdc.mint(address(vault), amount);
    }

    function _deployWithGuardian() internal returns (DannyAISweepVault v) {
        v = new DannyAISweepVault(address(usdc), AGENT, GUARDIAN);
    }

    /// Run a full proposal as the owner (propose -> approve -> execute).
    function _runProposal(DannyAISweepVault.ProposalKind kind, bytes memory payload)
        internal
        returns (uint256 id)
    {
        id = vault.propose(kind, payload);
        vault.approveProposal(id);
        vault.executeProposal(id);
    }

    // ------------------------------------------------------------- sweeping
    function testSweepBelowThresholdReverts() public {
        _fund(499 * USDC);
        assertEq(vault.sweepable(), 0, "nothing sweepable below threshold");
        vm.expectRevert(DannyAISweepVault.BelowThreshold.selector);
        vault.checkAndSweep();
        assertEq(usdc.balanceOf(address(vault)), 499 * USDC, "funds unmoved");
    }

    function testSweepAtThresholdSweepsFullBalanceToOwner() public {
        _fund(500 * USDC);
        assertEq(vault.sweepable(), 500 * USDC, "sweepable at threshold");
        uint256 swept = vault.checkAndSweep();
        assertEq(swept, 500 * USDC, "swept amount");
        assertEq(usdc.balanceOf(address(this)), 500 * USDC, "owner received all");
        assertEq(usdc.balanceOf(address(vault)), 0, "vault empty");
        assertEq(vault.totalSwept(), 500 * USDC, "totalSwept");
    }

    function testSweepAboveThresholdSweepsEntireBalance() public {
        _fund(737 * USDC);
        vault.checkAndSweep();
        assertEq(usdc.balanceOf(address(this)), 737 * USDC, "owner got full balance");
        assertEq(vault.totalSwept(), 737 * USDC, "totalSwept tracks full balance");
    }

    /// FIX (Richard's directive): checkAndSweep is RESTRICTED to owner /
    /// agent / guardian. A stranger can no longer force a sweep; funds
    /// still only ever go to the owner.
    function testFix_checkAndSweep_restricted_to_owner_agent_guardian() public {
        _fund(600 * USDC);
        vm.prank(STRANGER);
        vm.expectRevert(DannyAISweepVault.NotAuthorized.selector);
        vault.checkAndSweep();
        assertEq(usdc.balanceOf(address(vault)), 600 * USDC, "stranger moved nothing");

        vm.prank(AGENT);
        uint256 swept = vault.checkAndSweep();
        assertEq(swept, 600 * USDC, "agent triggered sweep");
        assertEq(usdc.balanceOf(AGENT), 0, "agent received nothing");
        assertEq(usdc.balanceOf(address(this)), 600 * USDC, "owner received all");

        DannyAISweepVault v = _deployWithGuardian();
        usdc.mint(address(v), 600 * USDC);
        vm.prank(GUARDIAN);
        v.checkAndSweep();
        assertEq(usdc.balanceOf(address(this)), 1_200 * USDC, "guardian sweep also lands with owner");
    }

    function testCheckAndSweepBlockedWhenPaused() public {
        _fund(600 * USDC);
        vault.pause();
        vm.expectRevert(DannyAISweepVault.IsPaused.selector);
        vault.checkAndSweep();
    }

    // ------------------------------------------------------- per-tx spend cap
    function testAgentSpendPerTxCapReverts() public {
        _fund(1_000 * USDC);
        vm.prank(AGENT);
        vm.expectRevert(DannyAISweepVault.ExceedsSpendLimit.selector);
        vault.agentSpend(RECIPIENT, 50 * USDC + 1);
    }

    function testAgentSpendAtPerTxCapSucceeds() public {
        _fund(1_000 * USDC);
        vm.prank(AGENT);
        vault.agentSpend(RECIPIENT, 50 * USDC);
        assertEq(usdc.balanceOf(RECIPIENT), 50 * USDC, "recipient paid");
        assertEq(vault.totalSpent(), 50 * USDC, "totalSpent");
    }

    function testAgentSpendByOwnerSucceeds() public {
        _fund(100 * USDC);
        vault.agentSpend(RECIPIENT, 10 * USDC);
        assertEq(usdc.balanceOf(RECIPIENT), 10 * USDC, "owner spend works");
    }

    // ------------------------------------------------------------ daily cap
    function testDailyCapRevertsWhenExceeded() public {
        _fund(10_000 * USDC);
        // Default cap is 200 USDC: four max spends fit, the next unit does not.
        for (uint256 i = 0; i < 4; ++i) {
            vm.prank(AGENT);
            vault.agentSpend(RECIPIENT, 50 * USDC);
        }
        assertEq(vault.spentInLast24h(), 200 * USDC, "window total at cap");
        vm.prank(AGENT);
        vm.expectRevert(DannyAISweepVault.ExceedsDailyCap.selector);
        vault.agentSpend(RECIPIENT, 1 * USDC);
        assertEq(vault.totalSpent(), 200 * USDC, "lifetime total unchanged by revert");
    }

    function testDailyCapSucceedsAfterWarpPastWindow() public {
        _fund(10_000 * USDC);
        for (uint256 i = 0; i < 4; ++i) {
            vm.prank(AGENT);
            vault.agentSpend(RECIPIENT, 50 * USDC);
        }
        vm.warp(T0 + 24 hours + 1);
        assertEq(vault.spentInLast24h(), 0, "window rolled off");
        vm.prank(AGENT);
        vault.agentSpend(RECIPIENT, 50 * USDC);
        assertEq(usdc.balanceOf(RECIPIENT), 250 * USDC, "spend succeeded after warp");
        assertEq(vault.totalSpent(), 250 * USDC, "lifetime counter keeps counting");
    }

    function testDailyCapIsRollingNotCalendar() public {
        _fund(10_000 * USDC);
        vm.prank(AGENT);
        vault.agentSpend(RECIPIENT, 50 * USDC); // at T0
        vm.warp(T0 + 12 hours);
        for (uint256 i = 0; i < 3; ++i) {
            vm.prank(AGENT);
            vault.agentSpend(RECIPIENT, 50 * USDC); // at T0+12h, cap now full
        }
        // 23h after the first spend it still counts (inside trailing 24h).
        vm.warp(T0 + 23 hours);
        assertEq(vault.spentInLast24h(), 200 * USDC, "old spend still in window at +23h");
        // 24h+1s after the FIRST spend only that one rolls off: room for 50.
        vm.warp(T0 + 24 hours + 1);
        assertEq(vault.spentInLast24h(), 150 * USDC, "only oldest spend rolled off");
        vm.prank(AGENT);
        vault.agentSpend(RECIPIENT, 50 * USDC);
    }

    /// Cap changes now travel the approval path (CapChange proposals).
    function testSetDailySpendCapWithinBoundsAndEnforced() public {
        _fund(10_000 * USDC);
        _runProposal(
            DannyAISweepVault.ProposalKind.CapChange, abi.encode(50 * USDC)
        ); // hard minimum
        assertEq(vault.dailySpendCap(), 50 * USDC, "cap set to min");
        vm.prank(AGENT);
        vault.agentSpend(RECIPIENT, 50 * USDC);
        vm.prank(AGENT);
        vm.expectRevert(DannyAISweepVault.ExceedsDailyCap.selector);
        vault.agentSpend(RECIPIENT, 1 * USDC);
        _runProposal(
            DannyAISweepVault.ProposalKind.CapChange, abi.encode(1_000 * USDC)
        ); // hard maximum
        assertEq(vault.dailySpendCap(), 1_000 * USDC, "cap set to max");
    }

    function testSetDailySpendCapOutOfBoundsReverts() public {
        // Bounds are enforced at proposal time: an out-of-bounds cap can
        // never even become an approvable proposal.
        vm.expectRevert(DannyAISweepVault.DailyCapOutOfBounds.selector);
        vault.propose(
            DannyAISweepVault.ProposalKind.CapChange, abi.encode(50 * USDC - 1)
        );
        vm.expectRevert(DannyAISweepVault.DailyCapOutOfBounds.selector);
        vault.propose(
            DannyAISweepVault.ProposalKind.CapChange, abi.encode(1_000 * USDC + 1)
        );
        assertEq(vault.dailySpendCap(), 200 * USDC, "default cap unchanged");
    }

    // --------------------------------------------------------- unauthorized
    function testUnauthorizedCallersRejected() public {
        _fund(1_000 * USDC);

        vm.prank(STRANGER);
        vm.expectRevert(DannyAISweepVault.NotAuthorized.selector);
        vault.agentSpend(RECIPIENT, 1 * USDC);

        vm.prank(STRANGER);
        vm.expectRevert(DannyAISweepVault.NotAuthorized.selector);
        vault.propose(DannyAISweepVault.ProposalKind.KeyRotation, abi.encode(AGENT2));

        vm.prank(STRANGER);
        vm.expectRevert(DannyAISweepVault.NotAuthorized.selector);
        vault.propose(DannyAISweepVault.ProposalKind.GuardianChange, abi.encode(GUARDIAN));

        vm.prank(STRANGER);
        vm.expectRevert(DannyAISweepVault.NotAuthorized.selector);
        vault.pause();

        vm.prank(STRANGER);
        vm.expectRevert(DannyAISweepVault.NotAuthorized.selector);
        vault.rescueToken(address(usdc), RESCUE_TO, 1);

        vm.prank(STRANGER);
        vm.expectRevert(DannyAISweepVault.NotAuthorized.selector);
        vault.propose(DannyAISweepVault.ProposalKind.CapChange, abi.encode(100 * USDC));

        vm.prank(STRANGER);
        vm.expectRevert(DannyAISweepVault.NotAuthorized.selector);
        vault.approveProposal(0);

        vm.prank(STRANGER);
        vm.expectRevert(DannyAISweepVault.NotAuthorized.selector);
        vault.rejectProposal(0);

        vm.prank(STRANGER);
        vm.expectRevert(DannyAISweepVault.NotAuthorized.selector);
        vault.checkAndSweep();

        vm.prank(STRANGER);
        vm.expectRevert(DannyAISweepVault.NotAuthorized.selector);
        vault.emergencyHalt(keccak256("nope"));
    }

    function testRotatedAgentKeyOldLosesAccessNewGains() public {
        _fund(100 * USDC);
        _runProposal(
            DannyAISweepVault.ProposalKind.KeyRotation, abi.encode(AGENT2)
        );
        assertEq(vault.dannyAgentKey(), AGENT2, "key rotated");
        vm.prank(AGENT);
        vm.expectRevert(DannyAISweepVault.NotAuthorized.selector);
        vault.agentSpend(RECIPIENT, 1 * USDC);
        vm.prank(AGENT2);
        vault.agentSpend(RECIPIENT, 1 * USDC);
        assertEq(usdc.balanceOf(RECIPIENT), 1 * USDC, "new key can spend");
    }

    // -------------------------------------------------------------- guardian
    function testGuardianUnsetIsExplicitState() public {
        assertEq(vault.guardian(), address(0), "guardian unset at deploy");
        assertFalse(vault.guardianSet(), "guardianSet false");
        // The would-be guardian address has no power while unset.
        vm.prank(GUARDIAN);
        vm.expectRevert(DannyAISweepVault.NotAuthorized.selector);
        vault.emergencyHalt(keccak256("too-early"));
    }

    function testGuardianSetPostDeployEnablesGuardianHalt() public {
        _runProposal(
            DannyAISweepVault.ProposalKind.GuardianChange, abi.encode(GUARDIAN)
        );
        assertTrue(vault.guardianSet(), "guardianSet true after set");
        assertEq(vault.guardian(), GUARDIAN, "guardian recorded");
        vm.prank(GUARDIAN);
        vault.emergencyHalt(keccak256("guardian-halt"));
        assertTrue(vault.halted(), "guardian halt latched");
        assertEq(vault.haltCount(), 1, "one halt recorded");
    }

    function testGuardianSetInConstructorCanHalt() public {
        DannyAISweepVault v = _deployWithGuardian();
        assertTrue(v.guardianSet(), "guardian set via constructor");
        assertEq(v.guardian(), GUARDIAN, "constructor guardian recorded");
        vm.prank(GUARDIAN);
        v.emergencyHalt(keccak256("ctor-guardian"));
        assertTrue(v.halted(), "constructor guardian halted vault");
    }

    function testSetGuardianZeroAddressReverts() public {
        vm.expectRevert(DannyAISweepVault.ZeroAddress.selector);
        vault.propose(
            DannyAISweepVault.ProposalKind.GuardianChange, abi.encode(address(0))
        );
    }

    // ---------------------------------------------------------- halt policy
    function testHaltByOwner() public {
        vault.emergencyHalt(keccak256("owner-halt"));
        assertTrue(vault.halted(), "halted");
        assertTrue(vault.paused(), "halt also raises operational pause");
    }

    function testHaltByAgent() public {
        vm.prank(AGENT);
        vault.emergencyHalt(keccak256("agent-self-halt"));
        assertTrue(vault.halted(), "agent halted vault (documented policy)");
    }

    function testSecondHaltRevertsAlreadyHalted() public {
        vault.emergencyHalt(keccak256("first"));
        vm.expectRevert(DannyAISweepVault.AlreadyHalted.selector);
        vault.emergencyHalt(keccak256("second"));
        assertEq(vault.haltCount(), 1, "still one halt");
    }

    function testSpendAndSweepBlockedWhileHalted() public {
        _fund(1_000 * USDC);
        vault.emergencyHalt(keccak256("stop"));
        vm.prank(AGENT);
        vm.expectRevert(DannyAISweepVault.IsHalted.selector);
        vault.agentSpend(RECIPIENT, 1 * USDC);
        vm.expectRevert(DannyAISweepVault.IsHalted.selector);
        vault.checkAndSweep();
    }

    /// Core fix vs the original: lifting a stop must NOT erase halt
    /// history. Unpause (approved proposal) clears ONLY the operational
    /// pause; only an approved ClearHalt proposal releases the latch, and
    /// even that preserves the history.
    function testFix_unpause_preserves_halt_history() public {
        bytes32 reason = keccak256("compromise-suspected");
        vault.emergencyHalt(reason);
        assertEq(vault.haltCount(), 1, "haltCount 1");
        assertEq(vault.haltReason(), reason, "reason recorded");
        uint256 at = vault.haltedAt();
        assertTrue(at > 0, "haltedAt recorded");

        _runProposal(DannyAISweepVault.ProposalKind.Unpause, new bytes(0));
        assertFalse(vault.paused(), "operational pause cleared");
        assertTrue(vault.halted(), "halt latch survives unpause");
        assertEq(vault.haltCount(), 1, "haltCount preserved");
        assertEq(vault.haltReason(), reason, "lastHaltReason preserved");
        assertEq(vault.haltedAt(), at, "lastHaltedAt preserved");

        (, , , , bool isPaused, bool isHalted, uint256 halts, bytes32 lastReason, uint256 lastAt) =
            vault.auditState();
        assertFalse(isPaused, "audit: not paused");
        assertTrue(isHalted, "audit: still halted (distinct from paused)");
        assertEq(halts, 1, "audit: haltCount");
        assertEq(lastReason, reason, "audit: lastHaltReason");
        assertEq(lastAt, at, "audit: lastHaltedAt");

        // Still blocked until clearHalt.
        _fund(100 * USDC);
        vm.prank(AGENT);
        vm.expectRevert(DannyAISweepVault.IsHalted.selector);
        vault.agentSpend(RECIPIENT, 1 * USDC);

        _runProposal(DannyAISweepVault.ProposalKind.ClearHalt, new bytes(0));
        assertFalse(vault.halted(), "latch released by approved ClearHalt");
        assertEq(vault.haltCount(), 1, "history STILL preserved after clearHalt");
        assertEq(vault.haltReason(), reason, "reason STILL preserved after clearHalt");
        (address recBy, bytes32 recReason, uint256 recAt) = vault.haltRecords(0);
        assertEq(recBy, address(this), "halt record: by");
        assertEq(recReason, reason, "halt record: reason");
        assertEq(recAt, at, "halt record: at");

        vm.prank(AGENT);
        vault.agentSpend(RECIPIENT, 1 * USDC); // works again
    }

    function testPauseIsDistinctFromHalt() public {
        vault.pause();
        (, , , , bool isPaused, bool isHalted, uint256 halts, bytes32 lastReason, ) =
            vault.auditState();
        assertTrue(isPaused, "paused");
        assertFalse(isHalted, "a plain pause is NOT a halt");
        assertEq(halts, 0, "no halts recorded");
        assertEq(lastReason, bytes32(0), "no halt reason");
        _runProposal(DannyAISweepVault.ProposalKind.Unpause, new bytes(0));
        assertFalse(vault.paused(), "unpaused via approved proposal");
    }

    // ----------------------------------------------------------- audit chain
    /// Chain-hash integrity across a mixed event sequence: every committed
    /// event changes chainHash, increments eventCount by exactly 1, and no
    /// two events in the sequence share a hash.
    function testChainHashIntegrityAcrossMixedSequence() public {
        _fund(1_000 * USDC);
        bytes32[7] memory hashes;
        uint256[7] memory counts;

        hashes[0] = vault.chainHash(); // genesis: bytes32(0)
        counts[0] = vault.eventCount();

        vm.prank(AGENT);
        vault.agentSpend(RECIPIENT, 10 * USDC);
        hashes[1] = vault.chainHash();
        counts[1] = vault.eventCount();

        vault.pause();
        hashes[2] = vault.chainHash();
        counts[2] = vault.eventCount();

        // Unpause via the full proposal path (propose/approve/apply/execute
        // = 4 chain commits).
        _runProposal(DannyAISweepVault.ProposalKind.Unpause, new bytes(0));
        hashes[3] = vault.chainHash();
        counts[3] = vault.eventCount();

        _runProposal(
            DannyAISweepVault.ProposalKind.GuardianChange, abi.encode(GUARDIAN)
        );
        hashes[4] = vault.chainHash();
        counts[4] = vault.eventCount();

        _runProposal(
            DannyAISweepVault.ProposalKind.KeyRotation, abi.encode(AGENT2)
        );
        hashes[5] = vault.chainHash();
        counts[5] = vault.eventCount();

        vault.checkAndSweep();
        hashes[6] = vault.chainHash();
        counts[6] = vault.eventCount();

        for (uint256 i = 1; i < hashes.length; ++i) {
            assertNe(hashes[i], hashes[i - 1], "chainHash changes on every stage");
            assertTrue(counts[i] > counts[i - 1], "eventCount strictly increases");
            for (uint256 j = 0; j < i; ++j) {
                assertNe(hashes[i], hashes[j], "hashes differ per stage");
            }
        }
        (bytes32 chain, uint256 events, , , , , , , ) = vault.auditState();
        assertEq(chain, hashes[6], "auditState chain matches chainHash");
        // 1 spend + 1 pause + 3 proposals x 4 commits + 1 sweep = 15.
        assertEq(events, 15, "auditState event count");
    }

    // --------------------------------------------------------------- rescue
    function testRescueTokenCannotMoveUSDC() public {
        _fund(1_000 * USDC);
        vm.expectRevert(DannyAISweepVault.NotAuthorized.selector);
        vault.rescueToken(address(usdc), RESCUE_TO, 100 * USDC);
        assertEq(usdc.balanceOf(address(vault)), 1_000 * USDC, "USDC unmoved");
        assertEq(usdc.balanceOf(RESCUE_TO), 0, "nothing rescued");
    }

    function testRescueTokenWorksForOtherToken() public {
        MockERC20 other = new MockERC20("Other Token", "OTH", 18);
        other.mint(address(vault), 42 ether);
        vault.rescueToken(address(other), RESCUE_TO, 42 ether);
        assertEq(other.balanceOf(RESCUE_TO), 42 ether, "other token rescued");
        assertEq(other.balanceOf(address(vault)), 0, "vault drained of other token");
    }

    // --------------------------------------------------------- misc invariants
    function testAgentSpendInsufficientBalanceReverts() public {
        _fund(10 * USDC);
        vm.prank(AGENT);
        vm.expectRevert(DannyAISweepVault.InsufficientBalance.selector);
        vault.agentSpend(RECIPIENT, 50 * USDC);
    }

    function testVaultStateReportsCapsAndWindow() public {
        _fund(1_000 * USDC);
        vm.prank(AGENT);
        vault.agentSpend(RECIPIENT, 20 * USDC);
        (
            uint256 balance,
            ,
            uint256 threshold,
            uint256 maxSpend,
            bool isPaused,
            bool isHalted,
            uint256 dailyCap,
            uint256 spentLast24h
        ) = vault.vaultState();
        assertEq(balance, 980 * USDC, "balance");
        assertEq(threshold, 500 * USDC, "threshold");
        assertEq(maxSpend, 50 * USDC, "max single spend");
        assertFalse(isPaused, "not paused");
        assertFalse(isHalted, "not halted");
        assertEq(dailyCap, 200 * USDC, "default daily cap");
        assertEq(spentLast24h, 20 * USDC, "window spend");
    }

    // --------------------------------------------------- D3 visibility fix
    /// The exact state the paste left dangerous: guardian == address(0)
    /// with halt-by-guardian silently dead. Here the unset state is
    /// observable in state AND the dead path is proven dead until set.
    function testFix_d3_guardian_unset_is_visible() public {
        assertFalse(vault.guardianSet(), "guardianSet() reports unset");
        assertEq(vault.guardian(), address(0), "guardian is zero while unset");
        // The would-be guardian address has NO halt power in this state.
        vm.prank(GUARDIAN);
        vm.expectRevert(DannyAISweepVault.NotAuthorized.selector);
        vault.emergencyHalt(keccak256("premature"));
        assertEq(vault.haltCount(), 0, "no halt recorded while guardian unset");
        // After an approved GuardianChange the same address CAN halt.
        _runProposal(
            DannyAISweepVault.ProposalKind.GuardianChange, abi.encode(GUARDIAN)
        );
        assertTrue(vault.guardianSet(), "guardianSet() reports set");
        vm.prank(GUARDIAN);
        vault.emergencyHalt(keccak256("now-valid"));
        assertTrue(vault.halted(), "guardian halt works once set");
    }

    // -------------------------------------------- daily cap split-spend fix
    /// The cap must bind on the SUM, not per transaction: splitting a
    /// 200-USDC day into eight 25-USDC spends must hit the same wall.
    function testFix_daily_cap_split_spends_still_hit_cap() public {
        _fund(10_000 * USDC);
        for (uint256 i = 0; i < 8; ++i) {
            vm.prank(AGENT);
            vault.agentSpend(RECIPIENT, 25 * USDC);
        }
        assertEq(vault.spentInLast24h(), 200 * USDC, "split spends sum to the cap");
        vm.prank(AGENT);
        vm.expectRevert(DannyAISweepVault.ExceedsDailyCap.selector);
        vault.agentSpend(RECIPIENT, 25 * USDC);
        vm.prank(AGENT);
        vm.expectRevert(DannyAISweepVault.ExceedsDailyCap.selector);
        vault.agentSpend(RECIPIENT, 1);
        // And the wall lifts when the window rolls.
        vm.warp(T0 + 24 hours + 1);
        vm.prank(AGENT);
        vault.agentSpend(RECIPIENT, 25 * USDC);
        assertEq(vault.totalSpent(), 225 * USDC, "lifetime total across windows");
    }

    // ---------------------------------------------------- human approval
    function testProposalSpendAboveCapLifecycleAndSingleUse() public {
        _fund(10_000 * USDC);
        bytes memory payload = abi.encode(RECIPIENT, 500 * USDC);

        vm.prank(AGENT);
        uint256 id = vault.propose(
            DannyAISweepVault.ProposalKind.SpendAboveCap, payload
        );

        // Blocked while pending — even for the proposer.
        vm.prank(AGENT);
        vm.expectRevert(DannyAISweepVault.ProposalNotApproved.selector);
        vault.executeProposal(id);

        // The agent cannot approve its own request.
        vm.prank(AGENT);
        vm.expectRevert(DannyAISweepVault.NotAuthorized.selector);
        vault.approveProposal(id);

        // A stranger cannot execute.
        vault.approveProposal(id);
        vm.prank(STRANGER);
        vm.expectRevert(DannyAISweepVault.NotAuthorized.selector);
        vault.executeProposal(id);

        // Proposer executes: exactly the stored amount moves.
        vm.prank(AGENT);
        vault.executeProposal(id);
        assertEq(usdc.balanceOf(RECIPIENT), 500 * USDC, "approved amount moved");
        assertEq(vault.totalSpent(), 500 * USDC, "lifetime total includes it");

        // Single-use: consumed, forever.
        vm.prank(AGENT);
        vm.expectRevert(DannyAISweepVault.ProposalAlreadyExecuted.selector);
        vault.executeProposal(id);
    }

    function testProposalParamBinding() public {
        _fund(10_000 * USDC);
        vm.prank(AGENT);
        uint256 a = vault.propose(
            DannyAISweepVault.ProposalKind.SpendAboveCap,
            abi.encode(RECIPIENT, 100 * USDC)
        );
        vm.prank(AGENT);
        uint256 b = vault.propose(
            DannyAISweepVault.ProposalKind.SpendAboveCap,
            abi.encode(RECIPIENT, 900 * USDC)
        );
        (, , bytes32 hashA, , , , , ) = vault.proposalState(a);
        (, , bytes32 hashB, , , , , ) = vault.proposalState(b);
        assertNe(hashA, hashB, "distinct params hash distinctly");

        // Approve ONLY A. Executing A moves exactly A's 100 — B's 900 is
        // unreachable: execution takes no parameters at all.
        vault.approveProposal(a);
        vm.prank(AGENT);
        vault.executeProposal(a);
        assertEq(usdc.balanceOf(RECIPIENT), 100 * USDC, "exactly the approved params executed");
        vm.prank(AGENT);
        vm.expectRevert(DannyAISweepVault.ProposalNotApproved.selector);
        vault.executeProposal(b);
    }

    function testProposalExpiryDeniesApprovalAndExecution() public {
        _fund(10_000 * USDC);
        uint256 id = vault.propose(
            DannyAISweepVault.ProposalKind.SpendAboveCap,
            abi.encode(RECIPIENT, 500 * USDC)
        );
        vm.roll(block.number + 7201); // past PROPOSAL_TTL_BLOCKS
        vm.expectRevert(DannyAISweepVault.ProposalExpired.selector);
        vault.approveProposal(id);

        uint256 id2 = vault.propose(
            DannyAISweepVault.ProposalKind.SpendAboveCap,
            abi.encode(RECIPIENT, 500 * USDC)
        );
        vault.approveProposal(id2);
        vm.roll(block.number + 7201);
        vm.expectRevert(DannyAISweepVault.ProposalExpired.selector);
        vault.executeProposal(id2);
        assertEq(usdc.balanceOf(RECIPIENT), 0, "expired approvals move nothing");
    }

    function testProposalRejectionIsFinal() public {
        uint256 id = vault.propose(
            DannyAISweepVault.ProposalKind.KeyRotation, abi.encode(AGENT2)
        );
        vault.rejectProposal(id);
        vm.expectRevert(DannyAISweepVault.ProposalFinal.selector);
        vault.approveProposal(id);
        vm.expectRevert(DannyAISweepVault.ProposalWasRejected.selector);
        vault.executeProposal(id);
        assertEq(vault.dannyAgentKey(), AGENT, "rejected rotation never applied");
    }

    function testProposalHaltLiftRequiresApproval() public {
        vm.prank(AGENT);
        vault.emergencyHalt(keccak256("stop-now")); // halting is immediate...
        assertTrue(vault.halted(), "halt latched immediately, no approval needed");

        vm.prank(AGENT);
        uint256 id = vault.propose(
            DannyAISweepVault.ProposalKind.ClearHalt, new bytes(0)
        );
        vm.prank(AGENT);
        vm.expectRevert(DannyAISweepVault.ProposalNotApproved.selector);
        vault.executeProposal(id); // ...but LIFTING it waits for the human.

        vault.approveProposal(id);
        vm.prank(AGENT);
        vault.executeProposal(id);
        assertFalse(vault.halted(), "halt lifted after approval + execution");
        assertEq(vault.haltCount(), 1, "halt history preserved through the lift");
    }

    function testSmallSpendAndHaltStayImmediate() public {
        _fund(1_000 * USDC);
        vm.prank(AGENT);
        vault.agentSpend(RECIPIENT, 50 * USDC); // base-cap spend: no proposal
        vm.prank(AGENT);
        vault.emergencyHalt(keccak256("immediate")); // halt: no proposal
        assertEq(vault.proposalCount(), 0, "no proposals were needed");
        assertTrue(vault.halted(), "halt applied immediately");
    }

    function testSweepAboveCapViaProposal() public {
        _fund(1_000 * USDC);
        uint256 id = vault.propose(
            DannyAISweepVault.ProposalKind.SweepAboveCap, abi.encode(300 * USDC)
        );
        vault.approveProposal(id);
        vault.executeProposal(id);
        assertEq(usdc.balanceOf(address(this)), 300 * USDC, "partial sweep to owner");
        assertEq(usdc.balanceOf(address(vault)), 700 * USDC, "rest stays in vault");
        assertEq(vault.totalSwept(), 300 * USDC, "totalSwept tracks it");
    }

    // -------------------------- FIX 2026-11-14 (ii): window pruning
    // Observable: spendWindowEntry(0) reads (0, 0) after pruning (the
    // slot was freed) and spendWindowStats() shows head advanced / live 0,
    // while spentInLast24h() and totalSpent are unchanged by the prune.
    function testPruneSpendWindowFreesExpiredEntriesAfterWarpAndExplicitPrune() public {
        _fund(10_000 * USDC);
        for (uint256 i = 0; i < 4; ++i) {
            vm.prank(AGENT);
            vault.agentSpend(RECIPIENT, 50 * USDC);
        }
        assertEq(vault.spentInLast24h(), 200 * USDC, "window total before warp");
        (uint256 stored, uint256 head, uint256 live) = vault.spendWindowStats();
        assertEq(stored, 4, "stored entries before prune");
        assertEq(head, 0, "head before prune");
        assertEq(live, 4, "live entries before prune");

        vm.warp(T0 + 24 hours + 1);
        assertEq(vault.spentInLast24h(), 0, "window rolled off logically");

        // Explicit prune frees the slots.
        vault.pruneSpendWindow();
        (uint256 t0, uint256 a0) = vault.spendWindowEntry(0);
        assertEq(t0, 0, "pruned spend time slot freed (reads 0)");
        assertEq(a0, 0, "pruned spend amount slot freed (reads 0)");
        (stored, head, live) = vault.spendWindowStats();
        assertEq(stored, 4, "stored length unchanged (array never shortens)");
        assertEq(head, 4, "head advanced past pruned entries");
        assertEq(live, 0, "no live entries remain");

        // Cap accounting unchanged by pruning: full cap room, new spend works.
        vm.prank(AGENT);
        vault.agentSpend(RECIPIENT, 50 * USDC);
        assertEq(vault.spentInLast24h(), 50 * USDC, "only the new spend counts after prune");
        assertEq(vault.totalSpent(), 250 * USDC, "lifetime total unaffected by prune");
    }

    // Same observable, but the prune happens automatically inside the
    // next spend (_recordSpend) with no explicit prune call.
    function testPruneOnSpendFreesExpiredEntriesWithoutExplicitPrune() public {
        _fund(10_000 * USDC);
        vm.prank(AGENT);
        vault.agentSpend(RECIPIENT, 50 * USDC);
        vm.warp(T0 + 24 hours + 1);
        assertEq(vault.spentInLast24h(), 0, "old spend aged out");

        vm.prank(AGENT);
        vault.agentSpend(RECIPIENT, 50 * USDC);
        (uint256 t0, uint256 a0) = vault.spendWindowEntry(0);
        assertEq(t0, 0, "auto-pruned spend time slot freed (reads 0)");
        assertEq(a0, 0, "auto-pruned spend amount slot freed (reads 0)");
        assertEq(vault.spentInLast24h(), 50 * USDC, "only the new spend counts");
        assertEq(vault.totalSpent(), 100 * USDC, "lifetime total keeps counting");
    }
}
