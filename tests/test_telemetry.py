import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from dns import policy
from telemetry import collector


class TelemetryTest(unittest.TestCase):
    def test_collects_only_bounded_fields_and_distinguishes_zero_from_missing(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            statistics = root / "class/net/wan-wifi/statistics"
            statistics.mkdir(parents=True)
            (statistics / "rx_bytes").write_text("0")
            health = root / "health.json"
            health.write_text(json.dumps({
                "version": 1, "sampled_at": 100, "active": "wan-wifi",
                "wans": {"wan-wifi": {"state": "offline", "packet_loss_ratio": 1,
                                     "rtt_seconds": float("inf"), "secret": "private"}}
            }))
            with patch.object(collector, "command", side_effect=[
                "throttled=0x0\n", "Connected to AA:AA:AA:AA:AA:AA\n\tsignal: -42 dBm\n"
            ]):
                sample = collector.collect(root, health, now=100)
            status = root / "status.json"
            collector.publish(status, json.dumps(sample))
            self.assertNotIn("private", status.read_text())
            self.assertNotIn("AA:AA", status.read_text())
            metrics = collector.prometheus(sample)
            self.assertIn('hearth_wan_online{wan="wan-wifi"} 0', metrics)
            self.assertIn('hearth_wan_rx_bytes_total{wan="wan-wifi"} 0', metrics)
            self.assertIn('hearth_wifi_signal_dbm{wan="wan-wifi"} -42', metrics)
            self.assertNotIn("hearth_wan_rtt_seconds", metrics)
            self.assertNotIn("hearth_wan_tx_bytes_total", metrics)
            self.assertEqual(collector.read_health(health, 191), {})


class PolicyTest(unittest.TestCase):
    def test_policy_renders_local_names_and_client_specific_allow_rules(self):
        rendered = policy.rules({"version": 1, "local_names": {"printer.home.arpa": "10.42.0.20"},
                                 "blocked_domains": ["Track.Example."],
                                 "exceptions": {"10.42.0.25": ["track.example"]}})
        self.assertIn("||track.example^", rendered)
        self.assertIn("@@||track.example^$client=10.42.0.25,important", rendered)
        self.assertIn("|printer.home.arpa|$dnsrewrite=10.42.0.20", rendered)

    def test_kids_blocks_are_scoped_to_the_pilot_address(self):
        fixture = Path(__file__).resolve().parents[1] / "dns/kids.example.json"
        rendered = policy.rules(json.loads(fixture.read_text()))
        self.assertIn("||youtube.com^$client=10.42.0.50", rendered)
        self.assertTrue(all(rule.endswith("$client=10.42.0.50")
                            for rule in rendered if rule.startswith("||")))
        for store in ("apple.com", "play.google.com", "googleapis.com"):
            self.assertNotIn(f"||{store}^$client=10.42.0.50", rendered)

    def test_policy_rejects_foreign_clients_and_rule_injection(self):
        for settings in ({"exceptions": {"10.42.20.5": ["track.example"]}},
                         {"blocked_domains": ["track.example^$important"]},
                         {"local_names": {"hearth.home.arpa": "10.42.0.3"}}):
            with self.subTest(settings=settings), self.assertRaises(ValueError):
                policy.rules({"version": 1, **settings})
