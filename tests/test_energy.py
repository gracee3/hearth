import json
from pathlib import Path
import tempfile
import unittest

from telemetry import collector, energy


class EnergyTests(unittest.TestCase):
    def test_manual_mode_and_battery_advice_are_independent(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            mode, battery = root / "mode", root / "battery.json"
            mode.write_text("full\n")
            data = {"version": 1, "sampled_at": 100, "source": "sim",
                    "soc_percent": 14, "charging": False}
            for soc, charging, suggested in (
                    (14, False, "critical"), (20, False, "conservation"),
                    (35, True, "normal"), (45, True, "recovery")):
                data.update(soc_percent=soc, charging=charging)
                battery.write_text(json.dumps(data))
                current = energy.collect(root, 101, "", mode, battery)
                self.assertEqual(current["mode"], "full")
                self.assertEqual(current["advisory_mode"], suggested)
            for now in (99, 221):
                self.assertIsNone(energy.collect(root, now, "", mode, battery)["battery"])
            data.update(soc_percent=False)
            battery.write_text(json.dumps(data))
            self.assertIsNone(energy.collect(root, 101, "", mode, battery)["battery"])

    def test_missing_sensors_and_invalid_mode_are_distinct(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            mode = root / "mode"
            initial = energy.collect(root, 100, "", mode, root / "missing")
            self.assertIsNone(initial["undervoltage"])
            self.assertIsNone(initial["advisory_mode"])
            self.assertEqual(initial["mode"], "normal")
            self.assertTrue(initial["mode_config_valid"])
            mode.write_text("bash\n")
            invalid = energy.collect(root, 100, "", mode, root / "missing")
            self.assertFalse(invalid["mode_config_valid"])

    def test_voltage_alarm_fallback_and_full_firmware_flags(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            sensor = root / "class/hwmon/hwmon1"
            sensor.mkdir(parents=True)
            (sensor / "name").write_text("rpi_volt\n")
            (sensor / "in0_lcrit_alarm").write_text("1\n")
            sample = collector.collect(root, root / "health", 100,
                                       mode_path=root / "mode", battery_path=root / "battery")
            self.assertTrue(sample["energy"]["undervoltage"])
            self.assertIn("hearth_system_undervoltage 1", collector.prometheus(sample))
            self.assertNotIn("hearth_battery_soc_ratio", collector.prometheus(sample))
            flags = energy.collect(root, 100, "throttled=0x50004\n", root / "mode", root / "battery")
            self.assertFalse(flags["undervoltage"])
            self.assertTrue(flags["undervoltage_since_boot"])
            self.assertTrue(flags["throttled"])
            self.assertTrue(flags["throttled_since_boot"])

    def test_starlink_alias_requires_its_profile_and_onboard_driver(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            physical = root / "class/net/eth0"
            (physical / "statistics").mkdir(parents=True)
            (physical / "device").mkdir()
            (physical / "device/driver").symlink_to("/sys/bus/platform/drivers/bcmgenet")
            (physical / "statistics/rx_bytes").write_text("281\n")
            profile = root / "starlink.network"
            result = collector.collect(root, root / "health", 100, starlink_profile=profile)
            self.assertEqual(result["wans"]["wan-sat"]["state"], "absent")
            profile.touch()
            result = collector.collect(root, root / "health", 100, starlink_profile=profile)
            self.assertEqual(result["wans"]["wan-sat"]["state"], "unknown")
            self.assertEqual(result["wans"]["wan-sat"]["rx_bytes_total"], 281)
