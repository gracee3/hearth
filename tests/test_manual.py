"""Manual sessions/protocol/approval controls without packages, root or upstream traffic."""
import json
from pathlib import Path
import socket
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'captive'))
import broker
import isolation
import manual
from manual_isolation import network
import model
import socks
from proxy_fixture import run_fixture
from test_captive import CTX,DOM,PROFILE


class ProxyTests(unittest.TestCase):
    def test_loopback_protocol_concurrency_and_expiration(self):
        self.assertEqual(run_fixture()['proxy_fixture'],'passed')

    def test_private_management_reserved_and_mixed_dns_answers_are_denied(self):
        for address in ['127.0.0.1','10.42.0.1','169.254.232.1','192.168.1.1','172.16.0.1','100.64.0.1','224.0.0.1','0.0.0.0','240.0.0.1',CTX['address']]:
            self.assertFalse(socks.allowed_address(address,CTX),address)
        self.assertTrue(socks.allowed_address(CTX['gateway'],CTX))
        self.assertTrue(socks.allowed_address('1.1.1.1',CTX))
        resolver=lambda *args:[(socket.AF_INET,socket.SOCK_STREAM,6,'',(a,443)) for a in ['1.1.1.1','10.42.0.1']]
        with self.assertRaises(PermissionError):socks.resolve('example.test',443,CTX,resolver)
        with self.assertRaises(PermissionError):socks.resolve('localhost',443,CTX,resolver)
        with self.assertRaises(PermissionError):socks.resolve('example.test',22,CTX,resolver)

    def test_names_resolve_remotely_once_and_never_fall_back(self):
        calls=[]
        def resolver(*args):
            calls.append(args)
            raise socket.gaierror('synthetic DNS failure')
        with self.assertRaises(socket.gaierror):socks.resolve('example.test',443,CTX,resolver)
        self.assertEqual(len(calls),1)
        self.assertEqual(calls[0][2],socket.AF_INET)

    def test_transfer_budget_closes_active_clients(self):
        with patch.object(socks,'MAX_BYTES',8):
            # Policy/relay budget is exercised by the same fixture; its 14-byte echo must fail.
            with self.assertRaises(AssertionError):run_fixture()


class ManualIsolationTests(unittest.TestCase):
    def test_resources_and_cleanup_are_independent(self):
        self.assertNotEqual(network.NS,isolation.NS)
        self.assertNotEqual(network.TABLE,isolation.TABLE)
        rules=network.nft_rules(CTX)
        for required in ['table inet hearth_manual','hm-wifi-host','169.254.232.2','hearth-manual-owned','oifname != "wan-wifi" drop','10.42.0.0/24']:
            self.assertIn(required,rules)
        self.assertNotIn('hearth-captive-owned',rules)
        calls=[]
        with patch.object(network,'command',side_effect=lambda *a,**kw:calls.append(a) or ''):network.cleanup()
        self.assertTrue(any(network.JOB_UNIT in c for c in calls))
        self.assertFalse(any('hearth-captive-job.service' in c for c in calls))

    def test_worker_user_namespace_and_deadline_are_separate(self):
        args=manual.unit_command(time.monotonic()+300)
        self.assertIn('--property=User=hearth-proxy',args)
        self.assertIn('--property=NetworkNamespacePath=/run/netns/hearth-manual-wifi',args)
        self.assertIn('--property=CapabilityBoundingSet=',args)
        self.assertTrue(any('nsswitch.conf:/etc/nsswitch.conf' in a for a in args))
        self.assertNotIn('hearth-captive-job.service',' '.join(args))


class SessionTests(unittest.TestCase):
    def test_explicit_start_single_session_stop_and_default_status(self):
        session=manual.Sessions(lambda:dict(CTX))
        self.assertEqual(session.status()['state'],'stopped')
        entered=threading.Event();release=threading.Event()
        def fake_run(*args):entered.set();release.wait(2)
        with patch.object(session,'run',side_effect=fake_run),patch.object(manual,'stop_units') as stop:
            session.start(300);self.assertTrue(entered.wait(1))
            with self.assertRaises(ValueError):session.start(900)
            session.stop();self.assertTrue(session.cancel.is_set());stop.assert_called_once()
            release.set();session.thread.join(2)
        for invalid in [0,60,True,'300',1801]:
            with self.assertRaises(ValueError):session.start(invalid)
        with self.assertRaises(ValueError):manual.Sessions(lambda:None).start(300)

    def test_expiry_and_wan_change_close_only_manual_resources(self):
        for scenario in ('expiry','wan_change','cancel'):
            now=[100.0];session=manual.Sessions(lambda:dict(CTX),lambda:now[0]);session.deadline=110;session.generation=1
            session.view={'state':'starting','active':False};cancelled=threading.Event()
            reader,writer=__import__('os').pipe();__import__('os').write(writer,b'{"ready":true}\n');__import__('os').close(writer)
            class Process:
                stdin=__import__('io').BytesIO();stdout=__import__('os').fdopen(reader,'rb')
                def poll(self):return None
                def kill(self):pass
                def wait(self,timeout=None):return 0
            def context():
                if scenario=='expiry':now[0]=111
                if scenario=='cancel':cancelled.set()
                return {**CTX,'address':'192.0.2.21'} if scenario=='wan_change' else dict(CTX)
            # Start context matches; subsequent monitoring triggers the chosen transition.
            counter=[0]
            def provider():
                counter[0]+=1
                return dict(CTX) if counter[0]==1 else context()
            session.context_provider=provider
            with patch.object(network,'setup'),patch.object(network,'signature',return_value='guard'),patch.object(network,'cleanup') as cleanup,patch.object(manual,'stop_units'),patch.object(manual,'allowed_ssh_uids',return_value=[0]),patch.object(manual.subprocess,'Popen',return_value=Process()):
                session.run(dict(CTX),cancelled,1)
                self.assertFalse(session.status()['active']);cleanup.assert_called_once()
                self.assertIn(session.status()['state'],('expired','network_changed','stopped'))

    def test_cancel_during_readiness_is_not_reported_as_failure(self):
        import io
        from unittest.mock import Mock
        session=manual.Sessions(lambda:dict(CTX));session.deadline=time.monotonic()+300;session.generation=1
        cancelled=threading.Event()
        process=Mock(stdin=io.BytesIO(),stdout=io.BytesIO());process.poll.return_value=None
        def spawn(*a,**k):cancelled.set();return process
        with patch.object(network,'setup'),patch.object(network,'signature',return_value='guard'),patch.object(network,'cleanup'),patch.object(manual,'stop_units'),patch.object(manual,'allowed_ssh_uids',return_value=[0]),patch.object(manual.subprocess,'Popen',side_effect=spawn):
            session.run(dict(CTX),cancelled,1)
        self.assertEqual(session.status()['state'],'stopped')
        self.assertFalse(session.status()['active'])

    def test_automatic_cancel_and_proxy_stop_are_independent(self):
        manual_session=__import__('unittest.mock',fromlist=['Mock']).Mock()
        manager=broker.Manager(context_provider=lambda:dict(CTX),manual=manual_session)
        manager.current=dict(CTX)
        manager.operation('cancel',{})
        manual_session.stop.assert_not_called()
        manager.cancelled=threading.Event()
        manager.operation('manual_stop',{})
        self.assertFalse(manager.cancelled.is_set())
        manual_session.stop.assert_called_once()

    def test_concurrent_verification_rejected_and_stale_result_ignored(self):
        session=manual.Sessions(lambda:dict(CTX));session.view={'state':'active','active':True,'verifying':True};session.deadline=time.monotonic()+100
        with self.assertRaises(ValueError):session.verify()
        session.generation=2
        with patch.object(manual.subprocess,'run',return_value=__import__('types').SimpleNamespace(returncode=0,stdout='{"verified":true}')):
            session.finish_verify(dict(CTX),1,threading.Event(),session.deadline)
        self.assertNotIn('connectivity',session.view)


class ApprovalManagementTests(unittest.TestCase):
    def test_list_view_disable_forget_and_path_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            store=broker.Store(Path(tmp));plan=model.propose(DOM,PROFILE);store.remember(CTX,plan)
            key=model.network_key(CTX)
            self.assertEqual(len(store.list()),1);self.assertEqual(store.view(key)['terms'],plan['terms'])
            store.disable(key);self.assertFalse(model.approval_matches(store.get(CTX),CTX,plan))
            for invalid in ['../outside','x','00'*33,None]:
                with self.assertRaises(ValueError):store.forget(invalid)
            store.forget(key);self.assertEqual(store.list(),[])

    def test_malformed_saved_profile_is_not_listed_or_used_for_authentication(self):
        with tempfile.TemporaryDirectory() as tmp:
            store=broker.Store(Path(tmp));key=model.network_key(CTX)
            store.path(key).write_text('[]')
            self.assertIsNone(store.get(CTX));self.assertEqual(store.list(),[])
            with self.assertRaises(ValueError):store.view(key)

    def test_revocation_cancels_current_automatic_permission_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            manager=broker.Manager(store=broker.Store(Path(tmp)),context_provider=lambda:dict(CTX))
            manager.current=dict(CTX);manager.store.remember(CTX,model.propose(DOM,PROFILE))
            proxy_cancel=manager.manual.cancel
            manager.operation('approval_disable',{'profile_id':model.network_key(CTX)})
            self.assertTrue(manager.cancelled.is_set());self.assertTrue(manager.suppressed)
            self.assertFalse(proxy_cancel.is_set())


if __name__=='__main__':unittest.main()
