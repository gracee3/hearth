import importlib.util
from pathlib import Path
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("starlink", ROOT / "scripts/provision-starlink.py")
starlink = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(starlink)


class StarlinkProvisionTests(unittest.TestCase):
    def test_persistent_revision_preserves_existing_rules(self):
        baseline = (ROOT / "config/nftables/hearth-trusted-router.nft").read_bytes()
        revision = starlink.firewall_revision(baseline)
        unchanged = b"".join(line for line in revision.splitlines(keepends=True)
                             if b'comment "hearth-starlink-' not in line)
        self.assertEqual(unchanged, baseline)
        self.assertEqual(revision.count(b'comment "hearth-starlink-'), 3)

    def test_live_rules_are_added_and_removed_by_owned_handles(self):
        with patch.object(starlink, "run") as run:
            starlink.transaction(True)
            additions = run.call_args.kwargs["data"].splitlines()
            self.assertEqual(len(additions), 3)
            self.assertTrue(all(line.startswith("add rule ") for line in additions))
            with patch.object(starlink, "handles", return_value={
                    "hearth-starlink-out": ("inet", "hearth", "forward", 17)}):
                starlink.transaction(False)
            self.assertEqual(run.call_args.kwargs["data"], "delete rule inet hearth forward handle 17\n")
