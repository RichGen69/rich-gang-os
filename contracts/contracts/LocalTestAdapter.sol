// SPDX-License-Identifier: MIT
pragma solidity 0.8.24;

// ============================================================================
// LocalTestAdapter — TEST FIXTURE ONLY.
//
// A stand-in venue adapter used solely so ArbitrageExecutor's execution
// path can be exercised on a LOCAL EVM in Foundry tests. It holds an
// inventory of a test token and swaps at a rate the test sets.
//
// It is NOT a real venue integration: it implements no real venue
// protocol, connects to nothing, and must never be deployed to any live
// network or pointed at real assets. In this environment it is the ONLY
// adapter that exists — which is precisely why ArbitrageExecutor refuses
// every execution path until an adapter is configured, and why no real
// execution is possible here.
// ============================================================================

interface IERC20 {
    function transfer(address recipient, uint256 amount) external returns (bool);
    function transferFrom(address from, address recipient, uint256 amount) external returns (bool);
    function balanceOf(address account) external view returns (uint256);
}

contract LocalTestAdapter {
    address public immutable owner;

    /// @notice Swap rate as a fraction: amountOut = amountIn * rateNum / rateDen.
    uint256 public rateNum = 1;
    uint256 public rateDen = 1;

    /// @notice When true, swap() always reverts (simulates a venue failure).
    bool public failMode;

    error NotOwner();
    error VenueFailure();
    error TransferFailed();
    error BadRate();

    constructor() {
        owner = msg.sender;
    }

    function setRate(uint256 num, uint256 den) external {
        if (msg.sender != owner) revert NotOwner();
        if (den == 0) revert BadRate();
        rateNum = num;
        rateDen = den;
    }

    function setFailMode(bool on) external {
        if (msg.sender != owner) revert NotOwner();
        failMode = on;
    }

    /// @notice Pulls tokenIn from the caller (the executor, which approves
    ///         this adapter first) and pays tokenOut back at the set rate
    ///         from this contract's own test-token inventory.
    function swap(address tokenIn, address tokenOut, uint256 amountIn)
        external
        returns (uint256 amountOut)
    {
        if (failMode) revert VenueFailure();
        amountOut = (amountIn * rateNum) / rateDen;
        if (!IERC20(tokenIn).transferFrom(msg.sender, address(this), amountIn)) {
            revert TransferFailed();
        }
        if (!IERC20(tokenOut).transfer(msg.sender, amountOut)) {
            revert TransferFailed();
        }
    }
}
