#!/usr/bin/env python3
"""Tier 3 daemon stage: rga_state stop / restart, observed, not asserted.

Starts the real rga_state binary on localhost with a temporary
state dir, checks /api/state, writes a fresh heartbeat and checks
it shows ACTIVE, sends SIGTERM, checks the API stops responding,
restarts the same binary, and checks the API serves again.

Writes a JSON fragment to stdout (and, if --out is given, to that
file). Exits 0 only if every check above passed. It never writes
killswitch_report.json and never claims a vault halt was lifted:
a daemon restart is not a lift.
"""
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import urllib.request
import urllib.error


def get_state(port, timeout=2):
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/state", timeout=timeout) as r:
            return r.status, json.loads(r.read().decode())
    except Exception as e:  # connection refused / timeout = API not serving
        return None, str(e)


def wait_for_api(port, proc, deadline=15):
    end = time.time() + deadline
    while time.time() < end:
        if proc.poll() is not None:
            return False
        status, _ = get_state(port)
        if status == 200:
            return True
        time.sleep(0.3)
    return False


def main():
    binary = sys.argv[1]
    rga_dir = sys.argv[2]
    port = 8791
    out_path = sys.argv[3] if len(sys.argv) > 3 else None
    result = {
        "stage": "daemon_sigterm_restart",
        "binary": binary,
        "port": port,
        "checks": {},
        "pass": False,
    }
    tmp = tempfile.mkdtemp(prefix="rga_killswitch_daemon_")
    state_dir = os.path.join(tmp, "state")
    os.makedirs(os.path.join(state_dir, "heartbeats"), exist_ok=True)
    env = dict(os.environ)
    env["RGA_STATE_DIR"] = state_dir
    env["RGA_PORT"] = str(port)
    env["RGA_DASHBOARD_PATH"] = "./dashboard.html"
    proc = None
    try:
        proc = subprocess.Popen(
            [binary], cwd=rga_dir, env=env,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
        )
        result["checks"]["api_serves_before_stop"] = wait_for_api(port, proc)
        status, state = get_state(port)
        result["checks"]["initial_compliance_unverified"] = (
            status == 200 and state.get("compliance", {}).get("killswitch") == "UNVERIFIED"
        )
        # Fresh heartbeat -> ACTIVE (no heartbeat file = no agent, by design).
        hb = os.path.join(state_dir, "heartbeats", "wick_os.json")
        with open(hb, "w") as f:
            json.dump({"ts_ms": int(time.time() * 1000)}, f)
        status, state = get_state(port)
        agents = {a["id"]: a["state"] for a in state.get("agents", [])} if status == 200 else {}
        result["checks"]["heartbeat_shows_active"] = agents.get("wick_os") == "ACTIVE"

        # SIGTERM, then the API must stop responding.
        proc.send_signal(signal.SIGTERM)
        try:
            rc = proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            rc = proc.wait(timeout=5)
        result["checks"]["sigterm_exit_code"] = rc
        result["checks"]["process_exited_after_sigterm"] = proc.poll() is not None
        time.sleep(0.5)
        status, _ = get_state(port)
        result["checks"]["api_stopped_after_sigterm"] = status is None
        proc = None

        # Manual restart, same state dir: serving again, same files.
        proc = subprocess.Popen(
            [binary], cwd=rga_dir, env=env,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
        )
        result["checks"]["api_serves_after_restart"] = wait_for_api(port, proc)
        status, state = get_state(port)
        result["checks"]["restart_reports_unverified_not_auto_verified"] = (
            status == 200 and state.get("compliance", {}).get("killswitch") == "UNVERIFIED"
        )
        result["checks"]["killswitch_report_written_by_this_stage"] = os.path.exists(
            os.path.join(state_dir, "killswitch_report.json")
        )
        result["pass"] = all(
            [
                result["checks"]["api_serves_before_stop"],
                result["checks"]["initial_compliance_unverified"],
                result["checks"]["heartbeat_shows_active"],
                result["checks"]["process_exited_after_sigterm"],
                result["checks"]["api_stopped_after_sigterm"],
                result["checks"]["api_serves_after_restart"],
                result["checks"]["restart_reports_unverified_not_auto_verified"],
                not result["checks"]["killswitch_report_written_by_this_stage"],
            ]
        )
    finally:
        if proc is not None and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
    if out_path:
        with open(out_path, "w") as f:
            json.dump(result, f, indent=2, sort_keys=True)
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0 if result["pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
