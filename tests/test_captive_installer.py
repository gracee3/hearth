"""Deployment safety checks without changing packages, users or services."""
import hashlib
import io
from contextlib import redirect_stdout
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('captive_installer',ROOT/'scripts/provision-captive.py')
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)


class DeploymentTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        for name,value in [('BASE',self.root),('RELEASES',self.root/'releases'),('CURRENT',self.root/'current')]:
            mock=patch.object(m,name,value);mock.start();self.addCleanup(mock.stop)
        m.RELEASES.mkdir()

    def test_pointer_escape_and_unmanaged_path_refused(self):
        m.CURRENT.mkdir()
        with self.assertRaises(RuntimeError):m.pointer()
        m.CURRENT.rmdir();m.CURRENT.symlink_to(self.root/'outside')
        with self.assertRaises(RuntimeError):m.pointer()

    def test_atomic_write_refuses_symlinks_and_never_changes_foreign_file(self):
        foreign=self.root/'foreign';foreign.write_bytes(b'keep')
        link=self.root/'target';link.symlink_to(foreign)
        with self.assertRaises(RuntimeError):m.atomic(link,b'replace')
        self.assertEqual(foreign.read_bytes(),b'keep')

    def test_unchanged_apply_does_not_stage_restart_or_enable(self):
        with patch.object(m.os,'geteuid',return_value=0),patch.object(m,'safe_dir'), \
             patch.object(m,'check',return_value={'healthy':True,'issues':[]}),patch.object(m,'run') as run, redirect_stdout(io.StringIO()):
            self.assertEqual(m.main({'mode':'apply'}),0)
            run.assert_not_called()
        self.assertEqual(list(m.RELEASES.iterdir()),[])
        self.assertFalse((m.BASE/'.captive-deploy.lock').exists())

    def test_corrupt_previous_release_is_refused_before_service_changes(self):
        previous=m.RELEASES/'previous';previous.mkdir();(previous/'worker.py').write_text('changed')
        record={'previous':str(previous),'previous_hashes':{'worker.py':hashlib.sha256(b'original').hexdigest()},'files':{}}
        with patch.object(m.subprocess,'run') as commands,self.assertRaises(RuntimeError):
            m.restore(record)
        commands.assert_not_called()

    def test_escaping_rollback_path_is_refused_before_service_changes(self):
        record={'previous':str(self.root/'outside'),'previous_hashes':{'worker.py':'hash'},'files':{}}
        with patch.object(m.subprocess,'run') as commands,self.assertRaises(RuntimeError):m.restore(record)
        commands.assert_not_called()

    def test_rollback_preserves_profiles_and_root_configuration(self):
        state=self.root/'state';state.mkdir(mode=0o700)
        profile=state/'network.json';profile.write_text('synthetic saved approval')
        config=self.root/'config.json';config.write_text('synthetic root configuration')
        with patch.object(m,'STATE',state),patch.object(m,'CONFIG',config),patch.object(m,'run'),patch.object(m.subprocess,'run'):
            m.restore({'previous':None,'files':{},'enabled':False})
        self.assertEqual(profile.read_text(),'synthetic saved approval')
        self.assertEqual(config.read_text(),'synthetic root configuration')

    def test_drift_repair_keeps_previous_recovery_record(self):
        broken=m.RELEASES/'broken';broken.mkdir();m.activate(broken)
        previous={'previous':None,'files':{},'enabled':False}
        (broken/'rollback.json').write_text(json.dumps(previous))
        with patch.object(m,'release_intact',return_value=False):
            self.assertEqual(m.snapshot(),previous)

    def test_failed_offline_fixture_never_activates_or_writes_dashboard(self):
        (self.root/'state').mkdir(mode=0o700)
        assets={'worker.py':'synthetic worker','hearth-captive.service':'synthetic unit'}
        old=m.RELEASES/'old';old.mkdir();m.activate(old)
        with patch.object(m.os,'geteuid',return_value=0),patch.object(m,'safe_dir'), \
             patch.object(m,'STATE',self.root/'state'),patch.object(m,'CONFIG',self.root/'config.json'), \
             patch.object(m,'check',return_value={'healthy':False,'issues':['missing']}), \
             patch.object(m,'ensure_proxy_account'),patch.object(m,'missing_native_tools',return_value=[]),patch.object(m,'snapshot') as snapshot,patch.object(m,'run',side_effect=['',json.dumps({'offline_fixture':'failed'})]):
            with self.assertRaisesRegex(RuntimeError,'Offline browser'):
                m.main({'mode':'apply','files':assets})
            snapshot.assert_not_called()
            self.assertEqual(m.pointer(),old)


if __name__=='__main__':unittest.main()
