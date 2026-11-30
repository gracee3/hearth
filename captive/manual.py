"""Root session coordinator, separate from the automatic Playwright state machine."""
import copy
import datetime
import json
import math
from pathlib import Path
import select
import subprocess
import threading
import time

import isolation
from manual_isolation import network

DURATIONS = (300, 900, 1800)
ROOT = Path(__file__).resolve().parent


def unit_command(deadline, *, verify=False):
    remaining = max(1, math.ceil(deadline - time.monotonic()))
    props = {'User': 'hearth-proxy', 'Group': 'hearth-proxy', 'PrivateTmp': 'yes', 'PrivateDevices': 'yes',
             'ProtectSystem': 'strict', 'ProtectHome': 'yes', 'NoNewPrivileges': 'yes', 'CapabilityBoundingSet': '',
             'ProtectKernelTunables': 'yes', 'ProtectKernelModules': 'yes', 'ProtectControlGroups': 'yes',
             'NetworkNamespacePath': '/run/netns/' + network.NS,
             'BindReadOnlyPaths': str(network.RUNTIME / 'resolv.conf') + ':/etc/resolv.conf ' + str(network.RUNTIME / 'nsswitch.conf') + ':/etc/nsswitch.conf',
             'InaccessiblePaths': '/run/hearth-wpa /run/hearth-wifi /etc/hearth/portal /var/lib/hearth/captive /var/lib/hearth/portals',
             'RestrictAddressFamilies': 'AF_INET AF_UNIX AF_NETLINK', 'MemoryMax': '128M', 'TasksMax': '64', 'CPUQuota': '50%',
             'RuntimeMaxSec': str(min(30, remaining) if verify else remaining), 'TimeoutStopSec': '3', 'KillMode': 'control-group',
             'BindsTo': 'hearth-captive.service', 'After': 'hearth-captive.service', 'UMask': '0077'}
    if not verify:
        props.update(RuntimeDirectory='hearth-manual-access', RuntimeDirectoryMode='0755', ReadWritePaths='/run/hearth-manual-access')
    args = ['systemd-run', '--quiet', '--wait', '--pipe', '--collect', '--unit=' + (network.VERIFY_UNIT if verify else network.JOB_UNIT)]
    args += ['--property=' + k + '=' + v for k,v in props.items()]
    args += ['--setenv=PYTHONNOUSERSITE=1', '--setenv=PYTHONDONTWRITEBYTECODE=1', '--setenv=HOME=/nonexistent']
    return args + ['/usr/bin/python3', '-B', str(ROOT / 'socks.py')]


def allowed_ssh_uids():
    config = json.loads(Path('/etc/hearth/captive.json').read_text())
    uids = config.get('manual_ssh_uids', [])
    if not uids or not isinstance(uids, list) or not all(type(uid) is int and 0 <= uid < 2**32 for uid in uids):
        raise ValueError('Manual SSH access users must be configured by an administrator')
    return sorted(set([0, *uids]))


def stop_units():
    for unit in (network.JOB_UNIT, network.VERIFY_UNIT):
        network.command('/usr/bin/systemctl', 'stop', unit, tolerate=True)


class Sessions:
    def __init__(self, context_provider=isolation.context, clock=time.monotonic):
        self.context_provider, self.clock = context_provider, clock
        self.lock = threading.RLock()
        self.cancel = threading.Event()
        self.thread = None
        self.verify_thread = None
        self.active_context = None
        self.deadline = 0
        self.generation = 0
        self.view = {'state': 'stopped', 'active': False, 'verifying': False, 'remaining_seconds': 0}

    def status(self):
        with self.lock:
            result = copy.deepcopy(self.view)
            result['remaining_seconds'] = max(0, int(self.deadline - self.clock())) if result.get('active') else 0
            return result

    def start(self, seconds):
        if type(seconds) is not int or seconds not in DURATIONS:
            raise ValueError('Choose a 5, 15 or 30 minute manual session')
        with self.lock:
            if self.thread and self.thread.is_alive():
                raise ValueError('A manual session is already starting, active or stopping')
            context = self.context_provider()
            if not context:
                raise ValueError('Alfa Wi-Fi and DHCP must be available')
            self.generation += 1
            self.active_context = context
            self.deadline = self.clock() + seconds
            self.cancel = threading.Event()
            self.view = {'state': 'starting', 'active': False, 'verifying': False, 'remaining_seconds': seconds,
                         'expires_at': (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(seconds=seconds)).isoformat(),
                         'wan': 'wan-wifi', 'ssid': context['ssid'], 'target': '/run/hearth-manual-access/proxy.sock',
                         'ssh_forward': 'ssh -N -o ExitOnForwardFailure=yes -o StrictHostKeyChecking=yes -L 127.0.0.1:1081:/run/hearth-manual-access/proxy.sock YOUR_PI_USER@rpiiv.local',
                         'reason': 'Starting an isolated manual session'}
            self.thread = threading.Thread(target=self.run, args=(context,self.cancel,self.generation), daemon=True)
            self.thread.start()
            return self.status()

    def stop(self):
        with self.lock:
            self.cancel.set()
            if self.thread and self.thread.is_alive():
                stop_units()
            self.view.update(state='stopping' if self.thread and self.thread.is_alive() else 'stopped', active=False, reason='Manual session stopped by operator')
            return self.status()

    def run(self, context, cancelled, generation):
        process = None
        reason, state = 'Manual session ended', 'stopped'
        try:
            network.setup(context)
            guard = network.signature()
            if cancelled.is_set() or self.context_provider() != context:
                return
            process = subprocess.Popen(unit_command(self.deadline), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            process.stdin.write(json.dumps({'context':context, 'deadline':self.deadline, 'allowed_uids':allowed_ssh_uids()}).encode());process.stdin.close()
            ready_deadline = min(self.deadline, self.clock() + 10)
            response = bytearray()
            while self.clock() < ready_deadline and not cancelled.is_set():
                readable,_,_=select.select([process.stdout],[],[],0.2)
                if readable:
                    chunk=__import__('os').read(process.stdout.fileno(),1024)
                    if not chunk:raise RuntimeError('Proxy did not start')
                    response.extend(chunk)
                    if len(response)>4096:raise RuntimeError('Invalid proxy readiness response')
                    if b'\n' in response:break
            if cancelled.is_set():
                reason='Manual session stopped by operator'
                return
            if self.clock() >= self.deadline:
                state,reason='expired','Manual session expired'
                return
            if not json.loads(response).get('ready'):
                raise RuntimeError('Proxy did not start')
            with self.lock:
                if cancelled.is_set():return
                self.view.update(state='active',active=True,reason='Use the SSH tunnel and a dedicated browser profile with SOCKS5 remote DNS')
            while not cancelled.wait(0.5):
                if self.clock() >= self.deadline:
                    state,reason='expired','Manual session expired';break
                if self.context_provider()!=context:
                    state,reason='network_changed','WAN changed; start a fresh manual session';break
                if network.signature()!=guard:
                    state,reason='error','Isolation guard changed; session stopped';break
                if process.poll() is not None:
                    state,reason='stopped','Proxy stopped or reached its transfer limit';break
        except Exception:
            state,reason='error','Manual session failed closed; check the Alfa and retry'
        finally:
            stop_units()
            if process:
                if process.poll() is None:process.kill()
                process.wait(timeout=10);process.stdout.close()
            if self.verify_thread and self.verify_thread.is_alive():
                self.verify_thread.join(35)
            try:
                network.cleanup()
            except Exception:
                state,reason='error','Manual session stopped; isolation cleanup needs attention'
            with self.lock:
                if self.generation==generation:
                    self.view.update(state=state,reason=reason,active=False,verifying=False)
                    self.active_context=None

    def verify(self):
        with self.lock:
            if not self.view.get('active') or self.cancel.is_set() or self.clock()>=self.deadline:
                raise ValueError('Start a manual session before verifying its connectivity')
            if self.view.get('verifying'):
                raise ValueError('Connectivity verification is already running')
            self.view['verifying']=True
            self.verify_thread=threading.Thread(target=self.finish_verify,args=(self.active_context,self.generation,self.cancel,self.deadline),daemon=True)
            self.verify_thread.start()
            return self.status()

    def finish_verify(self, context, generation, cancelled, deadline):
        result={'verified':False,'reason':'Verification failed or session changed'}
        try:
            if cancelled.is_set() or self.clock()>=deadline or self.context_provider()!=context or cancelled.is_set():raise RuntimeError()
            completed=subprocess.run(unit_command(deadline,verify=True),input=json.dumps({'mode':'verify','context':context}),capture_output=True,text=True,timeout=min(32,max(1,deadline-self.clock())))
            data=json.loads(completed.stdout)
            if completed.returncode==0 and not cancelled.is_set() and self.clock()<deadline and self.context_provider()==context:
                result=data
        except Exception:pass
        with self.lock:
            if generation==self.generation:
                self.view.update(verifying=False,connectivity=result)
