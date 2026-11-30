"""Offline consent, detection, privilege boundary and deployment contracts."""
import copy
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'captive'))
import model
import worker
import isolation
import broker
PROFILE = json.loads((ROOT/'profiles/watchguard-acceptance-v1.json').read_text())
CTX = {'wan':'wan-wifi','ssid':'Synthetic SPL','ssid_hex':'53504c','bssid':'02:00:00:00:00:01','security':'NONE',
       'gateway':'192.0.2.1','address':'192.0.2.20','subnet':'192.0.2.0/24','dns':['192.0.2.1']}
DOM = {'origin':'http://portal.example.test','title':'Samuel Public WiFi','terms':'Synthetic terms for testing.',
       'page_text':'Accept synthetic terms Continue','counts':dict.fromkeys(('form','terms','accept','submit'),1),
       'method':'POST','action_path':'/wgcgi.cgi','action_origin':'http://portal.example.test','accept_type':'checkbox',
       'submit_text':'Continue','submit_control':True,'visible_controls':True,'fields':[{'tag':'input','type':'checkbox','id':'hsAcceptCkbId'}], 'links':[]}


class ConsentTests(unittest.TestCase):
    def test_normalization_and_changed_terms_requirements_identity(self):
        original = model.propose(DOM, PROFILE)
        self.assertTrue(original['recognized'])
        for key, value in [('terms','Changed terms'),('origin','https://portal.example.test'),('title','Different operator'),
                           ('fields',[{'type':'hidden','name':'newRequirement'}]),('page_text','Additional policy')]:
            changed = model.propose({**DOM,key:value}, PROFILE)
            self.assertNotEqual(original['fingerprint'],changed['fingerprint'])
        same = model.propose({**DOM,'terms':'  Synthetic  terms\nfor testing. '},PROFILE)
        self.assertEqual(original['fingerprint'],same['fingerprint'])

    def test_ambiguity_credentials_captcha_external_policy_fail_closed(self):
        for changes in [{'payment':True},{'submit_text':'Pay now'},{'forms_total':2},{'blocked_fields':1},{'captcha':True},{'frames':1},{'external_terms':True},
                        {'counts':{**DOM['counts'],'form':2}},{'action_origin':'http://other.example.test'},
                        {'method':'GET'},{'visible_controls':False},{'terms':'x'*32769}]:
            plan = model.propose({**DOM,**changes},PROFILE)
            self.assertFalse(plan['recognized'])
            self.assertEqual(plan['actions'],[])

    def test_remembered_approval_is_bound_to_network_origin_and_actions(self):
        plan = model.propose(DOM,PROFILE)
        with tempfile.TemporaryDirectory() as tmp:
            store = broker.Store(Path(tmp))
            store.remember(CTX,plan)
            record = store.get(CTX)
            self.assertTrue(model.approval_matches(record,CTX,plan))
            self.assertFalse(model.approval_matches({**record,'auto_authenticate':False},CTX,plan))
            self.assertEqual((Path(tmp)/(model.network_key(CTX)+'.json')).stat().st_mode & 0o777,0o600)
            for ctx in [{**CTX,'bssid':'02:00:00:00:00:02'},{**CTX,'security':'WPA2-PSK'},{**CTX,'gateway':'192.0.2.2'}]:
                self.assertFalse(model.approval_matches(record,ctx,plan))
            self.assertFalse(model.approval_matches(record,CTX,{**plan,'fingerprint':'changed'}))
            self.assertFalse(model.approval_matches(record,CTX,{**plan,'recognized':False}))

    def test_forbidden_urls(self):
        for url in ['file:///etc/passwd','http://user:pass@example.test/','http://10.42.0.1/',
                    'http://127.0.0.1/','http://169.254.231.1/','http://192.168.1.1/','http://localhost/','http://rpiiv.local/',
                    'http://example.test:8443/','http://[::1]/']:
            with self.subTest(url=url),self.assertRaises(ValueError):
                model.safe_url(url,CTX['subnet'])
        self.assertEqual(model.safe_url('http://192.0.2.1/',CTX['subnet']),'http://192.0.2.1/')


class DetectionTests(unittest.TestCase):
    def request(self,url,network,limit=65536):
        if url == worker.HTTP_PROBE:
            return {'status':302,'location':'http://192.0.2.1/portal'}
        return {'error':'unreachable'}

    def test_captive_redirect_and_dns_offline_degraded(self):
        self.assertEqual(worker.detect(CTX,self.request)['state'],'captive')
        self.assertEqual(worker.detect(CTX,lambda *a,**k:{'error':'dns_failed'})['state'],'dns_failed')
        self.assertEqual(worker.detect(CTX,lambda *a,**k:{'error':'unreachable'})['state'],'offline')
        self.assertEqual(worker.detect(CTX,lambda *a,**k:{'status':204,'body':b''})['state'],'degraded')
        result=worker.detect(CTX,lambda *a,**k:{'status':302,'location':'http://10.42.0.1/'})
        self.assertEqual(result['state'],'uncertain')

    def test_https_requires_independent_expected_responses(self):
        def request(url,network,limit=65536):
            return {'status':204,'body':b''} if 'cloudflare' in url else {'status':200,'body':b'success\n'}
        self.assertTrue(worker.verify(CTX['subnet'],request)['verified'])
        self.assertEqual(worker.detect(CTX,request)['state'],'online')
        self.assertFalse(worker.verify(CTX['subnet'],lambda *a,**k:{'status':200,'body':b'<html>login</html>'})['verified'])

    def test_submission_success_is_not_connectivity_success(self):
        with patch.object(worker.os,'geteuid',return_value=996), patch.object(worker.os,'listdir',return_value=['lo','uplink']), \
             patch.object(worker,'detect',return_value={'state':'captive','url':'http://192.0.2.1/','connectivity':{'verified':False}}), \
             patch.object(worker,'browse',return_value={'submitted':True,'plan':{'recognized':True}}), \
             patch.object(worker,'verify',return_value={'verified':False}), patch.object(worker.time,'sleep'):
            result=worker.main({'context':CTX,'approval':{}})
            self.assertEqual(result['state'],'authentication_failed')
            self.assertFalse(result['connectivity']['verified'])

    def test_capport_advertised_api_is_not_connectivity_proof(self):
        def request(url,network,limit=65536):
            if url == 'https://capport.example.test/api':
                return {'status':200,'body':json.dumps({'captive':True,'user-portal-url':'http://192.0.2.1/'}).encode(),'content_type':'application/captive+json'}
            return {'error':'tls_failed'}
        result=worker.detect({**CTX,'capport_url':'https://capport.example.test/api'},request)
        self.assertEqual(result['state'],'captive')
        self.assertFalse(result['connectivity']['verified'])


class ManagerTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.plan=model.propose(DOM,PROFILE)
        self.calls=[]
        self.manager=broker.Manager(broker.Store(Path(self.temp.name)),lambda:dict(CTX),self.run_job)
        self.manager.current=dict(CTX)

    def run_job(self,context,approval,cancelled):
        self.calls.append(approval)
        return {'state':'online','connectivity':{'verified':True}} if approval else {'state':'awaiting_approval','plan':self.plan}

    def detect(self):
        with self.manager.lock: self.manager.launch()
        self.manager.thread.join(2)

    def test_once_does_not_persist_and_stale_review_is_refused(self):
        self.detect()
        with self.assertRaises(ValueError): self.manager.operation('approve_once',{'review_id':'stale'})
        status=self.manager.status()
        self.manager.operation('approve_once',{'review_id':status['review_id'],'fingerprint':self.plan['fingerprint']})
        self.manager.thread.join(2)
        self.assertEqual(self.manager.status()['state'],'online')
        self.assertIsNone(self.manager.store.get(CTX))
        self.assertEqual(len(self.calls),2)

    def test_remember_and_automatic_matching_authentication(self):
        self.manager.store.remember(CTX,self.plan)
        self.detect()
        for _ in range(2): self.manager.thread.join(2)
        self.assertTrue(any(call for call in self.calls))
        self.assertEqual(self.manager.status()['state'],'online')

    def test_changed_terms_do_not_auto_authenticate(self):
        self.manager.store.remember(CTX,self.plan)
        self.plan=model.propose({**DOM,'terms':'New terms'},PROFILE)
        self.detect()
        self.assertEqual(self.calls,[None])
        self.assertEqual(self.manager.status()['state'],'awaiting_approval')
        self.manager.operation('cancel',{})
        self.assertEqual(self.manager.status()['state'],'cancelled')
        self.assertNotIn('review_id',self.manager.status())

    def test_failed_remembered_authentication_does_not_loop(self):
        self.manager.store.remember(CTX,self.plan)
        def failed(context,approval,cancelled):
            self.calls.append(approval)
            return {'state':'authentication_failed','plan':self.plan} if approval else {'state':'awaiting_approval','plan':self.plan}
        self.manager.runner=failed
        self.detect()
        self.manager.thread.join(2)
        self.assertEqual(self.manager.status()['state'],'authentication_failed')
        self.manager.next_probe=0
        self.manager.tick()
        self.assertEqual(len(self.calls),2)

    def test_network_changes_and_cancel_invalidate_inflight_job(self):
        entered=threading.Event(); release=threading.Event()
        def blocking(context,approval,cancelled):
            entered.set(); release.wait(2)
            return {'state':'online'}
        self.manager.runner=blocking
        with self.manager.lock: self.manager.launch()
        self.assertTrue(entered.wait(1))
        self.manager.operation('cancel',{})
        release.set(); self.manager.thread.join(2)
        self.assertEqual(self.manager.status()['state'],'cancelled')
        self.assertFalse(self.manager.status()['busy'])
        self.manager.context_provider=lambda:{**CTX,'address':'192.0.2.21'}
        with self.assertRaises(ValueError): self.manager.operation('retry',{})


class IsolationTests(unittest.TestCase):
    def test_guard_blocks_management_wrong_wan_and_nonweb_traffic(self):
        rules=isolation.nft_rules(CTX)
        for required in ['fib daddr type local drop','10.42.0.0/24','oifname != "wan-wifi" drop',
                         'ct state { established, related } accept','udp dport 53','tcp dport { 80, 443 }','hearth-captive-owned']:
            self.assertIn(required,rules)
        with self.assertRaises(ValueError): isolation.nft_rules({**CTX,'subnet':'10.42.0.0/24','gateway':'10.42.0.1'})

    def test_cleanup_disconnects_before_removing_firewall_or_policy(self):
        calls=[]
        with patch.object(isolation,'command',side_effect=lambda *a,**k:calls.append(a) or ''):
            isolation.cleanup()
        disconnect=next(i for i,a in enumerate(calls) if a[1:3]==('link','del'))
        unguard=next(i for i,a in enumerate(calls) if a[1:4]==('delete','table','inet'))
        self.assertLess(disconnect,unguard)

    def test_submission_permit_rechecks_token_cancel_network_and_firewall(self):
        approval={'fingerprint':'approved'};request={'token':'one-job','fingerprint':'approved'};cancelled=threading.Event()
        with patch.object(isolation,'context',return_value=CTX),patch.object(isolation,'signature',return_value='guard'):
            self.assertTrue(broker.submission_permitted(approval,'one-job',request,cancelled,CTX,'guard'))
            self.assertFalse(broker.submission_permitted(approval,'wrong-token',request,cancelled,CTX,'guard'))
            self.assertFalse(broker.submission_permitted(None,'one-job',request,cancelled,CTX,'guard'))
            self.assertFalse(broker.submission_permitted(approval,'one-job',request,cancelled,{**CTX,'address':'192.0.2.21'},'guard'))
            self.assertFalse(broker.submission_permitted(approval,'one-job',request,cancelled,CTX,'changed-guard'))
            cancelled.set()
            self.assertFalse(broker.submission_permitted(approval,'one-job',request,cancelled,CTX,'guard'))

    def test_worker_unit_is_unprivileged_and_namespace_bound(self):
        args=broker.worker_command()
        for required in ['--property=User=hearth-portal','--property=CapabilityBoundingSet=',
                         '--property=NetworkNamespacePath=/run/netns/hearth-captive-wifi','--property=RuntimeMaxSec=90']:
            self.assertIn(required,args)
        self.assertIn('--property=PrivateNetwork=yes',broker.worker_command(offline=True))


if __name__=='__main__': unittest.main()
