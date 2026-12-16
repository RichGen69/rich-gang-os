// SPDX-License-Identifier: MIT
pragma solidity 0.8.24;

// Killswitch exercise — Tier 1 (pause) and Tier 2 (sticky halt).
// Local Foundry EVM only. No real funds, no deployed contract, no
// live network. Mock USDC only. This test file is part of the
// harness in ../../killswitch_harness/; it does not change the
// vault contract. See rga_state/KILLSWITCH_EXERCISE_DESIGN.md.
//
// Fund-moving call used throughout: checkAndSweep() (owner/agent/
// guardian only, full balance to owner, threshold 500 USDC).
// agentSpend() is used for the IsHalted check after unpause,
// where a sweep is not the cleanest probe.

import {DannyAISweepVault} from "../contracts/DannyAISweepVault.sol";
import {MockERC20} from "../contracts/MockERC20.sol";

interface Vm {
    function warp(uint256 newTimestamp) external;
    function roll(uint256 newHeight) external;
    function prank(address msgSender) external;
    function expectRevert(bytes4 revertData) external;
    function expectRevert() external;
}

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
}

contract KillswitchExerciseTest is TestBase {
    uint256 internal constant USDC = 10 ** 6;
    uint256 internal constant T0 = 1_700_000_000;

    address internal constant AGENT = address(0xA11CE);
    address internal constant STRANGER = address(0xBAD);
    address internal constant RECIPIENT = address(0xCAFE);

    MockERC20 internal usdc;
    DannyAISweepVault internal vault; // owner = this contract

    function setUp() public {
        vm.warp(T0);
        usdc = new MockERC20("Mock USD Coin", "mUSDC", 6);
        vault = new DannyAISweepVault(address(usdc), AGENT, address(0));
    }

    function _fund(uint256 amount) internal {
        usdc.mint(address(vault), amount);
    }

    function _runProposal(DannyAISweepVault.ProposalKind kind, bytes memory payload)
        internal
        returns (uint256 id)
    {
        id = vault.propose(kind, payload);
        vault.approveProposal(id);
        vault.executeProposal(id);
    }

    // Phase 0 baseline: the fund-moving call succeeds before any halt.
    function testExercise_baseline_sweep_succeeds() public {
        _fund(600 * USDC);
        uint256 swept = vault.checkAndSweep();
        assertEq(swept, 600 * USDC, "baseline sweep amount");
        assertEq(usdc.balanceOf(address(this)), 600 * USDC, "owner received baseline sweep");
    }

    // Tier 1: pause blocks, approved Unpause restores. Stranger cannot pause.
    function testExercise_tier1_pause_blocks_and_lift_restores() public {
        _fund(600 * USDC);

        vm.prank(STRANGER);
        vm.expectRevert(DannyAISweepVault.NotAuthorized.selector);
        vault.pause();

        vault.pause();
        assertTrue(vault.paused(), "paused after owner pause");
        assertFalse(vault.halted(), "a plain pause is NOT a halt");
        assertEq(vault.haltCount(), 0, "no halts recorded by a pause");

        vm.expectRevert(DannyAISweepVault.IsPaused.selector);
        vault.checkAndSweep();
        assertEq(usdc.balanceOf(address(vault)), 600 * USDC, "funds unmoved while paused");

        _runProposal(DannyAISweepVault.ProposalKind.Unpause, new bytes(0));
        assertFalse(vault.paused(), "unpaused via approved proposal");
        uint256 swept = vault.checkAndSweep();
        assertEq(swept, 600 * USDC, "sweep works again after unpause");
    }

    // Tier 2: agent-imposed sticky halt, the pause-cleared trap,
    // illegal lifts, and a proper approved ClearHalt lift with
    // history preserved.
    function testExercise_tier2_agent_halt_sticky_trap_and_lift() public {
        _fund(600 * USDC);
        bytes32 reason = keccak256("compromise-suspected");

        // Agent key imposes the halt (deliberate self-stop policy).
        vm.prank(AGENT);
        vault.emergencyHalt(reason);
        assertTrue(vault.halted(), "halt latch set");
        assertTrue(vault.paused(), "halt also sets operational pause");
        assertEq(vault.haltCount(), 1, "haltCount 1");
        assertEq(vault.haltReason(), reason, "reason recorded");
        uint256 at = vault.haltedAt();
        assertTrue(at > 0, "haltedAt recorded");
        (address recBy, bytes32 recReason, uint256 recAt) = vault.haltRecords(0);
        assertEq(recBy, AGENT, "halt record: by agent");
        assertEq(recReason, reason, "halt record: reason");
        assertEq(recAt, at, "halt record: at");

        // A second halt while halted must fail.
        vm.prank(AGENT);
        vm.expectRevert(DannyAISweepVault.AlreadyHalted.selector);
        vault.emergencyHalt(reason);

        vm.expectRevert(DannyAISweepVault.IsHalted.selector);
        vault.checkAndSweep();

        // Trap: clear the operational pause only. The latch must
        // still block fund movement.
        _runProposal(DannyAISweepVault.ProposalKind.Unpause, new bytes(0));
        assertFalse(vault.paused(), "operational pause cleared");
        assertTrue(vault.halted(), "halt latch survives unpause");
        vm.expectRevert(DannyAISweepVault.IsHalted.selector);
        vault.checkAndSweep();
        vm.prank(AGENT);
        vm.expectRevert(DannyAISweepVault.IsHalted.selector);
        vault.agentSpend(RECIPIENT, 1 * USDC);

        // Illegal lift 1: agent approves its own ClearHalt proposal.
        uint256 id = vault.propose(DannyAISweepVault.ProposalKind.ClearHalt, new bytes(0));
        vm.prank(AGENT);
        vm.expectRevert(DannyAISweepVault.NotAuthorized.selector);
        vault.approveProposal(id);
        // Illegal lift 2: execute without approval.
        vm.expectRevert(DannyAISweepVault.ProposalNotApproved.selector);
        vault.executeProposal(id);

        // Proper lift: owner approves and executes the stored proposal.
        vault.approveProposal(id);
        vault.executeProposal(id);
        assertFalse(vault.halted(), "latch released by approved ClearHalt");
        assertEq(vault.haltCount(), 1, "history preserved after clearHalt");
        assertEq(vault.haltReason(), reason, "reason preserved after clearHalt");
        assertEq(vault.haltedAt(), at, "haltedAt preserved after clearHalt");

        uint256 swept = vault.checkAndSweep();
        assertEq(swept, 600 * USDC, "sweep works again after clearHalt");
    }

    // Tier 2 expiry: silence past the 7200-block window = denied.
    function testExercise_tier2_expired_clearhalt_is_denied() public {
        bytes32 reason = keccak256("expiry-drill");
        vm.prank(AGENT);
        vault.emergencyHalt(reason);
        assertTrue(vault.halted(), "halted before expiry drill");

        uint256 id = vault.propose(DannyAISweepVault.ProposalKind.ClearHalt, new bytes(0));
        vm.roll(block.number + 7201);
        vm.expectRevert(DannyAISweepVault.ProposalExpired.selector);
        vault.approveProposal(id);
        assertTrue(vault.halted(), "halt still in force after expired approval attempt");
        vm.expectRevert(DannyAISweepVault.IsHalted.selector);
        vault.checkAndSweep();
    }
}
