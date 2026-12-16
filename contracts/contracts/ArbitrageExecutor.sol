// SPDX-License-Identifier: MIT
pragma solidity 0.8.24;

// ============================================================================
// ArbitrageExecutor — cross-venue trade executor with HARD risk limits.
//
// UNAUDITED — NOT DEPLOYED — NOT FOR REAL FUNDS without a professional
// security audit. Local EVM / simulation only.
//
// Structure (mirrors DannyAISweepVault's role model and audit scheme):
//   * owner (immutable) + rotatable agent key + optional guardian.
//   * Trades may run ONLY between allowlisted tokens and ONLY through a
//     venue with a configured adapter contract (venueAdapters). There is
//     deliberately no fallback path: if no adapter is configured for a
//     venue, execution is REFUSED (NoAdapterConfigured). No real venue
//     adapter exists in this environment — the only adapter anywhere in
//     this tree is LocalTestAdapter, a local test fixture — so no real
//     execution is possible here by construction.
//   * Per-trade cap (hard constant) + rolling-24h daily cap
//     (owner-configurable inside hard bounds) apply to every trade.
//   * Preflight runs before any transfer: halt/pause state, zero checks,
//     token allowlists, adapter presence, cap headroom, executor balance.
//     Allowance is handled atomically inside executeTrade: the executor
//     approves the adapter for exactly amountIn in the same transaction,
//     so a trade never depends on a stale standing approval.
//   * paused (operational) and halted (sticky emergency latch) are
//     separate; halt history is append-only and unpause() never erases it.
//   * Every state-changing event is committed to a hash-chained audit log
//     (_commit — same D1 scheme as DannyAISweepVault).
//   * HUMAN APPROVAL (two-step proposals, same shape as the vault):
//     token allowlist, venue adapter, daily-cap, agent-key, guardian
//     changes, and halt LIFTS (unpause / clearHalt) have NO direct
//     execution path. They go: propose (agent or owner) → approve
//     (OWNER = the human, only) → execute (proposer or owner, exactly
//     once, of the STORED parameters, before a 7200-block expiry).
//     The agent key can NEVER approve a proposal. What stays IMMEDIATE
//     (no proposal), exactly as in the vault: pause() and emergencyHalt
//     — imposing a stop never waits for approval; lifting one always
//     does. (Fix 2026-11-14, Richard-delegated, reversible on his word:
//     aligns the executor's admin posture with the vault's; see
//     AUDIT_READINESS.md §2/§7.)
//   * Rolling-window pruning: expired trade entries are DELETED from
//     storage (see _pruneTradeWindow), not just skipped — see the
//     comment there for the safety argument.
//
// Caps are denominated in RAW UNITS of tokenIn. Token decimals differ in
// the real world; a production deployment would need per-token cap
// configuration. That is out of scope here and stated plainly because
// this contract is not for production use.
// ============================================================================

interface IERC20 {
    function transfer(address recipient, uint256 amount) external returns (bool);
    function approve(address spender, uint256 amount) external returns (bool);
    function balanceOf(address account) external view returns (uint256);
    function allowance(address owner, address spender) external view returns (uint256);
}

interface IExecutorAdapter {
    function swap(address tokenIn, address tokenOut, uint256 amountIn)
        external
        returns (uint256 amountOut);
}

contract ArbitrageExecutor {
    // ------------------------------------------------------------------ roles
    address public immutable owner;
    address public agentKey;
    /// @notice Emergency-halt guardian. address(0) means EXPLICITLY UNSET.
    address public guardian;

    // -------------------------------------------------------------- constants
    /// @notice Hard per-trade cap in raw tokenIn units. No call can raise it.
    uint256 public constant MAX_SINGLE_TRADE = 1_000 * 10 ** 6;
    uint256 public constant DAILY_CAP_HARD_MIN = 1_000 * 10 ** 6;
    uint256 public constant DAILY_CAP_HARD_MAX = 10_000 * 10 ** 6;
    uint256 public constant DAILY_CAP_DEFAULT = 5_000 * 10 ** 6;
    uint256 public constant TRADE_WINDOW = 24 hours;

    /// @notice Proposal lifetime in blocks (~24h at 12s/block). An
    ///         unapproved or unexecuted proposal past this block is dead:
    ///         expiry means DENIED, never auto-approved.
    uint256 public constant PROPOSAL_TTL_BLOCKS = 7200;

    // ------------------------------------------------------------------ state
    bool public paused;
    bool public halted; // sticky latch — see emergencyHalt / clearHalt
    bool private _locked;

    bytes32 public chainHash;
    uint256 public eventCount;
    uint256 public totalTrades;
    uint256 public totalVolumeIn; // lifetime tokenIn volume (raw units, mixed tokens — audit trail only)
    uint256 public dailyTradeCap;

    bytes32 public haltReason;
    uint256 public haltedAt;
    uint256 public haltCount;

    struct HaltRecord {
        address by;
        bytes32 reason;
        uint256 at;
    }

    HaltRecord[] public haltRecords;

    mapping(address => bool) public tokenAllowed;
    /// @notice venue id (an address chosen by the owner) → adapter contract.
    ///         address(0) = NO ADAPTER CONFIGURED → execution refused.
    mapping(address => address) public venueAdapters;

    // Rolling-24h trade window (same pattern as the vault's spend window).
    uint256[] private _tradeTimes;
    uint256[] private _tradeAmounts;
    uint256 private _tradeHead;

    // ------------------------------------------------- human approval (2-step)
    /// @notice Approval-required action classes. Execution of any of these
    ///         requires a proposal the OWNER has approved (see propose /
    ///         approveProposal / executeProposal). Same shape as
    ///         DannyAISweepVault.ProposalKind; the vault has no
    ///         TokenAllowlist / VenueAdapter classes (no allowlist or
    ///         venue concept), so those two are executor-only.
    enum ProposalKind {
        TokenAllowlist, // payload: abi.encode(address token, bool allowed)
        VenueAdapter, //   payload: abi.encode(address venue, address adapter), adapter zero = REMOVE
        CapChange, //      payload: abi.encode(uint256 newCap), inside hard bounds
        KeyRotation, //    payload: abi.encode(address newAgentKey), non-zero
        GuardianChange, // payload: abi.encode(address newGuardian), non-zero
        Unpause, //        payload: empty
        ClearHalt //       payload: empty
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
    event TradeExecuted(address indexed tokenIn, address indexed tokenOut, address indexed venue, uint256 amountIn, uint256 amountOut, bytes32 eventHash);
    event TokenAllowlistUpdated(address indexed token, bool allowed, bytes32 eventHash);
    event VenueAdapterUpdated(address indexed venue, address indexed adapter, bytes32 eventHash);
    event AgentKeyUpdated(address indexed oldKey, address indexed newKey, bytes32 eventHash);
    event GuardianUpdated(address indexed oldGuardian, address indexed newGuardian, bytes32 eventHash);
    event EmergencyHalted(address indexed by, bytes32 reason, uint256 at, bytes32 eventHash);
    event HaltCleared(address indexed by, uint256 haltCountPreserved, bytes32 eventHash);
    event PausedState(bool paused, bytes32 indexed eventHash);
    event DailyTradeCapUpdated(uint256 oldCap, uint256 newCap, bytes32 indexed eventHash);
    event ProposalCreated(uint256 indexed id, ProposalKind kind, address indexed proposer, bytes32 paramsHash, uint256 expiresAtBlock, bytes32 eventHash);
    event ProposalApproved(uint256 indexed id, bytes32 paramsHash, bytes32 eventHash);
    event ProposalRejected(uint256 indexed id, bytes32 paramsHash, bytes32 eventHash);
    event ProposalExecuted(uint256 indexed id, ProposalKind kind, bytes32 paramsHash, bytes32 eventHash);

    // ----------------------------------------------------------------- errors
    error NotAuthorized();
    error ExceedsSingleCap();
    error ExceedsDailyCap();
    error DailyCapOutOfBounds();
    error InsufficientBalance();
    error TokenNotAllowed();
    error NoAdapterConfigured();
    error SlippageExceeded();
    error AdapterFailed();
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
        if (msg.sender != agentKey && msg.sender != owner) revert NotAuthorized();
        _;
    }

    modifier nonReentrant() {
        if (_locked) revert Reentrancy();
        _locked = true;
        _;
        _locked = false;
    }

    modifier whenNotBlocked() {
        if (halted) revert IsHalted();
        if (paused) revert IsPaused();
        _;
    }

    // ------------------------------------------------------------ constructor
    /// @param _agentKey Hot agent key (non-zero).
    /// @param _guardian Optional guardian; address(0) = explicitly unset.
    constructor(address _agentKey, address _guardian) {
        if (_agentKey == address(0)) revert ZeroAddress();
        owner = msg.sender;
        agentKey = _agentKey;
        dailyTradeCap = DAILY_CAP_DEFAULT;
        if (_guardian != address(0)) {
            guardian = _guardian;
            bytes32 h = _commit(keccak256("GUARDIAN"), abi.encode(address(0), _guardian));
            emit GuardianUpdated(address(0), _guardian, h);
        }
    }

    // ------------------------------------------------------------ audit chain
    /// Same construction as DannyAISweepVault._commit (D1 scheme).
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

    function tradedInLast24h() public view returns (uint256 total) {
        uint256 cutoff = block.timestamp > TRADE_WINDOW ? block.timestamp - TRADE_WINDOW : 0;
        uint256 len = _tradeTimes.length;
        for (uint256 i = _tradeHead; i < len; ++i) {
            if (_tradeTimes[i] > cutoff) total += _tradeAmounts[i];
        }
    }

    /// @notice Rolling-window storage state: (stored array length, head
    ///         index of the first live entry, live entries in the window).
    ///         Pruning frees slots but never shortens the array, so
    ///         `stored` only grows; `live` is what cap accounting reads.
    function tradeWindowStats()
        external
        view
        returns (uint256 stored, uint256 head, uint256 live)
    {
        stored = _tradeTimes.length;
        head = _tradeHead;
        live = stored > head ? stored - head : 0;
    }

    /// @notice One stored window entry. A PRUNED entry reads (0, 0) — the
    ///         slot was freed. Reverts (array panic) past the stored length.
    function tradeWindowEntry(uint256 index)
        external
        view
        returns (uint256 time, uint256 amount)
    {
        time = _tradeTimes[index];
        amount = _tradeAmounts[index];
    }

    /// @notice Preflight: would a trade with these parameters pass every
    ///         gate right now? Returns (true, "OK") or (false, reason).
    ///         Reasons: HALTED, PAUSED, ZERO_ADDRESS, ZERO_AMOUNT,
    ///         TOKEN_IN_NOT_ALLOWED, TOKEN_OUT_NOT_ALLOWED,
    ///         NO_ADAPTER_CONFIGURED, EXCEEDS_SINGLE_CAP,
    ///         EXCEEDS_DAILY_CAP, INSUFFICIENT_BALANCE.
    ///         This is the exact check executeTrade enforces before any
    ///         transfer happens.
    function preflight(address tokenIn, address tokenOut, address venue, uint256 amountIn)
        public
        view
        returns (bool ok, bytes32 reason)
    {
        if (halted) return (false, "HALTED");
        if (paused) return (false, "PAUSED");
        if (tokenIn == address(0) || tokenOut == address(0) || venue == address(0)) {
            return (false, "ZERO_ADDRESS");
        }
        if (amountIn == 0) return (false, "ZERO_AMOUNT");
        if (!tokenAllowed[tokenIn]) return (false, "TOKEN_IN_NOT_ALLOWED");
        if (!tokenAllowed[tokenOut]) return (false, "TOKEN_OUT_NOT_ALLOWED");
        address adapter = venueAdapters[venue];
        if (adapter == address(0) || adapter.code.length == 0) {
            return (false, "NO_ADAPTER_CONFIGURED");
        }
        if (amountIn > MAX_SINGLE_TRADE) return (false, "EXCEEDS_SINGLE_CAP");
        if (tradedInLast24h() + amountIn > dailyTradeCap) {
            return (false, "EXCEEDS_DAILY_CAP");
        }
        if (IERC20(tokenIn).balanceOf(address(this)) < amountIn) {
            return (false, "INSUFFICIENT_BALANCE");
        }
        return (true, "OK");
    }

    function executorState()
        external
        view
        returns (
            bool isPaused,
            bool isHalted,
            uint256 singleCap,
            uint256 dailyCap,
            uint256 tradedLast24h,
            uint256 trades,
            uint256 halts
        )
    {
        isPaused = paused;
        isHalted = halted;
        singleCap = MAX_SINGLE_TRADE;
        dailyCap = dailyTradeCap;
        tradedLast24h = tradedInLast24h();
        trades = totalTrades;
        halts = haltCount;
    }

    function auditState()
        external
        view
        returns (
            bytes32 chain,
            uint256 events,
            uint256 trades,
            uint256 volumeIn,
            bool isPaused,
            bool isHalted,
            uint256 halts,
            bytes32 lastHaltReason,
            uint256 lastHaltedAt
        )
    {
        chain = chainHash;
        events = eventCount;
        trades = totalTrades;
        volumeIn = totalVolumeIn;
        isPaused = paused;
        isHalted = halted;
        halts = haltCount;
        lastHaltReason = haltReason;
        lastHaltedAt = haltedAt;
    }

    // ---------------------------------------------------------------- execute
    /// @notice Execute one trade through a configured venue adapter.
    ///         PREFLIGHT RUNS FIRST and any failed gate reverts before a
    ///         single token moves. If no adapter is configured for the
    ///         venue this always reverts with NoAdapterConfigured — that
    ///         is the state of every real venue in this environment.
    function executeTrade(
        address tokenIn,
        address tokenOut,
        address venue,
        uint256 amountIn,
        uint256 minOut
    ) external onlyAgentOrOwner nonReentrant whenNotBlocked returns (uint256 amountOut) {
        // ---- preflight (mirrors preflight() above, reverting form) ----
        if (tokenIn == address(0) || tokenOut == address(0) || venue == address(0)) {
            revert ZeroAddress();
        }
        if (amountIn == 0) revert ZeroAmount();
        if (!tokenAllowed[tokenIn] || !tokenAllowed[tokenOut]) revert TokenNotAllowed();
        address adapter = venueAdapters[venue];
        if (adapter == address(0) || adapter.code.length == 0) {
            revert NoAdapterConfigured();
        }
        if (amountIn > MAX_SINGLE_TRADE) revert ExceedsSingleCap();
        if (tradedInLast24h() + amountIn > dailyTradeCap) revert ExceedsDailyCap();
        if (IERC20(tokenIn).balanceOf(address(this)) < amountIn) {
            revert InsufficientBalance();
        }

        // ---- effects ----
        totalTrades += 1;
        totalVolumeIn += amountIn;
        _recordTrade(amountIn);
        bytes32 h = _commit(
            keccak256("TRADE"), abi.encode(tokenIn, tokenOut, venue, amountIn, minOut)
        );

        // ---- interaction ----
        uint256 balOutBefore = IERC20(tokenOut).balanceOf(address(this));
        if (!IERC20(tokenIn).approve(adapter, amountIn)) revert AdapterFailed();
        try IExecutorAdapter(adapter).swap(tokenIn, tokenOut, amountIn) returns (
            uint256 reportedOut
        ) {
            amountOut = reportedOut;
        } catch {
            revert AdapterFailed();
        }
        // Verify by balance delta, not by the adapter's word alone.
        uint256 balOutAfter = IERC20(tokenOut).balanceOf(address(this));
        if (balOutAfter < balOutBefore + amountOut) revert AdapterFailed();
        if (amountOut < minOut) revert SlippageExceeded();

        // Clear any residual adapter allowance: the adapter must never
        // retain spend authority past the trade it was approved for
        // (audit-readiness fix 2026-10-30 — a swap that spends less than
        // amountIn previously left the remainder approved indefinitely,
        // and a non-zero leftover also breaks USDT-style tokens that
        // require approve(0) before a new approval).
        if (!IERC20(tokenIn).approve(adapter, 0)) revert AdapterFailed();

        emit TradeExecuted(tokenIn, tokenOut, venue, amountIn, amountOut, h);
    }

    // ------------------------------------------------------- rolling window
    /// @notice Delete every window entry already outside the trailing
    ///         24h window (timestamp <= cutoff) and advance the head past
    ///         them. SAFETY: a pruned entry is, by construction, already
    ///         excluded from tradedInLast24h() (that view sums only
    ///         entries with time > cutoff, from the head onward), so
    ///         pruning CANNOT change cap accounting — it frees storage
    ///         only. It runs inside _recordTrade (on each new trade, so
    ///         the window is compacted exactly when a new entry is added)
    ///         and via pruneTradeWindow() (explicit, owner/agent, so a
    ///         stale backlog can be cleared in its own transaction
    ///         instead of being charged to the next trade). It adds no
    ///         new unbounded loop: the head-advance scan already visited
    ///         every expired entry on each record; pruning only adds
    ///         `delete` of those same slots. It cannot be griefed into
    ///         skipping a cap check: cap checks read the live window
    ///         before _recordTrade runs, and pruning touches no live
    ///         entry. Pruning commits nothing to the audit chain — it is
    ///         storage housekeeping, not an economic state change.
    function _pruneTradeWindow() internal {
        uint256 cutoff = block.timestamp > TRADE_WINDOW ? block.timestamp - TRADE_WINDOW : 0;
        while (_tradeHead < _tradeTimes.length && _tradeTimes[_tradeHead] <= cutoff) {
            delete _tradeTimes[_tradeHead];
            delete _tradeAmounts[_tradeHead];
            ++_tradeHead;
        }
    }

    /// @notice Explicit window prune (owner/agent). Deletes only entries
    ///         already outside the 24h window; cap accounting is
    ///         unaffected (see _pruneTradeWindow). Callable while paused
    ///         or halted: pruning moves no funds and changes no gate.
    function pruneTradeWindow() external onlyAgentOrOwner {
        _pruneTradeWindow();
    }

    function _recordTrade(uint256 amount) internal {
        _pruneTradeWindow();
        _tradeTimes.push(block.timestamp);
        _tradeAmounts.push(amount);
    }

    // ------------------------------------------------- admin (proposal-only)
    // The direct owner-only admin functions (setTokenAllowed,
    // setVenueAdapter, setDailyTradeCap, updateAgentKey, setGuardian,
    // unpause, clearHalt) were REMOVED 2026-11-14 and replaced by the
    // internal _apply* steps below, reachable ONLY through an approved
    // proposal — the vault's pattern (see its README §"Human approval").
    // A call to any removed selector now reverts (no fallback). pause()
    // stays a direct owner call, as in the vault: imposing a stop never
    // waits for approval.

    /// @notice Internal: set a token's allowlist flag. Reachable ONLY
    ///         through an approved TokenAllowlist proposal.
    function _applyTokenAllowed(address token, bool allowed) internal {
        if (token == address(0)) revert ZeroAddress();
        tokenAllowed[token] = allowed;
        bytes32 h = _commit(keccak256("TOKEN_ALLOWLIST"), abi.encode(token, allowed));
        emit TokenAllowlistUpdated(token, allowed, h);
    }

    /// @notice Internal: configure (or, with address(0), REMOVE) a
    ///         venue's adapter. Reachable ONLY through an approved
    ///         VenueAdapter proposal. Removing the adapter immediately
    ///         makes the venue unexecutable again.
    function _applyVenueAdapter(address venue, address adapter) internal {
        if (venue == address(0)) revert ZeroAddress();
        if (adapter != address(0) && adapter.code.length == 0) revert NotAContract();
        venueAdapters[venue] = adapter;
        bytes32 h = _commit(keccak256("VENUE_ADAPTER"), abi.encode(venue, adapter));
        emit VenueAdapterUpdated(venue, adapter, h);
    }

    /// @notice Internal: apply a new rolling-24h cap (hard-bounded).
    ///         Reachable ONLY through an approved CapChange proposal.
    function _applyDailyTradeCap(uint256 newCap) internal {
        if (newCap < DAILY_CAP_HARD_MIN || newCap > DAILY_CAP_HARD_MAX) {
            revert DailyCapOutOfBounds();
        }
        uint256 old = dailyTradeCap;
        dailyTradeCap = newCap;
        bytes32 h = _commit(keccak256("DAILY_CAP"), abi.encode(old, newCap));
        emit DailyTradeCapUpdated(old, newCap, h);
    }

    /// @notice Internal: rotate the agent key. Reachable ONLY through an
    ///         approved KeyRotation proposal.
    function _applyAgentKey(address newAgentKey) internal {
        if (newAgentKey == address(0)) revert ZeroAddress();
        bytes32 h = _commit(keccak256("ROTATE"), abi.encode(agentKey, newAgentKey));
        emit AgentKeyUpdated(agentKey, newAgentKey, h);
        agentKey = newAgentKey;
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

    /// @notice Internal: clear ONLY the operational pause. Reachable ONLY
    ///         through an approved Unpause proposal (lifting a stop is an
    ///         approval-required class; imposing one never is). It never
    ///         touches the halt latch and never erases halt history
    ///         (haltReason, haltedAt, haltCount, haltRecords all survive).
    ///         If the executor is halted, fund-moving functions stay
    ///         blocked until an approved ClearHalt proposal executes.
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

    // ------------------------------------------------------------- halt/pause
    /// @notice Halt policy (same as the vault): owner, a set guardian, or
    ///         the agent key may halt — a compromised agent must be able to
    ///         stop itself; halting moves no funds and only an
    ///         owner-approved proposal can release the latch (clearHalt).
    ///         Also sets the operational pause. History is append-only.
    function emergencyHalt(bytes32 reason) external {
        if (msg.sender != owner && msg.sender != agentKey && msg.sender != guardian) {
            revert NotAuthorized();
        }
        if (guardian == address(0) && msg.sender != owner && msg.sender != agentKey) {
            revert NotAuthorized();
        }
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

    /// @notice Operational pause. Direct owner call, as in the vault:
    ///         imposing a stop never waits for approval. Lifting it
    ///         requires an approved Unpause proposal.
    function pause() external onlyOwner {
        if (paused) revert AlreadyPaused();
        paused = true;
        bytes32 h = _commit(keccak256("PAUSE"), abi.encode(true));
        emit PausedState(true, h);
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

        if (p.kind == ProposalKind.TokenAllowlist) {
            (address token, bool allowed) = abi.decode(p.payload, (address, bool));
            _applyTokenAllowed(token, allowed);
        } else if (p.kind == ProposalKind.VenueAdapter) {
            (address venue, address adapter) = abi.decode(p.payload, (address, address));
            _applyVenueAdapter(venue, adapter);
        } else if (p.kind == ProposalKind.CapChange) {
            _applyDailyTradeCap(abi.decode(p.payload, (uint256)));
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

    function _validateProposalPayload(ProposalKind kind, bytes calldata payload) internal view {
        if (kind == ProposalKind.TokenAllowlist) {
            (address token, ) = abi.decode(payload, (address, bool));
            if (token == address(0)) revert ZeroAddress();
        } else if (kind == ProposalKind.VenueAdapter) {
            (address venue, address adapter) = abi.decode(payload, (address, address));
            if (venue == address(0)) revert ZeroAddress();
            if (adapter != address(0) && adapter.code.length == 0) revert NotAContract();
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
}
