// SPDX-License-Identifier: MIT
pragma solidity 0.8.24;

// ============================================================================
// AgentEscrow — escrow for agent-to-agent / operator-to-agent payments.
//
// UNAUDITED — NOT DEPLOYED — NOT FOR REAL FUNDS without a professional
// security audit. Local EVM / simulation only.
//
// Design:
//   * A payer creates an escrow split into milestones. Each milestone has
//     an amount and a condition hash (keccak256 of the off-chain condition
//     document the parties agreed to). The hash is committed on-chain at
//     creation; the document itself lives with the parties.
//   * The payer funds the escrow in one transferFrom (deposit).
//   * A milestone can be released only after the payer approves it
//     (approveMilestone), or by a dispute resolution (see below).
//   * Either party may dispute (dispute). A disputed escrow is LOCKED:
//     no approvals, no releases, no timeout refunds move funds. Only the
//     resolver — the contract owner or the guardian — may settle it
//     (resolveDispute), splitting the remaining funds between payee and
//     payer.
//   * If the deadline passes on a funded, undisputed escrow, the payer can
//     reclaim whatever has not been released (refundAfterTimeout).
//   * Every state-changing event is committed to a hash-chained audit log
//     (_commit, the same scheme as DannyAISweepVault: payload hashed
//     separately, all fields abi.encode'd). The chain orders events and
//     detects tampering with the recorded sequence; it is not a commitment
//     scheme and proves authorization only via the emitting transaction.
// ============================================================================

interface IERC20 {
    function transfer(address recipient, uint256 amount) external returns (bool);
    function transferFrom(address from, address recipient, uint256 amount) external returns (bool);
    function balanceOf(address account) external view returns (uint256);
}

contract AgentEscrow {
    // ------------------------------------------------------------------ roles
    address public immutable owner;
    /// @notice Dispute co-resolver. address(0) means EXPLICITLY UNSET:
    ///         only the owner can resolve disputes until a guardian is set
    ///         (constructor argument or setGuardian()). Queryable via
    ///         guardianSet() — never silently implied to exist.
    address public guardian;

    // ------------------------------------------------------------------ state
    bool private _locked;

    bytes32 public chainHash;
    uint256 public eventCount;

    enum Status {
        Created, // exists, not yet funded
        Funded, // deposit received, milestones live
        Disputed, // locked; only the resolver can move funds
        Closed // fully released, resolved, refunded, or cancelled
    }

    struct Escrow {
        address payer;
        address payee;
        IERC20 token;
        uint256 totalAmount;
        uint256 releasedAmount;
        uint256 deadline;
        Status status;
        uint256[] milestoneAmounts;
        bytes32[] conditionHashes;
        bool[] milestoneApproved;
        bool[] milestoneReleased;
    }

    Escrow[] private _escrows;

    // ----------------------------------------------------------------- events
    event EscrowCreated(uint256 indexed id, address indexed payer, address indexed payee, uint256 totalAmount, bytes32 eventHash);
    event EscrowDeposited(uint256 indexed id, uint256 amount, bytes32 eventHash);
    event MilestoneApproved(uint256 indexed id, uint256 indexed milestone, bytes32 eventHash);
    event MilestoneReleased(uint256 indexed id, uint256 indexed milestone, uint256 amount, bytes32 eventHash);
    event EscrowDisputed(uint256 indexed id, address indexed by, bytes32 eventHash);
    event DisputeResolved(uint256 indexed id, uint256 toPayee, uint256 toPayer, bytes32 eventHash);
    event EscrowRefunded(uint256 indexed id, uint256 amount, bytes32 eventHash);
    event EscrowCancelled(uint256 indexed id, bytes32 eventHash);
    event GuardianUpdated(address indexed oldGuardian, address indexed newGuardian, bytes32 eventHash);

    // ----------------------------------------------------------------- errors
    error NotAuthorized();
    error NotPayer();
    error NotParty();
    error NotResolver();
    error ZeroAddress();
    error ZeroAmount();
    error NotAContract();
    error BadMilestones();
    error BadDeadline();
    error BadEscrow();
    error BadMilestone();
    error BadStatus();
    error IsDisputed();
    error NotDisputed();
    error NotApproved();
    error AlreadyReleased();
    error AlreadyApproved();
    error DeadlineNotReached();
    error SplitExceedsRemaining();
    error TransferFailed();
    error Reentrancy();

    // -------------------------------------------------------------- modifiers
    modifier nonReentrant() {
        if (_locked) revert Reentrancy();
        _locked = true;
        _;
        _locked = false;
    }

    // ------------------------------------------------------------ constructor
    /// @param _guardian Optional dispute co-resolver. MAY be address(0),
    ///                   which means "guardian explicitly unset" — see
    ///                   guardianSet(). If non-zero, it is committed to the
    ///                   audit chain in the constructor.
    constructor(address _guardian) {
        owner = msg.sender;
        if (_guardian != address(0)) {
            guardian = _guardian;
            bytes32 h = _commit(keccak256("GUARDIAN"), abi.encode(address(0), _guardian));
            emit GuardianUpdated(address(0), _guardian, h);
        }
    }

    // ------------------------------------------------------------ audit chain
    /// Same construction as DannyAISweepVault._commit (D1 scheme): dynamic
    /// payload hashed separately, every field abi.encode'd.
    function _commit(bytes32 kind, bytes memory payload) internal returns (bytes32 h) {
        h = keccak256(
            abi.encode(chainHash, kind, keccak256(payload), block.number, block.timestamp)
        );
        chainHash = h;
        eventCount += 1;
    }

    // ------------------------------------------------------------------ views
    function guardianSet() public view returns (bool) {
        return guardian != address(0);
    }

    function isResolver(address who) public view returns (bool) {
        return who == owner || (guardian != address(0) && who == guardian);
    }

    function escrowCount() external view returns (uint256) {
        return _escrows.length;
    }

    function escrowState(uint256 id)
        external
        view
        returns (
            address payer,
            address payee,
            address token,
            uint256 totalAmount,
            uint256 releasedAmount,
            uint256 remainingAmount,
            uint256 deadline,
            Status status,
            uint256 milestoneCount
        )
    {
        Escrow storage e = _get(id);
        payer = e.payer;
        payee = e.payee;
        token = address(e.token);
        totalAmount = e.totalAmount;
        releasedAmount = e.releasedAmount;
        remainingAmount = e.totalAmount - e.releasedAmount;
        deadline = e.deadline;
        status = e.status;
        milestoneCount = e.milestoneAmounts.length;
    }

    function milestoneState(uint256 id, uint256 idx)
        external
        view
        returns (uint256 amount, bytes32 conditionHash, bool approved, bool released)
    {
        Escrow storage e = _get(id);
        if (idx >= e.milestoneAmounts.length) revert BadMilestone();
        amount = e.milestoneAmounts[idx];
        conditionHash = e.conditionHashes[idx];
        approved = e.milestoneApproved[idx];
        released = e.milestoneReleased[idx];
    }

    function auditState() external view returns (bytes32 chain, uint256 events) {
        chain = chainHash;
        events = eventCount;
    }

    function _get(uint256 id) internal view returns (Escrow storage e) {
        if (id >= _escrows.length) revert BadEscrow();
        e = _escrows[id];
    }

    // ----------------------------------------------------------------- create
    /// @notice Create an escrow. msg.sender is the payer. The milestone
    ///         amounts must be non-empty, match the condition hashes 1:1,
    ///         and each be > 0. The deadline must be in the future.
    function createEscrow(
        address payee,
        address token,
        uint256 deadline,
        uint256[] calldata milestoneAmounts,
        bytes32[] calldata conditionHashes
    ) external returns (uint256 id) {
        if (payee == address(0) || token == address(0)) revert ZeroAddress();
        if (token.code.length == 0) revert NotAContract();
        if (deadline <= block.timestamp) revert BadDeadline();
        if (
            milestoneAmounts.length == 0 ||
            milestoneAmounts.length != conditionHashes.length
        ) revert BadMilestones();

        uint256 total;
        for (uint256 i = 0; i < milestoneAmounts.length; ++i) {
            if (milestoneAmounts[i] == 0) revert ZeroAmount();
            total += milestoneAmounts[i];
        }

        id = _escrows.length;
        Escrow storage e = _escrows.push();
        e.payer = msg.sender;
        e.payee = payee;
        e.token = IERC20(token);
        e.totalAmount = total;
        e.deadline = deadline;
        e.status = Status.Created;
        e.milestoneAmounts = milestoneAmounts;
        e.conditionHashes = conditionHashes;
        e.milestoneApproved = new bool[](milestoneAmounts.length);
        e.milestoneReleased = new bool[](milestoneAmounts.length);

        bytes32 h = _commit(
            keccak256("ESCROW_CREATED"),
            abi.encode(id, msg.sender, payee, token, total, deadline)
        );
        emit EscrowCreated(id, msg.sender, payee, total, h);
    }

    // ---------------------------------------------------------------- deposit
    /// @notice Fund the escrow: pulls the full total from the payer via
    ///         transferFrom (the payer must have approved this contract).
    function deposit(uint256 id) external nonReentrant {
        Escrow storage e = _get(id);
        if (msg.sender != e.payer) revert NotPayer();
        if (e.status != Status.Created) revert BadStatus();

        e.status = Status.Funded;
        bytes32 h = _commit(keccak256("ESCROW_DEPOSIT"), abi.encode(id, e.totalAmount));
        if (!e.token.transferFrom(e.payer, address(this), e.totalAmount)) {
            revert TransferFailed();
        }
        emit EscrowDeposited(id, e.totalAmount, h);
    }

    // -------------------------------------------------------------- milestones
    /// @notice Payer signals that a milestone's condition is met. Required
    ///         before releaseMilestone (unless a dispute resolution moves
    ///         the funds instead).
    function approveMilestone(uint256 id, uint256 idx) external {
        Escrow storage e = _get(id);
        if (msg.sender != e.payer) revert NotPayer();
        if (e.status == Status.Disputed) revert IsDisputed();
        if (e.status != Status.Funded) revert BadStatus();
        if (idx >= e.milestoneAmounts.length) revert BadMilestone();
        if (e.milestoneReleased[idx]) revert AlreadyReleased();
        if (e.milestoneApproved[idx]) revert AlreadyApproved();

        e.milestoneApproved[idx] = true;
        bytes32 h = _commit(keccak256("MILESTONE_APPROVED"), abi.encode(id, idx));
        emit MilestoneApproved(id, idx, h);
    }

    /// @notice Release an approved milestone to the payee. Callable by the
    ///         payer, the payee, or a resolver — the approval is the gate,
    ///         not the caller. Blocked while disputed.
    function releaseMilestone(uint256 id, uint256 idx) external nonReentrant {
        Escrow storage e = _get(id);
        if (msg.sender != e.payer && msg.sender != e.payee && !isResolver(msg.sender)) {
            revert NotAuthorized();
        }
        if (e.status == Status.Disputed) revert IsDisputed();
        if (e.status != Status.Funded) revert BadStatus();
        if (idx >= e.milestoneAmounts.length) revert BadMilestone();
        if (e.milestoneReleased[idx]) revert AlreadyReleased();
        if (!e.milestoneApproved[idx]) revert NotApproved();

        uint256 amount = e.milestoneAmounts[idx];
        e.milestoneReleased[idx] = true;
        e.releasedAmount += amount;
        if (e.releasedAmount == e.totalAmount) e.status = Status.Closed;

        bytes32 h = _commit(keccak256("MILESTONE_RELEASED"), abi.encode(id, idx, amount));
        if (!e.token.transfer(e.payee, amount)) revert TransferFailed();
        emit MilestoneReleased(id, idx, amount, h);
    }

    // ---------------------------------------------------------------- dispute
    /// @notice Either party can dispute a funded escrow. From this moment
    ///         the funds are locked: only resolveDispute can move them.
    function dispute(uint256 id) external {
        Escrow storage e = _get(id);
        if (msg.sender != e.payer && msg.sender != e.payee) revert NotParty();
        if (e.status != Status.Funded) revert BadStatus();

        e.status = Status.Disputed;
        bytes32 h = _commit(keccak256("ESCROW_DISPUTED"), abi.encode(id, msg.sender));
        emit EscrowDisputed(id, msg.sender, h);
    }

    /// @notice Resolver-only settlement of a disputed escrow: `toPayee` of
    ///         the REMAINING funds (total minus already-released) goes to
    ///         the payee, the rest is refunded to the payer. Closes the
    ///         escrow. The split is committed to the audit chain.
    function resolveDispute(uint256 id, uint256 toPayee) external nonReentrant {
        Escrow storage e = _get(id);
        if (!isResolver(msg.sender)) revert NotResolver();
        if (e.status != Status.Disputed) revert NotDisputed();

        uint256 remaining = e.totalAmount - e.releasedAmount;
        if (toPayee > remaining) revert SplitExceedsRemaining();
        uint256 toPayer = remaining - toPayee;

        e.releasedAmount = e.totalAmount;
        e.status = Status.Closed;

        bytes32 h = _commit(keccak256("DISPUTE_RESOLVED"), abi.encode(id, toPayee, toPayer));
        if (toPayee > 0 && !e.token.transfer(e.payee, toPayee)) revert TransferFailed();
        if (toPayer > 0 && !e.token.transfer(e.payer, toPayer)) revert TransferFailed();
        emit DisputeResolved(id, toPayee, toPayer, h);
    }

    // ---------------------------------------------------------------- timeout
    /// @notice After the deadline, the payer reclaims all unreleased funds
    ///         from a funded, undisputed escrow. A disputed escrow is NOT
    ///         refundable here — the resolver path is the only exit, so a
    ///         payee cannot be timed out of a live dispute.
    function refundAfterTimeout(uint256 id) external nonReentrant {
        Escrow storage e = _get(id);
        if (msg.sender != e.payer) revert NotPayer();
        if (e.status == Status.Disputed) revert IsDisputed();
        if (e.status != Status.Funded) revert BadStatus();
        if (block.timestamp <= e.deadline) revert DeadlineNotReached();

        uint256 remaining = e.totalAmount - e.releasedAmount;
        e.releasedAmount = e.totalAmount;
        e.status = Status.Closed;

        bytes32 h = _commit(keccak256("ESCROW_REFUNDED"), abi.encode(id, remaining));
        if (remaining > 0 && !e.token.transfer(e.payer, remaining)) {
            revert TransferFailed();
        }
        emit EscrowRefunded(id, remaining, h);
    }

    /// @notice Cancel an escrow that was never funded. No funds move.
    function cancelUnfunded(uint256 id) external {
        Escrow storage e = _get(id);
        if (msg.sender != e.payer) revert NotPayer();
        if (e.status != Status.Created) revert BadStatus();

        e.status = Status.Closed;
        bytes32 h = _commit(keccak256("ESCROW_CANCELLED"), abi.encode(id));
        emit EscrowCancelled(id, h);
    }

    // ----------------------------------------------------------------- roles
    /// @notice Set/replace the guardian. Non-zero required: there is no
    ///         "clear guardian" operation, so a set guardian cannot be
    ///         silently removed; the unset state exists only before the
    ///         first set.
    function setGuardian(address g) external {
        if (msg.sender != owner) revert NotAuthorized();
        if (g == address(0)) revert ZeroAddress();
        bytes32 h = _commit(keccak256("GUARDIAN"), abi.encode(guardian, g));
        emit GuardianUpdated(guardian, g, h);
        guardian = g;
    }
}
