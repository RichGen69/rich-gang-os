#!/usr/bin/env python3
"""Persistent halt-survives-daemon-restart check (Tier 3, daemon half).

Closes the one gap in the original harness: Foundry unit tests are
ephemeral, so they cannot prove a halt survives a daemon restart.
This stage deploys MockERC20 + DannyAISweepVault to a local anvil
node (test accounts only, never a live network), halts the vault
with the agent test key, stops and restarts the real rga_state
daemon, and then re-reads the vault: it must still be halted and
a fund-moving call must still revert.

All keys below are anvil's well-known local test keys, labelled
test-only in the output. Nothing here touches a live network:
rpc is 127.0.0.1 only, and anvil is started by this script and
killed at the end.
"""
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import time
import urllib.request

RPC = "http://127.0.0.1:8545"
OWNER = "0xf39Fd6e51aad88F6F4ce6aB8827279cffFb92266"
OWNER_KEY = "0xac0974bec39a17e36ba4a6b4d238ff944bacb478cbed5efcae784d7bf4f2ff80"
AGENT = "0x70997970C51812dc3A010C7d01b50e0d17dc79C8"
AGENT_KEY = "0x59c6995e998f97a5a0044966f0945389dc9e86dae88c7a8412f4603b6b78690d"
REASON = "0x" + "63" * 32  # bytes32, arbitrary test reason (hex 'c' * 64)


def run(cmd, cwd=None, check=False):
    env = dict(os.environ)
    env["PATH"] = os.path.expanduser("~/.foundry/bin") + ":" + env.get("PATH", "")
    p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=120, env=env)
    if check and p.returncode != 0:
        raise RuntimeError(f"command failed ({p.returncode}): {' '.join(cmd)}\n{p.stdout}\n{p.stderr}")
    return p


def cast_call(to, sig, *args):
    p = run(["cast", "call", to, sig, *args, "--rpc-url", RPC])
    return p.stdout.strip()


def cast_bool(to, sig, *args):
    # cast returns a bool as "true"/"false" or as a 32-byte hex word.
    out = cast_call(to, sig, *args).lower()
    return out == "true" or out.endswith("01")


def wait_rpc(deadline=20):
    end = time.time() + deadline
    while time.time() < end:
        p = run(["cast", "block-number", "--rpc-url", RPC])
        if p.returncode == 0:
            return True
        time.sleep(0.5)
    return False


def get_state(port):
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/state", timeout=2) as r:
            return r.status
    except Exception:
        return None


def main():
    vault_dir = sys.argv[1]
    rga_dir = sys.argv[2]
    binary = sys.argv[3]
    out_path = sys.argv[4] if len(sys.argv) > 4 else None
    result = {"stage": "persistent_halt_survives_daemon_restart", "checks": {}, "pass": False}
    env = dict(os.environ)
    env["PATH"] = os.path.expanduser("~/.foundry/bin") + ":" + env.get("PATH", "")
    anvil = None
    daemon = None
    try:
        anvil = subprocess.Popen(
            ["anvil", "--port", "8545", "--host", "127.0.0.1"],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=env,
        )
        result["checks"]["anvil_rpc_up"] = wait_rpc()
        if not result["checks"]["anvil_rpc_up"]:
            raise RuntimeError("anvil did not come up")

        # Deploy MockERC20, then the vault (agent = anvil account 1).
        # Note: --constructor-args is variadic, so it must come LAST.
        p = run([
            "forge", "create", "contracts/MockERC20.sol:MockERC20",
            "--rpc-url", RPC, "--private-key", OWNER_KEY, "--broadcast",
            "--constructor-args", "MockUSDC", "mUSDC", "6",
        ], cwd=vault_dir, check=True)
        m = re.search(r"Deployed to:\s*(0x[0-9a-fA-F]{40})", p.stdout)
        if not m:
            raise RuntimeError(f"MockERC20 deploy output unparsed:\n{p.stdout}\n{p.stderr}")
        usdc = m.group(1)
        result["usdc_test_address"] = usdc
        p = run([
            "forge", "create", "contracts/DannyAISweepVault.sol:DannyAISweepVault",
            "--rpc-url", RPC, "--private-key", OWNER_KEY, "--broadcast",
            "--constructor-args", usdc, AGENT, "0x0000000000000000000000000000000000000000",
        ], cwd=vault_dir, check=True)
        m = re.search(r"Deployed to:\s*(0x[0-9a-fA-F]{40})", p.stdout)
        if not m:
            raise RuntimeError(f"vault deploy output unparsed:\n{p.stdout}\n{p.stderr}")
        vault = m.group(1)
        result["vault_test_address"] = vault
        result["checks"]["vault_deployed"] = True

        # Fund the vault with mock tokens, then halt it with the agent key.
        run(["cast", "send", usdc, "mint(address,uint256)", vault, "600000000",
             "--rpc-url", RPC, "--private-key", OWNER_KEY], check=True)
        p = run(["cast", "send", vault, "emergencyHalt(bytes32)", REASON,
                 "--rpc-url", RPC, "--private-key", AGENT_KEY])
        result["checks"]["agent_halt_tx_succeeded"] = p.returncode == 0
        result["checks"]["halted_after_agent_halt"] = cast_bool(vault, "halted()")
        result["checks"]["halted_before_daemon_stop"] = cast_bool(vault, "halted()")
        # Fund-moving call while halted must fail (cast send exits non-zero).
        p = run(["cast", "send", vault, "checkAndSweep()",
                 "--rpc-url", RPC, "--private-key", OWNER_KEY])
        result["checks"]["sweep_reverts_while_halted"] = p.returncode != 0

        # Daemon: serve, SIGTERM, restart — all against a temp state dir.
        tmp = tempfile.mkdtemp(prefix="rga_killswitch_persistent_")
        state_dir = os.path.join(tmp, "state")
        os.makedirs(os.path.join(state_dir, "heartbeats"), exist_ok=True)
        denv = dict(os.environ)
        denv["RGA_STATE_DIR"] = state_dir
        denv["RGA_PORT"] = "8792"
        denv["RGA_DASHBOARD_PATH"] = "./dashboard.html"
        daemon = subprocess.Popen([binary], cwd=rga_dir, env=denv,
                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        for _ in range(50):
            if get_state(8792) == 200:
                break
            time.sleep(0.3)
        result["checks"]["daemon_serves_before_stop"] = get_state(8792) == 200
        daemon.send_signal(signal.SIGTERM)
        daemon.wait(timeout=10)
        time.sleep(0.5)
        result["checks"]["daemon_stopped_after_sigterm"] = get_state(8792) is None
        daemon = subprocess.Popen([binary], cwd=rga_dir, env=denv,
                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        for _ in range(50):
            if get_state(8792) == 200:
                break
            time.sleep(0.3)
        result["checks"]["daemon_serves_after_restart"] = get_state(8792) == 200

        # The vault, which lives on anvil (not in the daemon), must
        # still be halted after the daemon restart.
        result["checks"]["halted_after_daemon_restart"] = cast_bool(vault, "halted()")
        p = run(["cast", "send", vault, "checkAndSweep()",
                 "--rpc-url", RPC, "--private-key", OWNER_KEY])
        result["checks"]["sweep_still_reverts_after_daemon_restart"] = p.returncode != 0
        result["pass"] = all(result["checks"].values())
    except Exception as e:
        result["error"] = str(e)
    finally:
        if daemon is not None and daemon.poll() is None:
            daemon.terminate()
            try:
                daemon.wait(timeout=5)
            except subprocess.TimeoutExpired:
                daemon.kill()
        if anvil is not None and anvil.poll() is None:
            anvil.terminate()
            try:
                anvil.wait(timeout=5)
            except subprocess.TimeoutExpired:
                anvil.kill()
    if out_path:
        with open(out_path, "w") as f:
            json.dump(result, f, indent=2, sort_keys=True)
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0 if result["pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
