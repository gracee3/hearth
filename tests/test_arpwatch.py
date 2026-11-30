from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from monitoring.arpwatch import events, preflight


class ArpwatchTests(unittest.TestCase):
    def test_bounded_counts_use_only_known_subjects(self):
        sample = ["Subject: new station (10.42.0.20) (from file)"]
        sample += ["metadata"] * events.LINES
        sample += [
            "Subject: new station (10.42.0.21) (from file)",
            "Subject: changed ethernet address (10.42.0.21) (from file)",
            "Subject: flip flop (10.42.0.21) (from file)",
            "ethernet address: 02:00:00:00:02:01",
        ]
        result = events.summarize(sample)
        self.assertEqual(result["new_station"], 1)
        self.assertEqual(result["changed_address"], 1)
        self.assertEqual(result["address_flip_flop"], 1)
        self.assertEqual(sum(result.values()), 3)
        self.assertNotIn("10.42.0.21", str(result))

    def test_preflight_detects_stock_instance_without_selecting_it(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "class/net/br-lan/bridge").mkdir(parents=True)
            binary = root / "arpwatch"
            binary.touch()
            with patch.object(preflight, "output", side_effect=(
                    "  Candidate: 2.1a15-9\n",
                    "arpwatch@eth0.service loaded active running stock\n", "inactive\n")):
                state = preflight.preflight(root, binary)
            self.assertTrue(state["stock_service_active"])
            self.assertFalse(state["hearth_service_active"])
            self.assertTrue(state["bridge_present"])
            self.assertEqual(state["interface"], "br-lan")
