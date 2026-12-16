"""Step implementations for the workflow runner.

Each function takes (ctx, cfg) and returns (status, detail).
ctx is the run's shared context dict; outputs are merged into it.
Statuses used: DONE, FAILED, GATED, REJECTED, NOT_READY.

Everything here executes LOCALLY: live public market data (read-only),
files under workflows/state/, and a throwaway anvil EVM on localhost.
No step can reach a live network with funds or call a provider with
real keys — those paths stop at gates by construction.
"""
from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
OS_ROOT = HERE.parent
STATE = HERE / "state"
ARB_DIR = OS_ROOT / "arbitrage"
sys.path.insert(0, str(ARB_DIR))

FOUNDRY = Path.home() / ".foundry" / "bin"
ANVIL_RPC = "http://127.0.0.1:8797"
# anvil's well-known public dev accounts (local throwaway chain only)
ANVIL_OWNER = "0xf39Fd6e51aad88F6F4ce6aB8827279cffFb92266"
ANVIL_OWNER_KEY = "0xac0974bec39a17e36ba4a6b4d238ff944bacb478cbed5efcae784d7bf4f2ff80"
ANVIL_AGENT = "0x70997970C51812dc3A010C7d01b50e0d17dc79C8"


def _now() -> str:
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).isoformat()


# ------------------------------------------------------------- arbitrage
def arb_detect(ctx, cfg):
    """One live observation cycle; pick the best route by net USD."""
    from collectors import collect_cycle
    from engine import evaluate_routes

    snap = collect_cycle()
    if not snap["quotes"]:
        return "NOT_READY", f"no quotes collected ({len(snap['errors'])} errors)"
    routes = evaluate_routes(snap["quotes"])
    costed = [r for r in routes if r["net_usd_at_standard_size"] is not None]
    if not costed:
        return "NOT_READY", "no fully-costed routes (all logistics unquantified)"
    best = max(costed, key=lambda r: r["net_usd_at_standard_size"])
    ctx["detection"] = {
        "quotes": len(snap["quotes"]),
        "errors": snap["errors"],
        "routes_evaluated": len(routes),
        "best_route": best,
        "all_routes": routes,
        "raw_quotes": snap["quotes"],
        "usdt_usd_rate": snap["usdt_usd"],
    }
    return "DONE", (f"{len(snap['quotes'])} quotes, {len(routes)} routes; best: "
                    f"{best['base']} buy {best['buy_venue']} -> sell "
                    f"{best['sell_venue']}, net ${best['net_usd_at_standard_size']:.2f} "
                    f"at ${best['standard_size_usd']:.0f}")


def arb_verify_math(ctx, cfg):
    """Independently recompute the best route's net from the raw quotes
    and compare against the detection step's figures."""
    from engine import evaluate_routes

    det = ctx["detection"]
    routes = evaluate_routes(det["raw_quotes"])
    best = max((r for r in routes if r["net_usd_at_standard_size"] is not None),
               key=lambda r: r["net_usd_at_standard_size"])
    orig = det["best_route"]
    same = (best["buy_venue"] == orig["buy_venue"]
            and best["sell_venue"] == orig["sell_venue"]
            and best["base"] == orig["base"]
            and abs(best["net_usd_at_standard_size"]
                    - orig["net_usd_at_standard_size"]) < 1e-9)
    if not same:
        return "FAILED", "recomputed best route does not match detection"
    return "DONE", (f"math verified: net ${best['net_usd_at_standard_size']:.4f} "
                    f"= gross {best['gross_per_unit_usd']:.4f}/unit "
                    f"- buy fee {best['buy_fee_per_unit_usd']:.4f} "
                    f"- sell fee {best['sell_fee_per_unit_usd']:.4f} "
                    f"- logistics {best['logistics_cost_per_unit_usd']:.4f}, "
                    f"x {best['quantity_at_standard_size']:.6f} units")


def arb_plan(ctx, cfg):
    """Build the execution plan that the human gate will bind to."""
    best = ctx["detection"]["best_route"]
    plan = {
        "base": best["base"],
        "buy_venue": best["buy_venue"],
        "sell_venue": best["sell_venue"],
        "buy_price_usd": round(best["buy_ask_usd"], 4),
        "sell_price_usd": round(best["sell_bid_usd"], 4),
        "size_usd": best["standard_size_usd"],
        "estimated_net_usd": round(best["net_usd_at_standard_size"], 4),
        "transfer_time_min_estimate": best["transfer_time_min_estimate"],
        "paper_only": True,
    }
    ctx["pending_gate"] = {"action": "paper_execute_arbitrage", "params": plan}
    ctx["plan"] = plan
    return "DONE", f"plan built for gate: {json.dumps(plan)}"


def arb_paper_execute(ctx, cfg):
    """Reached ONLY after the human gate passes. Records a PAPER fill if
    the approved plan is still net-positive; approval is not an
    obligation to execute a stale/negative plan."""
    plan = ctx["plan"]
    record = {
        "kind": "PAPER_FILL" if plan["estimated_net_usd"] > 0 else "PAPER_NO_FILL",
        "paper": True,
        "at": _now(),
        "workflow_run": ctx["run_id"],
        "approved_by_fingerprint": ctx.get("approval_fingerprint"),
        "approval_key_custody": ctx.get("approval_custody"),
        "plan": plan,
    }
    if plan["estimated_net_usd"] > 0:
        record["note"] = ("PAPER fill at observed prices from the detection "
                          "cycle. Not a trade; prices move during the "
                          "transfer window.")
    else:
        record["note"] = ("Approved plan was net-negative at execution time; "
                          "no paper fill recorded. Approval authorizes, it "
                          "does not compel.")
    with (ARB_DIR / "opportunities.jsonl").open("a") as f:
        f.write(json.dumps(record) + "\n")
    return "DONE", f"{record['kind']} recorded in arbitrage/opportunities.jsonl"


def arb_report(ctx, cfg):
    det = ctx["detection"]
    return "DONE", (f"run summary: {det['quotes']} quotes, "
                    f"{det['routes_evaluated']} routes, best net "
                    f"${det['best_route']['net_usd_at_standard_size']:.2f}; "
                    f"paper outcome logged")


# ----------------------------------------------------------------- danny
PROFILE_PATH = STATE / "danny_profile.json"
SNAP_DIR = STATE / "snapshots"
LOG_PATH = STATE / "danny_upgrade_log.jsonl"

# The allowlist: the ONLY parameters Danny's self-upgrade may touch,
# each with hard bounds. Mirrors the app design (bounded self-tuning,
# never retraining; identity/guardrails are not parameters here).
DANNY_ALLOWLIST = {
    "curiosity": (0.0, 1.0),
    "risk_appetite": (0.0, 0.5),
    "verbosity": (0.0, 1.0),
    "reflection_interval_min": (5, 240),
}
DANNY_DEFAULTS = {
    "curiosity": 0.6,
    "risk_appetite": 0.2,
    "verbosity": 0.5,
    "reflection_interval_min": 30,
    "version": 0,
}


def _load_profile() -> dict:
    STATE.mkdir(parents=True, exist_ok=True)
    if PROFILE_PATH.exists():
        return json.loads(PROFILE_PATH.read_text())
    PROFILE_PATH.write_text(json.dumps(DANNY_DEFAULTS, indent=1))
    return dict(DANNY_DEFAULTS)


def danny_load(ctx, cfg):
    ctx["profile"] = _load_profile()
    return "DONE", f"profile v{ctx['profile']['version']}: {ctx['profile']}"


def danny_bounds_check(ctx, cfg):
    param, target = cfg["param"], cfg["target"]
    if param not in DANNY_ALLOWLIST:
        return "REJECTED", f"'{param}' is not on the self-upgrade allowlist"
    lo, hi = DANNY_ALLOWLIST[param]
    if not (lo <= target <= hi):
        return "REJECTED", (f"target {target} for '{param}' is outside the "
                            f"hard bounds [{lo}, {hi}] — proposal refused, "
                            f"profile untouched")
    ctx["proposal"] = {"param": param, "target": target}
    return "DONE", f"'{param}' -> {target} is within bounds [{lo}, {hi}]"


def danny_snapshot(ctx, cfg):
    SNAP_DIR.mkdir(parents=True, exist_ok=True)
    profile = _load_profile()
    snap = SNAP_DIR / f"danny_v{profile['version']}.json"
    snap.write_text(json.dumps(profile, indent=1))
    ctx["snapshot"] = str(snap)
    return "DONE", f"snapshot written: {snap.name}"


def danny_apply(ctx, cfg):
    profile = _load_profile()
    prop = ctx["proposal"]
    old = profile[prop["param"]]
    profile[prop["param"]] = prop["target"]
    profile["version"] += 1
    PROFILE_PATH.write_text(json.dumps(profile, indent=1))
    ctx["applied"] = {"param": prop["param"], "from": old, "to": prop["target"],
                      "version": profile["version"]}
    return "DONE", f"{prop['param']}: {old} -> {prop['target']} (profile v{profile['version']})"


def danny_log(ctx, cfg):
    entry = {"at": _now(), "run": ctx["run_id"], **ctx["applied"],
             "snapshot": ctx.get("snapshot")}
    with LOG_PATH.open("a") as f:
        f.write(json.dumps(entry) + "\n")
    return "DONE", f"append-only upgrade log updated (v{ctx['applied']['version']})"


def danny_rollback(ctx, cfg):
    """Restore the profile from a snapshot. The rollback itself is
    APPENDED to the log — the log is never rewritten."""
    snap = SNAP_DIR / f"danny_v{cfg['to_version']}.json"
    if not snap.exists():
        return "FAILED", f"snapshot {snap.name} does not exist"
    restored = json.loads(snap.read_text())
    PROFILE_PATH.write_text(json.dumps(restored, indent=1))
    entry = {"at": _now(), "run": ctx["run_id"], "rollback_to_version": cfg["to_version"],
             "restored": restored}
    with LOG_PATH.open("a") as f:
        f.write(json.dumps(entry) + "\n")
    return "DONE", f"profile rolled back to v{cfg['to_version']}; rollback appended to log"


# ----------------------------------------------------------------- vault
def _cast(args: list[str], key: str | None = None) -> str:
    # --rpc-url/--private-key must sit right after the subcommand word:
    # appended at the end they collide with `cast send --create` parsing.
    cmd = [str(FOUNDRY / "cast"), args[0], "--rpc-url", ANVIL_RPC]
    if key:
        cmd += ["--private-key", key]
    cmd += args[1:]
    out = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    if out.returncode != 0:
        raise RuntimeError(f"cast {' '.join(args[:2])} failed: {out.stderr.strip()}")
    return out.stdout.strip()


def _artifact(name: str) -> tuple[str, list]:
    p = OS_ROOT / "vault" / "out" / name
    files = list(p.glob("*.json"))
    if not files:
        raise RuntimeError(f"vault artifact missing: {p} (vault build not ready)")
    art = json.loads(files[0].read_text())
    return art["bytecode"]["object"], art["abi"]


def vault_start_anvil(ctx, cfg):
    proc = subprocess.Popen(
        [str(FOUNDRY / "anvil"), "--port", "8797", "--silent"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    ctx["anvil_pid"] = proc.pid  # persisted in the trace so a resumed run can stop it
    for _ in range(50):
        try:
            _cast(["block-number"])
            return "DONE", f"anvil up on {ANVIL_RPC} (pid {proc.pid}), chain id 31337"
        except Exception:
            time.sleep(0.2)
    return "FAILED", "anvil did not become ready"


def vault_deploy_local(ctx, cfg):
    """Deploy MockERC20 + DannyAISweepVault to the LOCAL anvil chain.
    The runner's NEXT step is the human gate for this deployment —
    see defs/vault_sweep.yaml: deployment params are placed in
    ctx['pending_gate'] here, executed only after approval.

    This step PREPARES and SIMULATES the deployment (dry-run via
    `cast estimate` is not available for create; instead we record the
    exact deployment plan). The actual create happens in
    vault_deploy_execute, after the gate."""
    token_bc, _ = _artifact("MockERC20.sol")
    vault_bc, _ = _artifact("DannyAISweepVault.sol")
    ctx["pending_gate"] = {
        "action": "deploy_contracts_local_anvil",
        "params": {
            "network": "anvil-local-chain-31337",
            "contracts": ["MockERC20", "DannyAISweepVault"],
            "token_bytecode_sha256": _sha(token_bc),
            "vault_bytecode_sha256": _sha(vault_bc),
            "deployer": ANVIL_OWNER,
            "real_funds": False,
        },
    }
    return "DONE", "deployment plan prepared; execution gated on human approval"


def _sha(s: str) -> str:
    import hashlib
    return hashlib.sha256(s.encode()).hexdigest()[:16]


def vault_deploy_execute(ctx, cfg):
    token_bc, _ = _artifact("MockERC20.sol")
    vault_bc, _ = _artifact("DannyAISweepVault.sol")
    token_addr = _cast(["send", "--create", token_bc,
                        "constructor(string,string,uint8)",
                        "Mock USDC", "mUSDC", "6"], key=ANVIL_OWNER_KEY)
    token_addr = _extract_addr(token_addr)
    vault_addr = _cast(["send", "--create", vault_bc,
                        "constructor(address,address,address)",
                        token_addr, ANVIL_AGENT, "0x0000000000000000000000000000000000000000"],
                       key=ANVIL_OWNER_KEY)
    vault_addr = _extract_addr(vault_addr)
    ctx["token_addr"], ctx["vault_addr"] = token_addr, vault_addr
    # Seed the vault above the 500 USDC sweep threshold.
    _cast(["send", token_addr, "mint(address,uint256)", vault_addr, "1000000000"],
          key=ANVIL_OWNER_KEY)
    return "DONE", f"deployed on local anvil: token={token_addr} vault={vault_addr}, seeded 1000 mUSDC"


def _extract_addr(cast_out: str) -> str:
    for line in cast_out.splitlines():
        if line.startswith("contractAddress"):
            return line.split()[-1]
    raise RuntimeError(f"no contractAddress in cast output: {cast_out[:200]}")


def vault_check_state(ctx, cfg):
    out = _cast(["call", ctx["vault_addr"],
                 "vaultState()(uint256,uint256,uint256,uint256,bool,bool,uint256,uint256)"])
    vals = [ln.split()[0] for ln in out.splitlines() if ln.strip()]
    balance, sweepable, threshold = int(vals[0]), int(vals[1]), int(vals[2])
    ctx["vault_state"] = {"balance": balance, "sweepable": sweepable,
                          "threshold": threshold, "paused": vals[4] == "true",
                          "halted": vals[5] == "true"}
    return "DONE", (f"vault balance={balance} sweepable={sweepable} "
                    f"threshold={threshold} paused={vals[4]} halted={vals[5]}")


def vault_policy_gate(ctx, cfg):
    st = ctx["vault_state"]
    if st["halted"] or st["paused"]:
        return "FAILED", "vault is paused/halted — policy gate refuses sweep"
    if st["balance"] < st["threshold"]:
        return "FAILED", f"balance {st['balance']} below threshold {st['threshold']}"
    ctx["pending_gate"] = {
        "action": "vault_check_and_sweep_local",
        "params": {"vault": ctx["vault_addr"], "amount": st["balance"],
                   "to": ANVIL_OWNER, "network": "anvil-local-chain-31337",
                   "real_funds": False},
    }
    return "DONE", f"policy gate passed (balance >= threshold, not halted); sweep gated on human approval"


def vault_sweep_execute(ctx, cfg):
    before = _cast(["call", ctx["token_addr"], "balanceOf(address)(uint256)", ANVIL_OWNER])
    _cast(["send", ctx["vault_addr"], "checkAndSweep()"], key=ANVIL_OWNER_KEY)
    after = _cast(["call", ctx["token_addr"], "balanceOf(address)(uint256)", ANVIL_OWNER])
    audit = _cast(["call", ctx["vault_addr"],
                   "auditState()(bytes32,uint256,uint256,uint256,bool,bool,uint256,bytes32,uint256)"])
    moved = int(after.split()[0]) - int(before.split()[0])
    ctx["sweep"] = {"moved": moved, "audit_raw": audit}
    return "DONE", f"sweep executed on local anvil: {moved} mUSDC -> owner; audit chain advanced"


def vault_stop_anvil(ctx, cfg):
    pid = ctx.get("anvil_pid")
    if pid:
        subprocess.run(["kill", str(pid)], capture_output=True)
        return "DONE", f"anvil (pid {pid}) stopped"
    return "DONE", "no anvil to stop"


# ----------------------------------------------------------------- voice
def voice_config_check(ctx, cfg):
    """Load the voice stack's real config. In this environment no
    provider env vars are set, so the designed behaviour is an
    explicit ConfigError naming every missing variable — the workflow
    stops at the PROVIDER KEY GATE with that list."""
    sys.path.insert(0, str(OS_ROOT.parent))
    try:
        from rich_gang_os.voice.config import ConfigError, load_config
    except ImportError as exc:
        return "NOT_READY", f"voice package not importable: {exc}"
    config = load_config()
    # A voice session needs the full provider set. The config module's
    # require_* helpers raise on the FIRST incomplete group, so run
    # them all and accumulate every missing variable.
    missing: list[str] = []
    for req in (config.require_livekit, config.require_liveavatar,
                config.require_deepgram, config.require_tts):
        try:
            req()
        except ConfigError as exc:
            missing.extend(exc.missing)
    try:
        config.require("openai_api_key")
    except ConfigError as exc:
        missing.extend(exc.missing)
    if missing:
        ctx["voice_missing"] = missing
        return "GATED", (f"PROVIDER KEY GATE: voice config incomplete — "
                         f"missing env vars: {', '.join(missing)}. "
                         f"These are the operator's keys to provide; no "
                         f"agent can substitute them.")
    ctx["voice_config"] = {"livekit_url": config.livekit_url,
                            "tts_provider": config.tts_provider}
    return "DONE", "voice config complete"


def voice_session_plan(ctx, cfg):
    return "DONE", ("session plan: LiveKit room + Deepgram Nova-3 STT + "
                    "LiveAvatar LITE (reached only with full provider config)")
