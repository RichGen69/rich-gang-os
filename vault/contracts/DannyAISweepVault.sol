// SPDX-License-Identifier: MIT
pragma solidity 0.8.24;

// ============================================================================
// DannyAISweepVault — COMPLETED version (Workstream B, Rich Gang OS)
//
// UNAUDITED — NOT DEPLOYED — NOT FOR REAL FUNDS without a professional
// security audit. Local EVM / simulation only.
//
// This is a completed version of the contract Richard pasted on 2026-10-23
// (verbatim paste + gap audit: ~/workspace/rich_gang_ai/docs/
// PASTE_NATS_ROOM_VAULT_2026-10-23.md and GAP_AUDIT_NATS_ROOM_VAULT_2026-10-23.md).
// Changes vs the pasted original are listed in README.md. Summary:
//   * D1 _commit hash-chain scheme KEPT verbatim in substance (verified real).
//   * Guardian settable in the constructor AND via an approved
//     GuardianChange proposal; an unset guardian is an explicit,
//     queryable state (guardianSet()).
//   * `paused` (owner operational pause) and `halted` (sticky emergency
//     latch) are separate. Halt history is append-only and is NEVER erased:
//     lifting either stop requires an approved proposal (Unpause /
//     ClearHalt classes), and both preserve the recorded history.
//   * agentSpend keeps the 50 USDC per-tx cap and gains a rolling-24h
//     daily spend cap (owner-configurable inside hard bounds) on top of the
//     pre-existing lifetime totalSpent counter.
//   * checkAndSweep is RESTRICTED to owner / agent / guardian (funds still
//     only ever go to the owner). An earlier draft kept it permissionless;
//     Richard's "fix all that" directive overrode that decision.
//   * HUMAN APPROVAL (two-step proposals): the approval-required classes —
//     spends/sweeps above the base per-tx cap, cap changes, agent-key
//     rotation, guardian changes, and halt LIFTS (unpause / clearHalt) —
//     cannot execute directly. They go: propose (agent or owner) → approve
//     (OWNER = the human, only) → execute (proposer or owner, exactly
//     once, of the STORED parameters, before a block expiry). Small spends
//     within the base cap, pause(), and emergencyHalt stay immediate —
//     imposing a stop never waits for approval; lifting one always does.
//   * Rolling-window pruning: expired spend entries are DELETED from
//     storage on each new spend and via pruneSpendWindow()
//     (see _pruneSpendWindow for the safety argument) — the old
//     head-pointer-only skip never freed storage.
// ============================================================================

interface IERC20 {
    function transfer(address recipient, uint256 amount) external returns (bool);
    function balanceOf(address account) external view returns (uint256);
}

contract DannyAISweepVault {
    // ------------------------------------------------------------------ roles
    address public immutable owner;
    address public dannyAgentKey;
    /// @notice Emergency-halt guardian. address(0) means EXPLICITLY UNSET:
    ///         no guardian exists and halt-by-guardian is unavailable until
    ///         the owner sets one (constructor argument or GuardianChange proposal).
    ///         This state is intentional and queryable via guardianSet() —
    ///         it is never silently implied to be active.
    address public guardian;
    IERC20 public immutable usdc;

    // -------------------------------------------------------------- constants
    uint256 public constant SWEEP_THRESHOLD = 500 * 10 ** 6;
    uint256 public constant MAX_SINGLE_SPEND = 50 * 10 ** 6;

    /// @notice Rolling-24h agent spend cap: hard bounds and default.
    ///         The owner may configure dailySpendCap only inside
    ///         [DAILY_CAP_HARD_MIN, DAILY_CAP_HARD_MAX].
    ///         MIN equals one maximum single spend (a cap below that would
    ///         make agentSpend unusable); MAX is a hard ceiling no owner
    ///         call can exceed (20x the per-tx cap, 2x the sweep threshold).
    uint256 public constant DAILY_CAP_HARD_MIN = 50 * 10 ** 6;
    uint256 public constant DAILY_CAP_HARD_MAX = 1_000 * 10 ** 6;
    uint256 public constant DAILY_CAP_DEFAULT = 200 * 10 ** 6;
    uint256 public constant SPEND_WINDOW = 24 hours;

    /// @notice Proposal lifetime in blocks (~24h at 12s/block). An
    ///         unapproved or unexecuted proposal past this block is dead:
    ///         expiry means DENIED, never auto-approved.
    uint256 public constant PROPOSAL_TTL_BLOCKS = 7200;

    // ------------------------------------------------------------------ state
    /// @notice Owner operational pause. Cleared only by an approved Unpause proposal.
    bool public paused;
    /// @notice Sticky emergency-halt latch. Set by emergencyHalt(), released
    ///         ONLY by an approved ClearHalt proposal. Unpause never touches it.
    bool public halted;
    bool private _locked;

    bytes32 public chainHash;
    uint256 public eventCount;
    uint256 public totalSwept;
    uint256 public totalSpent; // lifetime agent spend — never resets
    uint256 public dailySpendCap;

    // Halt history — append-only, NEVER cleared by unpause or clearHalt.
    /// @notice Reason of the most recent halt (bytes32(0) if never halted).
    bytes32 public haltReason;
    /// @notice Timestamp of the most recent halt (0 if never halted).
    uint256 public haltedAt;
    /// @notice Total number of halts ever recorded.
    uint256 public haltCount;

    struct HaltRecord {
        address by;
        bytes32 reason;
        uint256 at;
    }

    /// @notice Every halt ever recorded, in order. haltRecords.length == haltCount.
    HaltRecord[] public haltRecords;

    // Rolling-24h spend window (true rolling window, not a calendar day):
    // each spend is timestamped; spends older than SPEND_WINDOW stop counting.
    uint256[] private _spendTimes;
    uint256[] private _spendAmounts;
    uint256 private _spendHead; // first not-yet-pruned entry

    // ------------------------------------------------- human approval (2-step)
    /// @notice Approval-required action classes. Execution of any of these
    ///         requires a proposal the OWNER has approved (see propose /
    ///         approveProposal / executeProposal).
    enum ProposalKind {
        SpendAboveCap, // payload: abi.encode(address recipient, uint256 amount), amount > MAX_SINGLE_SPEND
        SweepAboveCap, // payload: abi.encode(uint256 amount), amount > MAX_SINGLE_SPEND (partial sweep to owner)
        CapChange, //     payload: abi.encode(uint256 newCap), inside hard bounds
        KeyRotation, //   payload: abi.encode(address newAgentKey), non-zero
        GuardianChange, // payload: abi.encode(address newGuardian), non-zero
        Unpause, //       payload: empty
        ClearHalt //      payload: empty
    }

    struct Proposal {
        ProposalKind kind;
        address proposer;
        bytes payload; // the EXACT parameters; execution uses only these
        bytes32 paramsHash; // keccak256(abi.encode(kind, payload)) — the approval binds to this
        uint256 expiresAtBlock;
        bool approved;
        bool executed;
        bool rejected;
    }

    Proposal[] private _proposals;

    // ----------------------------------------------------------------- events
    event SweptToOwner(address indexed owner, uint256 amount, bytes32 indexed eventHash);
    event AgentSpent(address indexed recipient, uint256 amount, bytes32 indexed eventHash);
    event AgentKeyUpdated(address indexed oldKey, address indexed newKey, bytes32 indexed eventHash);
    event PausedState(bool paused, bytes32 indexed eventHash);
    event TokenRescued(address indexed token, address indexed to, uint256 amount, bytes32 indexed eventHash);
    event GuardianUpdated(address indexed oldGuardian, address indexed newGuardian, bytes32 indexed eventHash);
    event EmergencyHalted(address indexed by, bytes32 reason, uint256 at, bytes32 indexed eventHash);
    event HaltCleared(address indexed by, uint256 haltCountPreserved, bytes32 indexed eventHash);
    event DailySpendCapUpdated(uint256 oldCap, uint256 newCap, bytes32 indexed eventHash);
    event ProposalCreated(uint256 indexed id, ProposalKind kind, address indexed proposer, bytes32 paramsHash, uint256 expiresAtBlock, bytes32 indexed eventHash);
    event ProposalApproved(uint256 indexed id, bytes32 paramsHash, bytes32 indexed eventHash);
    event ProposalRejected(uint256 indexed id, bytes32 paramsHash, bytes32 indexed eventHash);
    event ProposalExecuted(uint256 indexed id, ProposalKind kind, bytes32 paramsHash, bytes32 indexed eventHash);

    // ----------------------------------------------------------------- errors
    error NotAuthorized();
    error ExceedsSpendLimit();
    error ExceedsDailyCap();
    error DailyCapOutOfBounds();
    error InsufficientBalance();
    error TransferFailed();
    error BelowThreshold();
    error ZeroAddress();
    error ZeroAmount();
    error NotAContract();
    error IsPaused();
    error IsHalted();
    error NotPaused();
    error NotHalted();
    error AlreadyPaused();
    error AlreadyHalted();
    error Reentrancy();
    error MalformedPayload();
    error ProposalNotFound();
    error ProposalFinal();
    error ProposalExpired();
    error ProposalNotApproved();
    error ProposalAlreadyExecuted();
    error ProposalWasRejected();

    // -------------------------------------------------------------- modifiers
    modifier onlyOwner() {
        if (msg.sender != owner) revert NotAuthorized();
        _;
    }

    modifier onlyAgentOrOwner() {
        if (msg.sender != dannyAgentKey && msg.sender != owner) revert NotAuthorized();
        _;
    }

    modifier onlyOwnerAgentOrGuardian() {
        if (msg.sender != owner && msg.sender != dannyAgentKey && msg.sender != guardian) {
            revert NotAuthorized();
        }
        _;
    }

    modifier nonReentrant() {
        if (_locked) revert Reentrancy();
        _locked = true;
        _;
        _locked = false;
    }

    /// @notice Operational gate for fund-moving functions: blocked by EITHER
    ///         the operational pause OR the sticky halt latch.
    modifier whenNotBlocked() {
        if (halted) revert IsHalted();
        if (paused) revert IsPaused();
        _;
    }

    // ------------------------------------------------------------ constructor
    /// @param _usdc         USDC token contract (must be a contract, non-zero).
    /// @param _dannyAgentKey Hot agent key (non-zero).
    /// @param _guardian     Optional guardian. MAY be address(0), which means
    ///                      "guardian explicitly unset" — see guardianSet().
    ///                      If non-zero, the guardian is active from deploy
    ///                      and a GuardianUpdated event is committed to the
    ///                      audit chain in the constructor.
    constructor(address _usdc, address _dannyAgentKey, address _guardian) {
        if (_usdc == address(0) || _dannyAgentKey == address(0)) revert ZeroAddress();
        if (_usdc.code.length == 0) revert NotAContract();
        owner = msg.sender;
        usdc = IERC20(_usdc);
        dannyAgentKey = _dannyAgentKey;
        dailySpendCap = DAILY_CAP_DEFAULT;
        if (_guardian != address(0)) {
            guardian = _guardian;
            bytes32 h = _commit(keccak256("GUARDIAN"), abi.encode(address(0), _guardian));
            emit GuardianUpdated(address(0), _guardian, h);
        }
    }

    // ------------------------------------------------------------ audit chain
    /// D1 FIX (kept from the pasted original — verified real by the gap
    /// audit): the dynamic payload is hashed separately (keccak256(payload))
    /// and every field is abi.encode'd, which removes the abi.encodePacked
    /// field-boundary collision. Note (from the audit): block.number /
    /// block.timestamp are public, predictable values — this chain orders
    /// events and detects tampering with the recorded sequence; it is not a
    /// commitment scheme and does not by itself prove who authorized an
    /// event beyond the emitting transaction.
    function _commit(bytes32 kind, bytes memory payload) internal returns (bytes32 h) {
        h = keccak256(
            abi.encode(chainHash, kind, keccak256(payload), block.number, block.timestamp)
        );
        chainHash = h;
        eventCount += 1;
    }

    // ------------------------------------------------------------------ views
    function sweepable() public view returns (uint256) {
        uint256 bal = usdc.balanceOf(address(this));
        return bal >= SWEEP_THRESHOLD ? bal : 0;
    }

    /// @notice True iff a guardian is currently set. False is an explicit,
    ///         supported state (guardian unset), not an error.
    function guardianSet() public view returns (bool) {
        return guardian != address(0);
    }

    /// @notice USDC spent by the agent in the trailing 24 hours (rolling).
    function spentInLast24h() public view returns (uint256 total) {
        uint256 cutoff = block.timestamp > SPEND_WINDOW ? block.timestamp - SPEND_WINDOW : 0;
        uint256 len = _spendTimes.length;
        for (uint256 i = _spendHead; i < len; ++i) {
            if (_spendTimes[i] > cutoff) total += _spendAmounts[i];
        }
    }

    /// @notice Rolling-window storage state: (stored array length, head
    ///         index of the first live entry, live entries in the window).
    ///         Pruning frees slots but never shortens the array, so
    ///         `stored` only grows; `live` is what cap accounting reads.
    function spendWindowStats()
        external
        view
        returns (uint256 stored, uint256 head, uint256 live)
    {
        stored = _spendTimes.length;
        head = _spendHead;
        live = stored > head ? stored - head : 0;
    }

    /// @notice One stored window entry. A PRUNED entry reads (0, 0) — the
    ///         slot was freed. Reverts (array panic) past the stored length.
    function spendWindowEntry(uint256 index)
        external
        view
        returns (uint256 time, uint256 amount)
    {
        time = _spendTimes[index];
        amount = _spendAmounts[index];
    }

    function vaultState()
        external
        view
        returns (
            uint256 balance,
            uint256 sweepableAmount,
            uint256 threshold,
            uint256 maxSpend,
            bool isPaused,
            bool isHalted,
            uint256 dailyCap,
            uint256 spentLast24h
        )
    {
        balance = usdc.balanceOf(address(this));
        sweepableAmount = balance >= SWEEP_THRESHOLD ? balance : 0;
        threshold = SWEEP_THRESHOLD;
        maxSpend = MAX_SINGLE_SPEND;
        isPaused = paused;
        isHalted = halted;
        dailyCap = dailySpendCap;
        spentLast24h = spentInLast24h();
    }

    /// @notice Audit view. isPaused and isHalted are DISTINCT fields (the
    ///         original conflated them: it returned isHalted = paused).
    ///         lastHaltReason / lastHaltedAt / haltCount are historical and
    ///         are never cleared by unpause or clearHalt.
    function auditState()
        external
        view
        returns (
            bytes32 chain,
            uint256 events,
            uint256 sweptTotal,
            uint256 spentTotal,
            bool isPaused,
            bool isHalted,
            uint256 halts,
            bytes32 lastHaltReason,
            uint256 lastHaltedAt
        )
    {
        chain = chainHash;
        events = eventCount;
        sweptTotal = totalSwept;
        spentTotal = totalSpent;
        isPaused = paused;
        isHalted = halted;
        halts = haltCount;
        lastHaltReason = haltReason;
        lastHaltedAt = haltedAt;
    }

    // ------------------------------------------------------------------ sweep
    /// @notice Standard sweep: full balance to the owner once the balance
    ///         reaches SWEEP_THRESHOLD. RESTRICTED to owner / agent /
    ///         guardian (funds only ever go to the immutable `owner`, so
    ///         restriction costs no safety property and removes strangers'
    ///         ability to force sweep timing). For a partial sweep ABOVE
    ///         the base cap, see the SweepAboveCap proposal class.
    function checkAndSweep()
        external
        onlyOwnerAgentOrGuardian
        nonReentrant
        whenNotBlocked
        returns (uint256 swept)
    {
        swept = usdc.balanceOf(address(this));
        if (swept < SWEEP_THRESHOLD) revert BelowThreshold();
        totalSwept += swept;
        bytes32 h = _commit(keccak256("SWEEP"), abi.encode(owner, swept));
        if (!usdc.transfer(owner, swept)) revert TransferFailed();
        emit SweptToOwner(owner, swept, h);
    }

    // ------------------------------------------------------------------ spend
    function agentSpend(address recipient, uint256 amount)
        external
        onlyAgentOrOwner
        nonReentrant
        whenNotBlocked
    {
        if (recipient == address(0)) revert ZeroAddress();
        if (amount == 0) revert ZeroAmount();
        if (amount > MAX_SINGLE_SPEND) revert ExceedsSpendLimit();
        if (spentInLast24h() + amount > dailySpendCap) revert ExceedsDailyCap();
        if (usdc.balanceOf(address(this)) < amount) revert InsufficientBalance();

        // Effects before interaction.
        totalSpent += amount;
        _recordSpend(amount);
        bytes32 h = _commit(keccak256("SPEND"), abi.encode(recipient, amount));
        if (!usdc.transfer(recipient, amount)) revert TransferFailed();
        emit AgentSpent(recipient, amount, h);
    }

    // ------------------------------------------------------- rolling window
    /// @notice Delete every window entry already outside the trailing
    ///         24h window (timestamp <= cutoff) and advance the head past
    ///         them. SAFETY: a pruned entry is, by construction, already
    ///         excluded from spentInLast24h() (that view sums only
    ///         entries with time > cutoff, from the head onward), so
    ///         pruning CANNOT change cap accounting — it frees storage
    ///         only. It runs inside _recordSpend (on each new spend, so
    ///         the window is compacted exactly when a new entry is added)
    ///         and via pruneSpendWindow() (explicit, agent/owner, so a
    ///         stale backlog can be cleared in its own transaction
    ///         instead of being charged to the next spend). It adds no
    ///         new unbounded loop: the head-advance scan already visited
    ///         every expired entry on each record; pruning only adds
    ///         `delete` of those same slots. It cannot be griefed into
    ///         skipping a cap check: cap checks read the live window
    ///         before _recordSpend runs, and pruning touches no live
    ///         entry. Pruning commits nothing to the audit chain — it is
    ///         storage housekeeping, not an economic state change.
    ///         (Fix 2026-11-14, Richard-delegated, reversible on his word;
    ///         see AUDIT_READINESS.md §7/§8.)
    function _pruneSpendWindow() internal {
        uint256 cutoff = block.timestamp > SPEND_WINDOW ? block.timestamp - SPEND_WINDOW : 0;
        while (_spendHead < _spendTimes.length && _spendTimes[_spendHead] <= cutoff) {
            delete _spendTimes[_spendHead];
            delete _spendAmounts[_spendHead];
            ++_spendHead;
        }
    }

    /// @notice Explicit window prune (agent/owner). Deletes only entries
    ///         already outside the 24h window; cap accounting is
    ///         unaffected (see _pruneSpendWindow). Callable while paused
    ///         or halted: pruning moves no funds and changes no gate.
    function pruneSpendWindow() external onlyAgentOrOwner {
        _pruneSpendWindow();
    }

    function _recordSpend(uint256 amount) internal {
        _pruneSpendWindow();
        _spendTimes.push(block.timestamp);
        _spendAmounts.push(amount);
    }

    /// @notice Internal: apply a new rolling-24h cap (hard-bounded).
    ///         Reachable ONLY through an approved CapChange proposal.
    function _applyDailySpendCap(uint256 newCap) internal {
        if (newCap < DAILY_CAP_HARD_MIN || newCap > DAILY_CAP_HARD_MAX) {
            revert DailyCapOutOfBounds();
        }
        uint256 old = dailySpendCap;
        dailySpendCap = newCap;
        bytes32 h = _commit(keccak256("DAILY_CAP"), abi.encode(old, newCap));
        emit DailySpendCapUpdated(old, newCap, h);
    }

    // ------------------------------------------------------------ key / roles
    /// @notice Internal: rotate the agent key. Reachable ONLY through an
    ///         approved KeyRotation proposal.
    function _applyAgentKey(address newAgentKey) internal {
        if (newAgentKey == address(0)) revert ZeroAddress();
        bytes32 h = _commit(keccak256("ROTATE"), abi.encode(dannyAgentKey, newAgentKey));
        emit AgentKeyUpdated(dannyAgentKey, newAgentKey, h);
        dannyAgentKey = newAgentKey;
    }

    /// @notice Internal: set/replace the guardian. Reachable ONLY through
    ///         an approved GuardianChange proposal (or the constructor).
    ///         Non-zero required: there is no "clear guardian" operation, so
    ///         a set guardian cannot be silently removed — the unset state
    ///         exists only before the first set.
    function _applyGuardian(address g) internal {
        if (g == address(0)) revert ZeroAddress();
        bytes32 h = _commit(keccak256("GUARDIAN"), abi.encode(guardian, g));
        emit GuardianUpdated(guardian, g, h);
        guardian = g;
    }

    // ------------------------------------------------------- pause / halt
    /// @notice Halt policy (documented, test-covered): emergencyHalt may be
    ///         called by the OWNER, the GUARDIAN (if set), or the AGENT KEY.
    ///         Rationale for keeping the agent key: a compromised/hot agent
    ///         that detects its own compromise must be able to stop itself
    ///         immediately; the residual risk is denial-of-service only —
    ///         the agent cannot move funds by halting, and only the owner
    ///         can release the latch (clearHalt). Setting the latch also
    ///         sets the operational pause so vaultState readers that only
    ///         look at `paused` still see a stopped vault.
    function emergencyHalt(bytes32 reason) external {
        if (msg.sender != owner && msg.sender != dannyAgentKey && msg.sender != guardian) {
            revert NotAuthorized();
        }
        // A zero-address caller can never equal an unset guardian: msg.sender
        // is never address(0) in a real call, and the check above already
        // rejects anyone who is not owner/agent/a *set* guardian.
        if (halted) revert AlreadyHalted();
        halted = true;
        paused = true;
        haltReason = reason;
        haltedAt = block.timestamp;
        haltCount += 1;
        haltRecords.push(HaltRecord({by: msg.sender, reason: reason, at: block.timestamp}));
        bytes32 h = _commit(keccak256("EMERGENCY_HALT"), abi.encode(msg.sender, reason));
        emit EmergencyHalted(msg.sender, reason, block.timestamp, h);
    }

    function pause() external onlyOwner {
        if (paused) revert AlreadyPaused();
        paused = true;
        bytes32 h = _commit(keccak256("PAUSE"), abi.encode(true));
        emit PausedState(true, h);
    }

    /// @notice Internal: clear ONLY the operational pause. Reachable ONLY
    ///         through an approved Unpause proposal (lifting a stop is an
    ///         approval-required class; imposing one never is). It never
    ///         touches the halt latch and never erases halt history
    ///         (haltReason, haltedAt, haltCount, haltRecords all survive).
    ///         If the vault is halted, fund-moving functions stay blocked
    ///         until an approved ClearHalt proposal executes.
    function _applyUnpause() internal {
        if (!paused) revert NotPaused();
        paused = false;
        bytes32 h = _commit(keccak256("PAUSE"), abi.encode(false));
        emit PausedState(false, h);
    }

    /// @notice Internal: release the emergency halt latch. Reachable ONLY
    ///         through an approved ClearHalt proposal. The recorded history
    ///         (haltCount, last reason/time, haltRecords) is preserved —
    ///         clearing is a state change, not an erasure.
    function _applyClearHalt() internal {
        if (!halted) revert NotHalted();
        halted = false;
        bytes32 h = _commit(keccak256("CLEAR_HALT"), abi.encode(msg.sender, haltCount));
        emit HaltCleared(msg.sender, haltCount, h);
    }

    // --------------------------------------------- human approval: proposals
    function proposalCount() public view returns (uint256) {
        return _proposals.length;
    }

    function proposalState(uint256 id)
        external
        view
        returns (
            ProposalKind kind,
            address proposer,
            bytes32 paramsHash,
            uint256 expiresAtBlock,
            bool approved,
            bool executed,
            bool rejected,
            bool expired
        )
    {
        if (id >= _proposals.length) revert ProposalNotFound();
        Proposal storage p = _proposals[id];
        return (
            p.kind,
            p.proposer,
            p.paramsHash,
            p.expiresAtBlock,
            p.approved,
            p.executed,
            p.rejected,
            block.number > p.expiresAtBlock && !p.executed
        );
    }

    function proposalPayload(uint256 id) external view returns (bytes memory) {
        if (id >= _proposals.length) revert ProposalNotFound();
        return _proposals[id].payload;
    }

    /// @notice Step 1 — propose an approval-required action. Agent or
    ///         owner. The payload is validated NOW so an approval can never
    ///         attach to parameters that would be invalid at execution,
    ///         and it is the payload — hashed into paramsHash — that any
    ///         later approval binds to.
    function propose(ProposalKind kind, bytes calldata payload)
        external
        onlyAgentOrOwner
        returns (uint256 id)
    {
        _validateProposalPayload(kind, payload);
        id = _proposals.length;
        bytes32 paramsHash = keccak256(abi.encode(kind, payload));
        uint256 expiresAtBlock = block.number + PROPOSAL_TTL_BLOCKS;
        _proposals.push(
            Proposal({
                kind: kind,
                proposer: msg.sender,
                payload: payload,
                paramsHash: paramsHash,
                expiresAtBlock: expiresAtBlock,
                approved: false,
                executed: false,
                rejected: false
            })
        );
        bytes32 h = _commit(keccak256("PROPOSE"), abi.encode(id, kind, paramsHash));
        emit ProposalCreated(id, kind, msg.sender, paramsHash, expiresAtBlock, h);
    }

    /// @notice Step 2 — the HUMAN (owner) approves. Only the owner; an
    ///         agent can never approve its own request (on-chain mirror of
    ///         the Room's operator-key rule). Decisions are final.
    function approveProposal(uint256 id) external onlyOwner {
        Proposal storage p = _getProposal(id);
        if (p.rejected || p.executed || p.approved) revert ProposalFinal();
        if (block.number > p.expiresAtBlock) revert ProposalExpired();
        p.approved = true;
        bytes32 h = _commit(keccak256("APPROVE"), abi.encode(id, p.paramsHash));
        emit ProposalApproved(id, p.paramsHash, h);
    }

    /// @notice The HUMAN rejects. Final: a rejected proposal can never be
    ///         approved or executed afterwards.
    function rejectProposal(uint256 id) external onlyOwner {
        Proposal storage p = _getProposal(id);
        if (p.rejected || p.executed || p.approved) revert ProposalFinal();
        if (block.number > p.expiresAtBlock) revert ProposalExpired();
        p.rejected = true;
        bytes32 h = _commit(keccak256("REJECT"), abi.encode(id, p.paramsHash));
        emit ProposalRejected(id, p.paramsHash, h);
    }

    /// @notice Step 3 — execute an approved proposal, exactly once, using
    ///         ONLY the stored payload (callers supply no parameters, so
    ///         the executed action cannot differ from the approved one).
    ///         Caller: the proposer or the owner.
    function executeProposal(uint256 id) external nonReentrant {
        Proposal storage p = _getProposal(id);
        if (msg.sender != p.proposer && msg.sender != owner) revert NotAuthorized();
        if (p.rejected) revert ProposalWasRejected();
        if (p.executed) revert ProposalAlreadyExecuted();
        if (!p.approved) revert ProposalNotApproved();
        if (block.number > p.expiresAtBlock) revert ProposalExpired();
        p.executed = true; // consumed BEFORE effects: single-use even on failure paths below that revert (tx rolls back as a whole; a successful execution can never repeat)

        if (p.kind == ProposalKind.SpendAboveCap) {
            (address recipient, uint256 amount) = abi.decode(p.payload, (address, uint256));
            if (halted) revert IsHalted();
            if (paused) revert IsPaused();
            if (usdc.balanceOf(address(this)) < amount) revert InsufficientBalance();
            totalSpent += amount; // lifetime counter counts approved large spends; the human approval replaces the per-tx/daily caps for this class
            bytes32 h = _commit(keccak256("SPEND_APPROVED"), abi.encode(recipient, amount));
            if (!usdc.transfer(recipient, amount)) revert TransferFailed();
            emit AgentSpent(recipient, amount, h);
        } else if (p.kind == ProposalKind.SweepAboveCap) {
            uint256 amount = abi.decode(p.payload, (uint256));
            if (halted) revert IsHalted();
            if (paused) revert IsPaused();
            if (usdc.balanceOf(address(this)) < amount) revert InsufficientBalance();
            totalSwept += amount;
            bytes32 h = _commit(keccak256("SWEEP_APPROVED"), abi.encode(owner, amount));
            if (!usdc.transfer(owner, amount)) revert TransferFailed();
            emit SweptToOwner(owner, amount, h);
        } else if (p.kind == ProposalKind.CapChange) {
            _applyDailySpendCap(abi.decode(p.payload, (uint256)));
        } else if (p.kind == ProposalKind.KeyRotation) {
            _applyAgentKey(abi.decode(p.payload, (address)));
        } else if (p.kind == ProposalKind.GuardianChange) {
            _applyGuardian(abi.decode(p.payload, (address)));
        } else if (p.kind == ProposalKind.Unpause) {
            _applyUnpause();
        } else if (p.kind == ProposalKind.ClearHalt) {
            _applyClearHalt();
        }

        bytes32 h = _commit(keccak256("EXECUTE"), abi.encode(id, p.paramsHash));
        emit ProposalExecuted(id, p.kind, p.paramsHash, h);
    }

    function _getProposal(uint256 id) internal view returns (Proposal storage p) {
        if (id >= _proposals.length) revert ProposalNotFound();
        p = _proposals[id];
    }

    function _validateProposalPayload(ProposalKind kind, bytes calldata payload) internal pure {
        if (kind == ProposalKind.SpendAboveCap) {
            (address recipient, uint256 amount) = abi.decode(payload, (address, uint256));
            if (recipient == address(0)) revert ZeroAddress();
            if (amount == 0) revert ZeroAmount();
            if (amount <= MAX_SINGLE_SPEND) revert MalformedPayload(); // not above the cap: use agentSpend
        } else if (kind == ProposalKind.SweepAboveCap) {
            uint256 amount = abi.decode(payload, (uint256));
            if (amount <= MAX_SINGLE_SPEND) revert MalformedPayload();
        } else if (kind == ProposalKind.CapChange) {
            uint256 newCap = abi.decode(payload, (uint256));
            if (newCap < DAILY_CAP_HARD_MIN || newCap > DAILY_CAP_HARD_MAX) {
                revert DailyCapOutOfBounds();
            }
        } else if (kind == ProposalKind.KeyRotation) {
            if (abi.decode(payload, (address)) == address(0)) revert ZeroAddress();
        } else if (kind == ProposalKind.GuardianChange) {
            if (abi.decode(payload, (address)) == address(0)) revert ZeroAddress();
        } else {
            // Unpause / ClearHalt carry no parameters.
            if (payload.length != 0) revert MalformedPayload();
        }
    }

    // ----------------------------------------------------------------- rescue
    /// @notice Owner rescue for tokens sent to the vault by mistake.
    ///         The vault's own USDC can NEVER be rescued through this path.
    function rescueToken(address token, address to, uint256 amount)
        external
        onlyOwner
        nonReentrant
    {
        if (to == address(0)) revert ZeroAddress();
        if (token == address(usdc)) revert NotAuthorized();
        if (token.code.length == 0) revert NotAContract();
        bytes32 h = _commit(keccak256("RESCUE"), abi.encode(token, to, amount));
        if (!IERC20(token).transfer(to, amount)) revert TransferFailed();
        emit TokenRescued(token, to, amount, h);
    }
}
