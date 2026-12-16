// SPDX-License-Identifier: MIT
pragma solidity 0.8.24;

import {TestBase} from "./TestBase.sol";
import {AgentEscrow} from "../contracts/AgentEscrow.sol";
import {TestERC20} from "../contracts/TestERC20.sol";

contract AgentEscrowTest is TestBase {
    uint256 internal constant U = 10 ** 6;

    address internal guardian = address(0x1004);
    address internal payer = address(0x1001);
    address internal payee = address(0x1002);
    address internal stranger = address(0x1003);

    TestERC20 internal token;
    AgentEscrow internal escrow;

    function setUp() public {
        token = new TestERC20("Test USD", "TUSD", 6);
        escrow = new AgentEscrow(guardian);
        token.mint(payer, 10_000 * U);
    }

    // ------------------------------------------------------------ helpers
    function _amounts() internal pure returns (uint256[] memory a) {
        a = new uint256[](2);
        a[0] = 600 * U;
        a[1] = 400 * U;
    }

    function _hashes() internal pure returns (bytes32[] memory h) {
        h = new bytes32[](2);
        h[0] = keccak256("milestone-1-conditions");
        h[1] = keccak256("milestone-2-conditions");
    }

    function _createFunded() internal returns (uint256 id) {
        vm.prank(payer);
        id = escrow.createEscrow(payee, address(token), block.timestamp + 7 days, _amounts(), _hashes());
        vm.prank(payer);
        token.approve(address(escrow), 1_000 * U);
        vm.prank(payer);
        escrow.deposit(id);
    }

    // -------------------------------------------------------------- tests
    function testHappyPathDepositApproveRelease() public {
        uint256 id = _createFunded();
        assertEq(token.balanceOf(address(escrow)), 1_000 * U, "escrow funded");
        assertEq(token.balanceOf(payer), 9_000 * U, "payer debited");

        vm.prank(payer);
        escrow.approveMilestone(id, 0);
        // Payee can trigger the release once approved.
        vm.prank(payee);
        escrow.releaseMilestone(id, 0);
        assertEq(token.balanceOf(payee), 600 * U, "payee got milestone 1");

        vm.prank(payer);
        escrow.approveMilestone(id, 1);
        vm.prank(payer);
        escrow.releaseMilestone(id, 1);
        assertEq(token.balanceOf(payee), 1_000 * U, "payee got all");

        (, , , , , , , AgentEscrow.Status st, ) = escrow.escrowState(id);
        assertTrue(st == AgentEscrow.Status.Closed, "escrow closed after full release");
        assertEq(token.balanceOf(address(escrow)), 0, "escrow empty");
    }

    function testReleaseWithoutApprovalReverts() public {
        uint256 id = _createFunded();
        vm.prank(payee);
        vm.expectRevert(AgentEscrow.NotApproved.selector);
        escrow.releaseMilestone(id, 0);
    }

    function testStrangerCannotRelease() public {
        uint256 id = _createFunded();
        vm.prank(payer);
        escrow.approveMilestone(id, 0);
        vm.prank(stranger);
        vm.expectRevert(AgentEscrow.NotAuthorized.selector);
        escrow.releaseMilestone(id, 0);
    }

    function testDisputeLocksAndGuardianResolvesSplit() public {
        uint256 id = _createFunded();
        // Release milestone 0 first so 400 remains.
        vm.prank(payer);
        escrow.approveMilestone(id, 0);
        vm.prank(payer);
        escrow.releaseMilestone(id, 0);

        vm.prank(payee);
        escrow.dispute(id);

        // Locked: approvals, releases, and timeout refunds all refuse.
        vm.prank(payer);
        vm.expectRevert(AgentEscrow.IsDisputed.selector);
        escrow.approveMilestone(id, 1);

        vm.prank(payer);
        vm.expectRevert(AgentEscrow.IsDisputed.selector);
        escrow.releaseMilestone(id, 1);

        vm.warp(block.timestamp + 8 days);
        vm.prank(payer);
        vm.expectRevert(AgentEscrow.IsDisputed.selector);
        escrow.refundAfterTimeout(id);

        // Guardian resolves: 300 of remaining 400 to payee, 100 back to payer.
        uint256 payerBefore = token.balanceOf(payer);
        vm.prank(guardian);
        escrow.resolveDispute(id, 300 * U);
        assertEq(token.balanceOf(payee), 600 * U + 300 * U, "payee: released + split");
        assertEq(token.balanceOf(payer), payerBefore + 100 * U, "payer got remainder back");
        assertEq(token.balanceOf(address(escrow)), 0, "escrow drained on resolve");

        (, , , , , , , AgentEscrow.Status st, ) = escrow.escrowState(id);
        assertTrue(st == AgentEscrow.Status.Closed, "closed after resolve");
    }

    function testResolveByStrangerReverts() public {
        uint256 id = _createFunded();
        vm.prank(payer);
        escrow.dispute(id);
        vm.prank(stranger);
        vm.expectRevert(AgentEscrow.NotResolver.selector);
        escrow.resolveDispute(id, 0);
    }

    function testOwnerCanAlsoResolve() public {
        uint256 id = _createFunded();
        vm.prank(payee);
        escrow.dispute(id);
        // msg.sender = the test contract = contract owner.
        escrow.resolveDispute(id, 1_000 * U);
        assertEq(token.balanceOf(payee), 1_000 * U, "owner resolve paid payee in full");
    }

    function testTimeoutRefundAfterPartialRelease() public {
        uint256 id = _createFunded();
        vm.prank(payer);
        escrow.approveMilestone(id, 0);
        vm.prank(payer);
        escrow.releaseMilestone(id, 0);

        vm.warp(block.timestamp + 7 days + 1);
        uint256 payerBefore = token.balanceOf(payer);
        vm.prank(payer);
        escrow.refundAfterTimeout(id);
        assertEq(token.balanceOf(payer), payerBefore + 400 * U, "unreleased 400 refunded");
    }

    function testRefundBeforeDeadlineReverts() public {
        uint256 id = _createFunded();
        vm.prank(payer);
        vm.expectRevert(AgentEscrow.DeadlineNotReached.selector);
        escrow.refundAfterTimeout(id);
    }

    function testCreateValidation() public {
        vm.prank(payer);
        vm.expectRevert(AgentEscrow.ZeroAddress.selector);
        escrow.createEscrow(address(0), address(token), block.timestamp + 1 days, _amounts(), _hashes());

        uint256[] memory short = new uint256[](1);
        short[0] = 1;
        vm.prank(payer);
        vm.expectRevert(AgentEscrow.BadMilestones.selector);
        escrow.createEscrow(payee, address(token), block.timestamp + 1 days, short, _hashes());

        uint256[] memory zeroAmt = _amounts();
        zeroAmt[1] = 0;
        vm.prank(payer);
        vm.expectRevert(AgentEscrow.ZeroAmount.selector);
        escrow.createEscrow(payee, address(token), block.timestamp + 1 days, zeroAmt, _hashes());

        vm.prank(payer);
        vm.expectRevert(AgentEscrow.BadDeadline.selector);
        escrow.createEscrow(payee, address(token), block.timestamp, _amounts(), _hashes());
    }

    function testDepositGuards() public {
        vm.prank(payer);
        uint256 id = escrow.createEscrow(payee, address(token), block.timestamp + 1 days, _amounts(), _hashes());

        vm.prank(stranger);
        vm.expectRevert(AgentEscrow.NotPayer.selector);
        escrow.deposit(id);

        vm.prank(payer);
        token.approve(address(escrow), 1_000 * U);
        vm.prank(payer);
        escrow.deposit(id);

        vm.prank(payer);
        vm.expectRevert(AgentEscrow.BadStatus.selector);
        escrow.deposit(id);
    }

    function testCancelUnfunded() public {
        vm.prank(payer);
        uint256 id = escrow.createEscrow(payee, address(token), block.timestamp + 1 days, _amounts(), _hashes());
        vm.prank(payer);
        escrow.cancelUnfunded(id);
        (, , , , , , , AgentEscrow.Status st, ) = escrow.escrowState(id);
        assertTrue(st == AgentEscrow.Status.Closed, "cancelled escrow closed");
    }

    function testAuditChainCommitsEveryEvent() public {
        (bytes32 chain0, uint256 events0) = escrow.auditState();
        assertEq(events0, 1, "constructor GUARDIAN commit counted");
        uint256 id = _createFunded();
        vm.prank(payer);
        escrow.approveMilestone(id, 0);
        vm.prank(payer);
        escrow.releaseMilestone(id, 0);
        (bytes32 chain1, uint256 events1) = escrow.auditState();
        // create + deposit + approve + release = 4 more events.
        assertEq(events1, events0 + 4, "every action committed to the chain");
        assertNe(chain1, chain0, "chain hash advanced");
    }

    function testMilestoneConditionHashCommitted() public {
        uint256 id = _createFunded();
        (uint256 amount, bytes32 condHash, bool approved, bool released) =
            escrow.milestoneState(id, 1);
        assertEq(amount, 400 * U, "milestone 2 amount");
        assertEq(condHash, keccak256("milestone-2-conditions"), "condition hash committed");
        assertFalse(approved, "not approved yet");
        assertFalse(released, "not released yet");
    }
}
