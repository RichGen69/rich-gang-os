// SPDX-License-Identifier: MIT
pragma solidity 0.8.24;

/// Minimal cheatcode interface — avoids an external forge-std dependency.
/// (Same pattern as ../vault/test.)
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
