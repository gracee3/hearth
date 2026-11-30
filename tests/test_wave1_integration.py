import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from portal import server
from telemetry import collector
from wan import health


class WaveOneIntegrationTests(unittest.TestCase):
    def test_wan_health_reaches_dashboard_and_textfile(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            health_path = root / "wan.json"
            status_path = root / "dashboard.json"
            statistics = root / "class/net/wan-wifi/statistics"
            statistics.mkdir(parents=True)
            (statistics / "rx_bytes").write_text("1234")
            (statistics / "tx_bytes").write_text("5678")
            with patch.object(health, "observe") as observe:
                def observation(name, target, old, https_host=None):
                    if name == "wan-wifi":
                        return {"state": "online", "rtt_seconds": 0.02, "packet_loss_ratio": 0.0}
                    return {"state": "absent", "rtt_seconds": None, "packet_loss_ratio": None}

                observe.side_effect = observation
                sample = health.sample(health_path, "1.1.1.1")
            health.publish(health_path, sample)
            with patch.object(collector, "command", return_value=""):
                telemetry = collector.collect(root, health_path, sample["sampled_at"] + 1)
            collector.publish(status_path, json.dumps(telemetry))

            metrics = collector.prometheus(telemetry)
            self.assertIn('hearth_wan_rtt_seconds{wan="wan-wifi"} 0.02', metrics)
            self.assertIn('hearth_wan_rx_bytes_total{wan="wan-wifi"} 1234', metrics)
            with patch.object(server, "TELEMETRY", status_path):
                summary = server.network_summary()
            self.assertEqual(summary["active"], "wan-wifi")
            self.assertEqual(summary["wans"]["wan-wifi"], "online")
            self.assertEqual(summary["wans"]["wan-sat"], "absent")
