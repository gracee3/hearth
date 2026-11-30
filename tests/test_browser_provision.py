"""Provisioning contracts with fake platform/build operations; no root or internet."""
import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('browser_provision', ROOT / 'scripts/provision-browser.py')
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)


class Fake(m.Provisioner):
    def platform_issues(self):
        return []

    def apt_versions(self):
        return dict.fromkeys(self.lock['apt_packages'], 'test')

    def ensure_account(self):
        self.state.mkdir(parents=True, exist_ok=True)

    def check(self):
        # Account checks belong to real Pi validation; exercise release checks here.
        active = self.pointer('browser-current')
        issues = self.release_issues(active) if active else ['Missing environment']
        return dict(healthy=not issues, issues=issues, missing_apt=[], active=str(active), identity=self.identity)

    def owned_directory(self, path):
        if path.is_symlink():
            raise m.ProvisionError('Symlink directory')
        path.mkdir(parents=True, exist_ok=True)

    def release_issues(self, release, require_current=True):
        try:
            manifest = json.loads((release / 'manifest.json').read_text())
            if require_current and manifest['identity'] != self.identity:
                return ['Different identity']
            actual = m.tree_manifest(release)
            return [] if actual == manifest['files'] else ['Corrupt tree']
        except (OSError, ValueError):
            return ['Incomplete tree']

    def fetch(self, item, kind):
        self.events.append('fetch')

    def smoke(self, release, lock=None):
        self.events.append('smoke')
        return {'offline_network': True, 'renderer_seccomp': 2}

    def build(self, release):
        self.events.append('build')
        release.mkdir()
        (release / 'lock.json').write_text(json.dumps(self.lock))
        (release / 'smoke.py').write_text(self.smoke_source)
        if self.fail:
            raise m.ProvisionError('Interrupted build')
        report = self.smoke(release)
        manifest = dict(schema=1, identity=self.identity, files=m.tree_manifest(release))
        (release / 'manifest.json').write_text(json.dumps(manifest))
        return report


class BrowserProvisionTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.payload = dict(lock=json.loads((ROOT / 'provision/browser-lock.json').read_text()),
                            requirements=(ROOT / 'provision/browser-requirements.lock').read_text(), smoke='fixture')
        self.p = Fake(self.payload, self.root / 'base', self.root / 'cache', self.root / 'state')
        self.p.events, self.p.fail = [], False
        mock = patch.object(m.os, 'geteuid', return_value=0)
        mock.start()
        self.addCleanup(mock.stop)

    def test_fresh_repeat_and_read_only_offline_check(self):
        self.assertTrue(self.p.apply()['changed'])
        self.p.events.clear()
        before = {str(p): p.lstat().st_mtime_ns for p in self.root.rglob('*')}
        with patch.object(m.urllib.request, 'urlopen', side_effect=AssertionError('Network forbidden')):
            self.assertTrue(self.p.check()['healthy'])
            self.assertEqual(self.p.plan()['download_bytes'], 0)
            self.assertFalse(self.p.apply()['changed'])
        self.assertEqual(self.p.events, [])
        self.assertEqual(before, {str(p): p.lstat().st_mtime_ns for p in self.root.rglob('*')})

    def test_drift_is_detected_and_repaired(self):
        self.p.apply()
        active = self.p.pointer('browser-current')
        (active / 'smoke.py').write_text('corrupt')
        self.assertFalse(self.p.check()['healthy'])
        self.assertTrue(self.p.apply()['changed'])
        self.assertTrue(self.p.check()['healthy'])
        self.assertNotEqual(active, self.p.pointer('browser-current'))
        self.assertIsNone(self.p.pointer('browser-previous'))

    def test_failed_upgrade_preserves_current_then_rollback(self):
        self.p.apply()
        original = self.p.pointer('browser-current')
        self.p.identity = 'newidentity'
        self.p.fail = True
        with self.assertRaisesRegex(m.ProvisionError, 'Interrupted'):
            self.p.apply()
        self.assertEqual(original, self.p.pointer('browser-current'))
        self.p.fail = False
        self.p.apply()
        newer = self.p.pointer('browser-current')
        self.assertEqual(original, self.p.pointer('browser-previous'))
        self.p.rollback()
        self.assertEqual(original, self.p.pointer('browser-current'))
        self.assertEqual(newer, self.p.pointer('browser-previous'))
        (newer / 'smoke.py').write_text('corrupt')
        with self.assertRaisesRegex(m.ProvisionError, 'No intact'):
            self.p.rollback()
        self.assertEqual(original, self.p.pointer('browser-current'))

    def test_unmanaged_paths_and_pointer_escape_rejected(self):
        self.p.base.mkdir()
        (self.p.base / 'venv').mkdir()
        with self.assertRaisesRegex(m.ProvisionError, 'unmanaged'):
            self.p.apply()
        (self.p.base / 'browser-current').symlink_to(self.root / 'foreign')
        with self.assertRaisesRegex(m.ProvisionError, 'escapes'):
            self.p.check()

    def test_invalid_platform_stops_before_writes(self):
        with patch.object(self.p, 'platform_issues', return_value=['Wrong platform']):
            with self.assertRaisesRegex(m.ProvisionError, 'Wrong platform'):
                self.p.apply()
        self.assertFalse(self.p.base.exists())

    def test_checksum_failure_cleans_partial_without_promotion(self):
        # Exercise actual download verification against an in-memory response.
        import io
        item = dict(filename='artifact.whl', size=3, sha256=hashlib.sha256(b'yes').hexdigest(), url='https://example.invalid/artifact.whl')
        with patch.object(m.urllib.request, 'urlopen', return_value=io.BytesIO(b'bad')):
            with self.assertRaisesRegex(m.ProvisionError, 'checksum'):
                m.Provisioner.fetch(self.p, item, 'wheel')
        self.assertEqual(list((self.p.cache / 'browser-wheels').iterdir()), [])
        self.assertFalse(self.p.base.exists())

    def test_requirements_are_part_of_release_identity(self):
        other = {**self.payload, 'requirements': self.payload['requirements'] + '\n# reviewed change\n'}
        candidate = Fake(other, self.p.base, self.p.cache, self.p.state)
        self.assertNotEqual(candidate.identity, self.p.identity)

    def test_concurrent_apply_is_refused(self):
        self.p.apply()
        original = self.p.pointer('browser-current')
        self.p.identity = 'updated'
        with (self.p.base / '.browser-provision.lock').open('a') as stream:
            m.fcntl.flock(stream, m.fcntl.LOCK_EX | m.fcntl.LOCK_NB)
            with self.assertRaises(BlockingIOError):
                self.p.apply()
        self.assertEqual(original, self.p.pointer('browser-current'))

    def test_verified_cache_is_reused_offline(self):
        item = dict(filename='artifact.whl', size=3, sha256=hashlib.sha256(b'yes').hexdigest(), url='https://example.invalid/artifact.whl')
        cached = self.p.cache_path(item, 'wheel')
        cached.parent.mkdir(parents=True)
        cached.write_bytes(b'yes')
        with patch.object(m.urllib.request, 'urlopen', side_effect=AssertionError('Network forbidden')):
            self.assertEqual(m.Provisioner.fetch(self.p, item, 'wheel'), cached)
        self.assertEqual(self.p.downloaded, 0)

    def test_manifest_detects_content_mode_and_added_file(self):
        stage = self.root / 'tree'
        stage.mkdir()
        file = stage / 'owned'
        file.write_text('original')
        manifest = dict(files=m.tree_manifest(stage))
        file.write_text('changed')
        self.assertIn('Changed/missing owned component: owned', m.verify_tree(stage, manifest))
        file.write_text('original')
        file.chmod(0o666)
        self.assertTrue(any('Unsafe' in issue for issue in m.verify_tree(stage, manifest)))
        (stage / 'extra').touch()
        self.assertTrue(any('extra' in issue for issue in m.verify_tree(stage, manifest)))


if __name__ == '__main__':
    unittest.main()
