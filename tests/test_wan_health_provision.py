import importlib.util
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

SPEC = importlib.util.spec_from_file_location(
    "wan_health_provision", Path(__file__).resolve().parents[1] / "scripts/provision-wan-health.py"
)
provision = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(provision)


class WanProvisionTests(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        root = Path(workspace.name)
        units = root / "units"
        units.mkdir()
        self.install = provision.Provisioner(root / "wan-health", units)
        self.commands = []
        self.fail_start = False
        commands = patch.object(provision, "run", side_effect=self.command)
        commands.start()
        self.addCleanup(commands.stop)
        tools = patch.object(provision, "TOOLS", ())
        tools.start()
        self.addCleanup(tools.stop)

    def command(self, *args):
        self.commands.append(args)
        if self.fail_start and args[1] == "start":
            raise subprocess.CalledProcessError(1, args)
        return subprocess.CompletedProcess(args, 0, "not-found\n", "")

    def test_first_apply_repeat_and_owned_rollback(self):
        self.assertFalse(self.install.check()["installed"])
        self.assertEqual(self.commands, [])
        self.assertTrue(self.install.apply("1.1.1.1")["changed"])
        original = {path: path.stat().st_mtime_ns for path in self.install.paths.values()}
        self.commands.clear()
        self.assertFalse(self.install.apply("1.1.1.1")["changed"])
        self.assertEqual({path: path.stat().st_mtime_ns for path in original}, original)
        self.assertFalse(any(cmd[1] in ("start", "enable", "daemon-reload") for cmd in self.commands))
        self.assertTrue(self.install.rollback()["changed"])
        self.assertFalse(self.install.rollback()["changed"])

    def test_activation_failure_cleans_owned_install(self):
        self.fail_start = True
        with self.assertRaises(subprocess.CalledProcessError):
            self.install.apply("1.1.1.1")
        self.assertFalse(self.install.base.exists())
        self.assertTrue(all(not path.exists() for path in self.install.paths.values()))

    def test_refuses_unmanaged_unit(self):
        unit = self.install.paths[provision.TIMER]
        unit.write_text("foreign")
        with self.assertRaisesRegex(RuntimeError, "unmanaged"):
            self.install.apply("1.1.1.1")
        self.assertEqual(unit.read_text(), "foreign")
        self.assertEqual(self.commands, [])

    def test_refuses_changed_target_without_retiring(self):
        self.install.apply("1.1.1.1")
        with self.assertRaisesRegex(RuntimeError, "Retire"):
            self.install.apply("8.8.8.8")
        self.assertIn("1.1.1.1", self.install.paths["wan-health.env"].read_text())
