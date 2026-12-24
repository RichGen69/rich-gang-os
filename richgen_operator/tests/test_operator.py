"""Tests for the RichGen operator agent (paper mode).

Run:  python3 -m unittest discover -s tests -v
from ~/workspace/rich_gang_os/richgen_operator/

No network beyond a localhost HTTP server spun up in-test. No
keys, no deployment, no real funds. Amounts are integer minor
units; the split is exact integer math (agent share floored,
remainder to Richard).
"""
import json
import secrets
import sys
import tempfile
import threading
import unittest
from datetime import datetime, time, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent
                       / "workflows"))

import ed25519_rfc8032 as ed  # noqa: E402
from approval import NonceStore, sign_request  # noqa: E402
from approval_gate import ApprovalGate  # noqa: E402
from ledger import LedgerValidationError, ProfitLedger  # noqa: E402
from richgen_operator import (  # noqa: E402
    BASE_BPS,
    FIRST_HOUR_BPS,
    OperatingWindow,
    PayoutEngine,
    RichGenOperator,
    StakingTracker,
    check_site,
    extract_claimed_figures,
)

CHI = ZoneInfo("America/Chicago")
UTC = timezone.utc

DEPLOYED_AT = datetime(2026, 11, 15, 12, 0, 0, tzinfo=UTC)


def _event(*, net_proceeds=100_000, cost=50_000, direct=0,
           converted=True, event_time=None, source="test-trade"):
    """Helper: an event with net profit = proceeds - cost - direct."""
    return {
        "source": source,
        "asset": "USDC",
        "proceeds_minor": net_proceeds,
        "cost_basis_minor": cost,
        "direct_costs_minor": direct,
        "converted": converted,
        "conversion_evidence": "tx:TESTEVIDENCE" if converted else None,
        "event_time": (event_time or DEPLOYED_AT).isoformat(),
    }


# ---------------------------------------------------------------- split math

class TestSplitMath(unittest.TestCase):
    def test_base_2pct(self):
        # net 50,000 -> agent 1,000 (2%), Richard 49,000.
        engine = PayoutEngine(deployed_at=DEPLOYED_AT)
        result = engine.compute({**_event(), "id": 0,
                                 "event_time": (DEPLOYED_AT
                                                + timedelta(days=2)).isoformat()})
        self.assertEqual(result["status"], "SETTLED_CONVERTED")
        self.assertEqual(result["tier_bps"], BASE_BPS)
        self.assertEqual(result["net_profit_minor"], 50_000)
        self.assertEqual(result["agent_share_minor"], 1_000)
        self.assertEqual(result["richard_share_minor"], 49_000)

    def test_first_hour_3pct_and_tier_lock(self):
        engine = PayoutEngine(deployed_at=DEPLOYED_AT)
        first = engine.compute({**_event(), "id": 0,
                                "event_time": (DEPLOYED_AT
                                               + timedelta(minutes=30)).isoformat()})
        self.assertEqual(first["tier_bps"], FIRST_HOUR_BPS)
        self.assertEqual(first["agent_share_minor"], 1_500)
        self.assertEqual(first["richard_share_minor"], 48_500)
        self.assertTrue(engine.tier_locked_3pct)
        # A later event, well outside the window, still pays 3%.
        later = engine.compute({**_event(), "id": 1,
                                "event_time": (DEPLOYED_AT
                                               + timedelta(days=5)).isoformat()})
        self.assertEqual(later["tier_bps"], FIRST_HOUR_BPS)
        self.assertEqual(later["agent_share_minor"], 1_500)

    def test_first_hour_boundary_inclusive_end(self):
        engine = PayoutEngine(deployed_at=DEPLOYED_AT)
        at_edge = engine.compute({**_event(), "id": 0,
                                  "event_time": (DEPLOYED_AT
                                                 + timedelta(seconds=3600)).isoformat()})
        self.assertEqual(at_edge["tier_bps"], FIRST_HOUR_BPS)
        self.assertTrue(engine.tier_locked_3pct)

    def test_one_second_past_window_no_lock(self):
        engine = PayoutEngine(deployed_at=DEPLOYED_AT)
        late = engine.compute({**_event(), "id": 0,
                               "event_time": (DEPLOYED_AT
                                              + timedelta(seconds=3601)).isoformat()})
        self.assertEqual(late["tier_bps"], BASE_BPS)
        self.assertFalse(engine.tier_locked_3pct)

    def test_loss_pays_nothing(self):
        engine = PayoutEngine(deployed_at=DEPLOYED_AT)
        loss = engine.compute({**_event(net_proceeds=40_000), "id": 0,
                               "event_time": (DEPLOYED_AT
                                              + timedelta(minutes=10)).isoformat()})
        self.assertEqual(loss["net_profit_minor"], -10_000)
        self.assertEqual(loss["status"], "LOSS_NO_PAYOUT")
        self.assertEqual(loss["agent_share_minor"], 0)
        self.assertEqual(loss["richard_share_minor"], 0)
        # A loss inside the first hour does NOT lock the 3% tier.
        self.assertFalse(engine.tier_locked_3pct)

    def test_unconverted_excluded_and_no_tier_trigger(self):
        engine = PayoutEngine(deployed_at=DEPLOYED_AT)
        unconverted = engine.compute(
            {**_event(converted=False), "id": 0,
             "event_time": (DEPLOYED_AT + timedelta(minutes=10)).isoformat()})
        self.assertEqual(unconverted["status"], "EXCLUDED_UNCONVERTED")
        self.assertEqual(unconverted["agent_share_minor"], 0)
        self.assertFalse(engine.tier_locked_3pct)

    def test_gross_volume_never_split(self):
        # $10,000 gross throughput, $9,900 cost -> net $100.
        # Agent gets 2% of $100, not 2% of $10,000.
        engine = PayoutEngine(deployed_at=DEPLOYED_AT)
        result = engine.compute({**_event(net_proceeds=1_000_000,
                                          cost=990_000), "id": 0,
                                 "event_time": (DEPLOYED_AT
                                                + timedelta(days=1)).isoformat()})
        self.assertEqual(result["net_profit_minor"], 10_000)
        self.assertEqual(result["agent_share_minor"], 200)
        self.assertEqual(result["richard_share_minor"], 9_800)

    def test_no_deployment_means_no_first_hour(self):
        engine = PayoutEngine(deployed_at=None)
        result = engine.compute({**_event(), "id": 0})
        self.assertEqual(result["tier_bps"], BASE_BPS)
        self.assertFalse(engine.tier_locked_3pct)

    def test_compute_all_totals_count_settled_only(self):
        engine = PayoutEngine(deployed_at=DEPLOYED_AT)
        events = [
            {**_event(), "id": 0,
             "event_time": (DEPLOYED_AT + timedelta(days=1)).isoformat()},
            {**_event(converted=False), "id": 1,
             "event_time": (DEPLOYED_AT + timedelta(days=1)).isoformat()},
            {**_event(net_proceeds=40_000), "id": 2,
             "event_time": (DEPLOYED_AT + timedelta(days=1)).isoformat()},
        ]
        totals = engine.compute_all(events)["totals"]
        self.assertEqual(totals["events_total"], 3)
        self.assertEqual(totals["events_settled_converted"], 1)
        self.assertEqual(totals["net_profit_minor"], 50_000)
        self.assertEqual(totals["agent_share_minor"], 1_000)
        self.assertEqual(totals["richard_share_minor"], 49_000)


# ---------------------------------------------------------------- ledger

class TestLedger(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "ledger.json"

    def tearDown(self):
        self.tmp.cleanup()

    def test_empty_ledger_loads(self):
        self.path.write_text(json.dumps({"version": 1, "events": []}))
        self.assertEqual(len(ProfitLedger(self.path)), 0)

    def test_record_and_reload_with_hash_chain(self):
        ledger = ProfitLedger(self.path)
        first = ledger.record(_event())
        second = ledger.record(_event(source="test-trade-2"))
        self.assertEqual(first["id"], 0)
        self.assertEqual(second["prev_hash"], first["hash"])
        reloaded = ProfitLedger(self.path)
        self.assertEqual(len(reloaded), 2)
        self.assertEqual(reloaded.events[1]["hash"], second["hash"])

    def test_tamper_detected(self):
        ledger = ProfitLedger(self.path)
        ledger.record(_event())
        data = json.loads(self.path.read_text())
        data["events"][0]["proceeds_minor"] = 999_999
        self.path.write_text(json.dumps(data))
        with self.assertRaises(LedgerValidationError):
            ProfitLedger(self.path)

    def test_rejects_missing_source(self):
        event = _event()
        del event["source"]
        with self.assertRaises(LedgerValidationError):
            ProfitLedger(self.path).record(event)

    def test_rejects_negative_amount(self):
        with self.assertRaises(LedgerValidationError):
            ProfitLedger(self.path).record(_event(net_proceeds=-1))

    def test_rejects_non_integer_amount(self):
        with self.assertRaises(LedgerValidationError):
            ProfitLedger(self.path).record(_event(net_proceeds=10.5))

    def test_rejects_converted_without_evidence(self):
        event = _event()
        event["conversion_evidence"] = ""
        with self.assertRaises(LedgerValidationError):
            ProfitLedger(self.path).record(event)

    def test_rejects_unconverted_with_evidence(self):
        event = _event(converted=False)
        event["conversion_evidence"] = "tx:SHOULDNOTBEHERE"
        with self.assertRaises(LedgerValidationError):
            ProfitLedger(self.path).record(event)

    def test_rejects_naive_event_time(self):
        event = _event()
        event["event_time"] = "2026-11-15T12:00:00"
        with self.assertRaises(LedgerValidationError):
            ProfitLedger(self.path).record(event)

    def test_rejects_bad_event_time(self):
        event = _event()
        event["event_time"] = "not-a-date"
        with self.assertRaises(LedgerValidationError):
            ProfitLedger(self.path).record(event)


# ---------------------------------------------------------------- scheduler

class TestOperatingWindow(unittest.TestCase):
    def test_on_duty_inside_window(self):
        window = OperatingWindow()
        self.assertTrue(window.is_on_duty(
            datetime(2026, 11, 15, 10, 0, tzinfo=CHI)))
        self.assertEqual(window.status(
            datetime(2026, 11, 15, 10, 0, tzinfo=CHI)), "ON_DUTY")

    def test_time_off_outside_window(self):
        window = OperatingWindow()
        self.assertFalse(window.is_on_duty(
            datetime(2026, 11, 15, 20, 0, tzinfo=CHI)))
        self.assertEqual(window.status(
            datetime(2026, 11, 15, 20, 0, tzinfo=CHI)), "TIME_OFF")

    def test_midnight_crossing_window(self):
        window = OperatingWindow(start=time(20, 0), duration_hours=10)
        self.assertTrue(window.is_on_duty(
            datetime(2026, 11, 16, 2, 0, tzinfo=CHI)))
        self.assertFalse(window.is_on_duty(
            datetime(2026, 11, 16, 10, 0, tzinfo=CHI)))

    def test_duration_below_10_rejected(self):
        with self.assertRaises(ValueError):
            OperatingWindow(duration_hours=9)

    def test_duration_above_12_rejected(self):
        with self.assertRaises(ValueError):
            OperatingWindow(duration_hours=13)

    def test_duration_12_accepted(self):
        window = OperatingWindow(duration_hours=12)
        self.assertTrue(window.is_on_duty(
            datetime(2026, 11, 15, 20, 30, tzinfo=CHI)))


# ---------------------------------------------------------------- staking tracker

class TestStakingTracker(unittest.TestCase):
    def test_threshold_unset_nothing_flagged(self):
        tracker = StakingTracker()
        stake = tracker.record_stake(
            staker="anon", asset="SOL", amount_minor=10**12,
            event_time="2026-11-15T12:00:00+00:00")
        self.assertFalse(stake["high_value"])
        self.assertEqual(tracker.high_value_stakes(), [])

    def test_threshold_flags_at_and_above(self):
        tracker = StakingTracker()
        tracker.set_high_value_threshold(1_000_000)
        big = tracker.record_stake(
            staker="a", asset="SOL", amount_minor=1_000_000,
            event_time="2026-11-15T12:00:00+00:00")
        small = tracker.record_stake(
            staker="b", asset="SOL", amount_minor=999_999,
            event_time="2026-11-15T12:00:00+00:00")
        self.assertTrue(big["high_value"])
        self.assertFalse(small["high_value"])
        self.assertEqual(len(tracker.high_value_stakes()), 1)

    def test_zero_threshold_rejected(self):
        with self.assertRaises(ValueError):
            StakingTracker().set_high_value_threshold(0)


# ---------------------------------------------------------------- approval gate

class TestApprovalGate(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.nonces = NonceStore(Path(self.tmp.name) / "used_nonces.json")
        self.sk = secrets.token_bytes(32)
        self.pk = ed.publickey(self.sk)

    def tearDown(self):
        self.tmp.cleanup()

    def _gate(self):
        return ApprovalGate(mode="paper", operator_pk=self.pk)

    def _valid_artifact(self):
        gate = self._gate()
        request = gate.draft_request(action="payout", params={"amount": 100},
                                     run_id="run-test")
        return request, sign_request(request, self.sk, self.pk)

    def test_paper_mode_refuses_even_with_valid_artifact(self):
        gate = self._gate()
        request, artifact = self._valid_artifact()
        ok, reason = gate.attempt_value_action(
            action="payout", params={"amount": 100},
            artifact=artifact, request=request, nonce_store=self.nonces)
        self.assertFalse(ok)
        self.assertIn("paper_mode", reason)

    def test_paper_mode_refuses_without_artifact(self):
        gate = self._gate()
        ok, reason = gate.attempt_value_action(
            action="payout", params={"amount": 100})
        self.assertFalse(ok)
        self.assertIn("paper_mode", reason)

    def test_live_mode_cannot_be_constructed(self):
        with self.assertRaises(RuntimeError):
            ApprovalGate(mode="live", operator_pk=self.pk)

    def test_verify_missing_artifact_denied(self):
        gate = self._gate()
        request, _ = self._valid_artifact()
        ok, reason = gate.verify_presented_approval(
            None, request, self.nonces)
        self.assertFalse(ok)
        self.assertIn("no approval artifact", reason)

    def test_verify_forged_signature_denied(self):
        gate = self._gate()
        request, artifact = self._valid_artifact()
        forged = dict(artifact)
        sig = bytearray(__import__("base64").b64decode(
            forged["signature_b64"]))
        sig[0] ^= 0xFF
        forged["signature_b64"] = __import__("base64").b64encode(
            bytes(sig)).decode()
        ok, reason = gate.verify_presented_approval(
            forged, request, self.nonces)
        self.assertFalse(ok)
        self.assertIn("signature verification failed", reason)

    def test_verify_valid_artifact_passes(self):
        # Verification only — this does NOT execute anything and
        # does NOT make paper mode execute either (see test above).
        gate = self._gate()
        request, artifact = self._valid_artifact()
        ok, reason = gate.verify_presented_approval(
            artifact, request, self.nonces)
        self.assertTrue(ok, reason)

    def test_verify_replay_denied(self):
        gate = self._gate()
        request, artifact = self._valid_artifact()
        ok, _ = gate.verify_presented_approval(
            artifact, request, self.nonces)
        self.assertTrue(ok)
        ok2, reason2 = gate.verify_presented_approval(
            artifact, request, self.nonces)
        self.assertFalse(ok2)
        self.assertIn("already consumed", reason2)


# ---------------------------------------------------------------- site health

SAMPLE_HTML = """<html><head><title>RichGen</title></head><body>
<h1>RichGen - DeFi Staking Protocol</h1>
<p>TVL: $47.83M</p><p>APY: 14.7%</p><p>RICH price: $0.0487</p>
<p>Stakers: 12,400</p></body></html>"""


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        body = SAMPLE_HTML.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class TestSiteHealth(unittest.TestCase):
    def test_claimed_figures_labelled_unverified_demo(self):
        figures = extract_claimed_figures(SAMPLE_HTML)
        self.assertTrue(len(figures) >= 3)
        for fig in figures:
            self.assertEqual(fig["status"], "UNVERIFIED DEMO")
        labels = " ".join(f["label"] for f in figures).lower()
        self.assertIn("tvl", labels)

    def test_check_site_against_local_server(self):
        server = HTTPServer(("127.0.0.1", 0), _Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            result = check_site(
                f"http://127.0.0.1:{server.server_address[1]}/")
        finally:
            server.shutdown()
            server.server_close()
        self.assertTrue(result["reachable"])
        self.assertEqual(result["http_status"], 200)
        self.assertTrue(any("tvl" in f["label"].lower()
                            for f in result["claimed_figures"]))

    def test_check_site_unreachable(self):
        result = check_site("http://127.0.0.1:1/")
        self.assertFalse(result["reachable"])
        self.assertIsNotNone(result["error"])


# ---------------------------------------------------------------- operator cycle

class TestOperatorCycle(unittest.TestCase):
    def test_paper_cycle_with_empty_ledger(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger_path = Path(tmp) / "ledger.json"
            ledger_path.write_text(json.dumps({"version": 1, "events": []}))
            operator = RichGenOperator(ledger_path)
            cycle = operator.run_cycle(
                now=datetime(2026, 11, 15, 10, 0, tzinfo=CHI))
            self.assertEqual(cycle["mode"], "PAPER")
            self.assertEqual(cycle["duty_status"], "ON_DUTY")
            self.assertEqual(cycle["ledger"]["payouts"]["totals"]
                             ["events_total"], 0)
            self.assertEqual(cycle["approval"]["real_value_actions"],
                             "REFUSED_IN_PAPER_MODE")
            self.assertFalse(cycle["deployed"])

    def test_request_drafts_but_never_approves(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger_path = Path(tmp) / "ledger.json"
            ledger_path.write_text(json.dumps({"version": 1, "events": []}))
            operator = RichGenOperator(ledger_path)
            request = operator.request_value_action(
                action="payout", params={"amount_minor": 1000},
                run_id="run-draft")
            self.assertEqual(request["action"], "payout")
            self.assertEqual(request["gate"], "RICHARD_APPROVAL_REQUIRED")
            self.assertNotIn("signature_b64", request)


# ---------------------------------------------------------------- round 2

class TestLedgerRound2(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "ledger.json"

    def tearDown(self):
        self.tmp.cleanup()

    def test_exact_duplicate_refused_no_double_pay(self):
        ledger = ProfitLedger(self.path)
        ledger.record(_event())
        with self.assertRaises(LedgerValidationError):
            ledger.record(_event())
        self.assertEqual(len(ProfitLedger(self.path)), 1)

    def test_two_instances_chain_onto_each_other(self):
        # Interleaved instances must not overwrite each other
        # (last-writer-wins would lose an event / fork the chain).
        a = ProfitLedger(self.path)
        b = ProfitLedger(self.path)
        a.record(_event(source="from-a"))
        b.record(_event(source="from-b"))
        reloaded = ProfitLedger(self.path)
        self.assertEqual(len(reloaded), 2)
        self.assertEqual([e["source"] for e in reloaded.events],
                         ["from-a", "from-b"])

    def test_future_dated_event_refused(self):
        future = datetime.now(timezone.utc) + timedelta(days=30)
        with self.assertRaises(LedgerValidationError):
            ProfitLedger(self.path).record(
                _event(event_time=future))
        self.assertFalse(self.path.exists())

    def test_recomputed_hash_chain_still_schema_checked(self):
        # Hash chain is tamper-evidence, not authenticity: an
        # attacker who recomputes hashes must still fail schema.
        import hashlib as _hl
        ledger = ProfitLedger(self.path)
        ledger.record(_event())
        data = json.loads(self.path.read_text())
        ev = data["events"][0]
        ev["proceeds_minor"] = -5
        body = {k: v for k, v in ev.items() if k != "hash"}
        ev["hash"] = _hl.sha256(json.dumps(
            body, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        self.path.write_text(json.dumps(data))
        with self.assertRaises(LedgerValidationError):
            ProfitLedger(self.path)

    def test_absurd_magnitude_refused(self):
        with self.assertRaises(LedgerValidationError):
            ProfitLedger(self.path).record(_event(net_proceeds=2**200))


class TestOperatorRound2(unittest.TestCase):
    def test_check_site_refuses_file_scheme(self):
        result = check_site("file:///etc/passwd")
        self.assertFalse(result["reachable"])
        self.assertIn("refused non-http", result["error"])

    def test_check_site_refuses_bad_timeout(self):
        result = check_site("https://example.invalid", timeout=0)
        self.assertFalse(result["reachable"])
        self.assertIn("timeout", result["error"])

    def test_pre_deployment_event_never_earns_first_hour_rate(self):
        engine = PayoutEngine(deployed_at=DEPLOYED_AT)
        # First-hour profit locks the 3% tier...
        first = dict(_event(event_time=DEPLOYED_AT + timedelta(minutes=5)),
                     id=0)
        self.assertEqual(engine.compute(first)["tier_bps"], 300)
        # ...but profit timestamped BEFORE deployment, recorded
        # late, stays at the 2% base rate.
        late = dict(_event(event_time=DEPLOYED_AT - timedelta(days=1)),
                    id=1)
        result = engine.compute(late)
        self.assertEqual(result["tier_bps"], 200)
        self.assertEqual(result["agent_share_minor"],
                         result["net_profit_minor"] * 200 // 10000)

    def test_naive_now_refused_by_window(self):
        with self.assertRaises(ValueError):
            OperatingWindow().is_on_duty(datetime(2026, 11, 15, 10, 0))

    def test_fractional_duration_refused(self):
        with self.assertRaises(ValueError):
            OperatingWindow(duration_hours=10.5)


if __name__ == "__main__":
    unittest.main()
