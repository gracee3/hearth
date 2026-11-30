"""Exercise SSH argument boundaries and read-only dispatch without a network."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


class InstallerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        self.capture = self.directory / "capture.json"
        ssh = self.directory / "ssh"
        ssh.write_text(
            f"#!{sys.executable}\n"
            "import json, os, sys\n"
            "with open(os.environ['HEARTH_TEST_CAPTURE'], 'w') as output:\n"
            "    json.dump({'args': sys.argv[1:], 'script': sys.stdin.read()}, output)\n"
        )
        ssh.chmod(0o755)
        self.env = {
            **os.environ,
            "PATH": str(self.directory) + os.pathsep + os.environ["PATH"],
            "HEARTH_TEST_CAPTURE": str(self.capture),
        }

    def invoke(self, *args):
        return subprocess.run(
            ["bash", str(ROOT / "install.sh"), *args],
            env=self.env, capture_output=True, text=True, check=False,
        )

    def test_default_is_read_only_and_verifies_host_keys(self):
        result = self.invoke("admin@pi.local")
        self.assertEqual(result.returncode, 0, result.stderr)
        call = json.loads(self.capture.read_text())
        self.assertIn("StrictHostKeyChecking=yes", call["args"])
        self.assertIn("BatchMode=yes", call["args"])
        self.assertEqual(call["args"][-3:], ["--", "admin@pi.local", "bash -s"])
        self.assertEqual(call["script"], (ROOT / "scripts/preflight.sh").read_text())

    def test_identity_is_one_argument_and_wifi_dispatch_is_read_only(self):
        # These shell characters must stay literal, including in a spaced path.
        key = self.directory / "identity $(touch unexpected) `literal`"
        key.touch()
        result = self.invoke("--wifi-discover", "--identity", str(key), "admin@pi.local")
        self.assertEqual(result.returncode, 0, result.stderr)
        call = json.loads(self.capture.read_text())
        index = call["args"].index("-i")
        self.assertEqual(call["args"][index + 1], str(key))
        self.assertIn("IdentitiesOnly=yes", call["args"])
        self.assertEqual(call["script"], (ROOT / "scripts/discover-wifi.sh").read_text())

    def test_browser_modes_transfer_reviewed_payload(self):
        for mode in ('check', 'plan', 'apply', 'rollback'):
            with self.subTest(mode=mode):
                result = self.invoke('--browser', '--' + mode, 'admin@pi.local')
                self.assertEqual(result.returncode, 0, result.stderr)
                call = json.loads(self.capture.read_text())
                payload = json.loads(call['script'])
                self.assertEqual(payload['mode'], mode)
                self.assertEqual(payload['lock']['playwright'], '1.65.2')
                self.assertEqual(payload['source'], (ROOT / 'scripts/provision-browser.py').read_text())
                self.assertIn('sudo -n python3 -c', call['args'][-1])
                self.assertEqual(subprocess.run(['bash', '-n', '-c', call['args'][-1]], capture_output=True).returncode, 0)

    def test_captive_dispatch_is_optional_and_complete(self):
        for mode in ('check','plan','apply','rollback'):
            result=self.invoke('--captive','--'+mode,'admin@pi.local')
            self.assertEqual(result.returncode,0,result.stderr)
            call=json.loads(self.capture.read_text())
            payload=json.loads(call['script'])
            self.assertEqual(payload['mode'],mode)
            self.assertIn('worker.py',payload['files'])
            self.assertIn('watchguard-acceptance-v1.json',payload['files'])
            self.assertIn('hearth-captive.service',payload['files'])
            self.assertEqual(payload['browser']['lock']['playwright'],'1.65.2')

    def test_invalid_requests_never_invoke_ssh(self):
        for args in (
            ["--apply", "admin@pi.local"],
            ["--identity"],
            ["--identity", str(self.directory / "missing"), "admin@pi.local"],
            ["--unknown", "admin@pi.local"],
            ["--captive", "--browser", "admin@pi.local"],
            ["--captive", "--wifi-discover", "admin@pi.local"],
            ["-oProxyCommand=unexpected"],
            ["admin@pi.local;unexpected"],
        ):
            with self.subTest(args=args):
                self.assertEqual(self.invoke(*args).returncode, 2)
                self.assertFalse(self.capture.exists())


if __name__ == "__main__":
    unittest.main()
