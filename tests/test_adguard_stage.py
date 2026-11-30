import hashlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from dns import stage

LAB_HASH = "$2b$10$" + "a" * 53


class AdGuardStagingTest(unittest.TestCase):
    def test_archive_requires_exact_size_and_hash(self):
        payload = b"fake archive"
        pin = {"assets": {"linux_arm64": {
            "bytes": len(payload), "sha256": hashlib.sha256(payload).hexdigest()
        }}}
        with tempfile.TemporaryDirectory() as directory, patch.object(stage, "LOCK", pin):
            archive = Path(directory) / "archive"
            archive.write_bytes(payload)
            stage.verify_archive(archive, "linux_arm64")
            for corrupted in (b"fake archivE", b"truncated", payload + b"oversized"):
                with self.subTest(payload=corrupted), self.assertRaises(ValueError):
                    archive.write_bytes(corrupted)
                    stage.verify_archive(archive, "linux_arm64")

    def test_config_uses_only_lab_ports_and_reviewed_rules(self):
        config = stage.render({"version": 1, "blocked_domains": ["ads.test"]},
                              LAB_HASH, "127.0.0.53:53", 1053, 13000)
        self.assertEqual(config["http"]["address"], "127.0.0.1:13000")
        self.assertEqual(config["dns"]["bind_hosts"], ["127.0.0.1"])
        self.assertEqual(config["dns"]["upstream_dns"], ["127.0.0.53:53"])
        self.assertEqual(config["dns"]["fallback_dns"], [])
        self.assertFalse(config["dhcp"]["enabled"])
        self.assertFalse(config["querylog"]["enabled"])
        self.assertEqual(config["filters"], [])
        self.assertIn("||ads.test^", config["user_rules"])

    def test_rejects_recursive_or_external_upstream_and_insecure_config(self):
        for settings in (
                (LAB_HASH, "127.0.0.1:1053", 1053, 13000),
                (LAB_HASH, "1.1.1.1:53", 1053, 13000),
                (LAB_HASH, "127.0.0.1:1153", 53, 13000),
                (LAB_HASH, "127.0.0.1:1153", 1053, 1053),
                ("plaintext", "127.0.0.1:1153", 1053, 13000)):
            with self.subTest(settings=settings), self.assertRaises(ValueError):
                stage.render({"version": 1}, *settings)
