from pathlib import Path
import socket
import struct
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from qos import preflight
from wan import health


class HealthTests(unittest.TestCase):
    @patch.object(health, "lease", return_value=("unknown", (3, "192.0.2.2", "192.0.2.1", "192.0.2.1")))
    @patch.object(health, "dns_ok", return_value=True)
    @patch.object(health, "ping", return_value=(0.01, 0))
    def test_hysteresis_and_unplug(self, ping, dns, lease):
        first = health.observe("wan-sat", "1.1.1.1", {})
        self.assertEqual(first["state"], "unknown")
        row = health.observe("wan-sat", "1.1.1.1", first)
        self.assertEqual(row["state"], "online")
        dns.return_value = False
        for expected in ("online", "online", "offline"):
            row = health.observe("wan-sat", "1.1.1.1", row)
            self.assertEqual(row["state"], expected)
        lease.return_value = ("absent", None)
        self.assertEqual(health.observe("wan-sat", "1.1.1.1", row)["state"], "absent")

    def test_https_evidence_does_not_depend_on_icmp_and_roam_resets_it(self):
        details = (3, "192.0.2.2", "192.0.2.1", "192.0.2.1")
        with patch.object(health, "lease", return_value=("unknown", details)), \
             patch.object(health, "ping", return_value=(None, 1)), \
             patch.object(health, "dns_ok", return_value=True), \
             patch.object(health, "probe_route_ready", return_value=True), \
             patch.object(health, "https_check", return_value=True) as https, \
             patch.object(health, "association", return_value="00:00:00:00:00:01") as association:
            first = health.observe("wan-wifi", "1.1.1.1", {}, "probe.example")
            second = health.observe("wan-wifi", "1.1.1.1", first, "probe.example")
            self.assertTrue(second["verified_https"])
            self.assertEqual(second["state"], "online")
            https.assert_called_with("wan-wifi", details[1], "1.1.1.1", "probe.example")
            association.return_value = "00:00:00:00:00:02"
            self.assertEqual(health.observe("wan-wifi", "1.1.1.1", second, "probe.example")["state"],
                             "unknown")

    @patch.object(health, "lease")
    @patch.object(health, "dns_ok", return_value=True)
    @patch.object(health, "ping", return_value=(0.01, 0))
    def test_lease_change_discards_measurements(self, ping, dns, lease):
        lease.side_effect = [("unknown", (3, "192.0.2.2", "192.0.2.1", "192.0.2.1")),
                             ("absent", None)]
        row = health.observe("wan-sat", "1.1.1.1", {})
        self.assertEqual(row, {"state": "unknown", "rtt_seconds": None, "packet_loss_ratio": None})

    def test_probe_route_requires_the_bound_wan_gateway(self):
        with patch.object(health.subprocess, "check_output") as command:
            for route in (b'[{"dev":"eth0"}]',
                          b'[{"dev":"wan-wifi","gateway":"192.0.2.1"}]',
                          b'[{"dev":"eth0","gateway":"192.0.2.3"}]'):
                command.return_value = route
                self.assertFalse(health.probe_route_ready("eth0", "192.0.2.2", "192.0.2.1", "1.1.1.1"))
            command.return_value = b'[{"dev":"eth0","gateway":"192.0.2.1"}]'
            self.assertTrue(health.probe_route_ready("eth0", "192.0.2.2", "192.0.2.1", "1.1.1.1"))

    def test_https_binds_source_and_rejects_redirect_without_following(self):
        with patch.object(health.socket, "socket") as factory, \
             patch.object(health.ssl, "create_default_context") as context:
            raw = factory.return_value.__enter__.return_value
            wrap = context.return_value.wrap_socket
            tls = wrap.return_value.__enter__.return_value
            tls.recv.return_value = b"HTTP/1.1 302 Found\r\n"
            self.assertFalse(health.https_check("eth0", "192.0.2.2", "1.1.1.1", "probe.example"))
            raw.setsockopt.assert_called_once_with(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, b"eth0\0")
            raw.bind.assert_called_once_with(("192.0.2.2", 0))
            raw.connect.assert_called_once_with(("1.1.1.1", 443))
            wrap.assert_called_once_with(raw, server_hostname="probe.example")
            tls.sendall.assert_called_once()

    @patch.object(health.socket, "socket")
    def test_dns_binds_before_connect_and_rejects_mismatched_transaction(self, socket_factory):
        sock = socket_factory.return_value.__enter__.return_value = MagicMock()
        question = health.PROBE_NAME + struct.pack("!HH", 1, 1)
        sock.recv.return_value = struct.pack("!6H", 9, 0x8180, 1, 1, 0, 0) + question + bytes(12)
        with patch.object(health.secrets, "randbits", return_value=8):
            self.assertFalse(health.dns_ok("wan-sat", "192.0.2.2", "192.0.2.1"))
        sock.setsockopt.assert_called_once_with(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, b"wan-sat\0")
        sock.bind.assert_called_once_with(("192.0.2.2", 0))
        self.assertLess([call[0] for call in sock.mock_calls].index("setsockopt"),
                        [call[0] for call in sock.mock_calls].index("connect"))

    @patch.object(health, "observe")
    def test_priority_and_stale_snapshot(self, observe):
        observe.side_effect = lambda *args: {"state": "online", "streak": 2,
                                             "rtt_seconds": 0.01, "packet_loss_ratio": 0}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "status.json"
            status = health.sample(path, "1.1.1.1")
            self.assertEqual(status["active"], "wan-sat")
            health.publish(path, status)
            self.assertTrue(health.recent(path, status["sampled_at"]))
            self.assertFalse(health.recent(path, status["sampled_at"] + 46))
            status["active"] = "wan-phone"
            health.publish(path, status)
            self.assertIsNone(health.checked_snapshot(path, status["sampled_at"]))

    @patch.object(preflight, "kernel_support", return_value="unverified")
    def test_shaping_proposal_never_activates(self, support):
        plan = preflight.proposal("wan-phone", 10, 20)
        self.assertFalse(plan["activation"])
        self.assertEqual(plan["ifb"], "ifb-wan-phone")
        self.assertIn("dual-srchost", plan["upload"]["cake_options"])
        self.assertIn("wash", plan["download"]["cake_options"])


if __name__ == "__main__":
    unittest.main()
