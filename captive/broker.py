#!/usr/bin/env python3
"""Narrow root coordinator: local authenticated RPC, approvals and fixed job plumbing."""
import copy
import datetime
import json
import os
from pathlib import Path
import pwd
import re
import select
import socket
import socketserver
import struct
import subprocess
import threading
import time
import uuid

import isolation
from manual import Sessions
from manual_isolation import network as manual_network
from model import approval_matches, digest, network_key

STATE = Path('/var/lib/hearth/captive')
SOCKET = '/run/hearth-captive/control.sock'
WORKER = str(Path(__file__).resolve().parent / 'worker.py')
UNIT = 'hearth-captive-job.service'


def atomic_json(path, value):
    temporary = path.with_suffix('.pending')
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'w') as stream:
        json.dump(value, stream, ensure_ascii=True)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, path)


class Store:
    def __init__(self, directory=STATE):
        self.directory = directory

    def get(self, context):
        path = self.directory / (network_key(context) + '.json')
        try:
            if path.is_symlink() or path.stat().st_size > 131072:
                return None
            record = json.loads(path.read_text())
            return record if isinstance(record, dict) and record.get('schema') == 1 and record.get('network_key') == network_key(context) else None
        except (OSError, ValueError):
            return None

    def path(self, identifier):
        if not isinstance(identifier, str) or not re.fullmatch(r'[a-f0-9]{64}', identifier):
            raise ValueError('Invalid approval identifier')
        return self.directory / (identifier + '.json')

    def view(self, identifier):
        path = self.path(identifier)
        try:
            info = path.stat()
        except FileNotFoundError:
            raise ValueError('Saved approval no longer exists') from None
        if path.is_symlink() or info.st_size > 131072:
            raise ValueError('Invalid saved approval')
        record = json.loads(path.read_text())
        if not isinstance(record, dict) or record.get('schema') != 1 or record.get('network_key') != identifier:
            raise ValueError('Invalid saved approval')
        return record

    def list(self):
        records = []
        for path in sorted(self.directory.glob('*.json'))[:100]:
            try:
                record = self.view(path.stem)
                records.append({key: record.get(key) for key in ('network_key', 'ssid_hex', 'portal_origin', 'approved_utc', 'auto_authenticate', 'template')})
            except (OSError, ValueError, TypeError):
                continue
        return records

    def disable(self, identifier):
        record = self.view(identifier)
        record['auto_authenticate'] = False
        atomic_json(self.path(identifier), record)

    def forget(self, identifier):
        self.view(identifier)
        self.path(identifier).unlink()

    def remember(self, context, plan):
        record = {'schema': 1, 'network_key': network_key(context), 'ssid_hex': context['ssid_hex'],
                  'network': {key: context[key] for key in ('wan', 'ssid_hex', 'bssid', 'security', 'gateway')},
                  'auto_authenticate': True, 'wan': context['wan'], 'portal_origin': plan['portal_origin'], 'fingerprint': plan['fingerprint'],
                  'terms_hash': plan['terms_hash'], 'requirements_hash': plan['requirements_hash'],
                  'terms': plan['terms'], 'template': plan['template'], 'actions': plan['actions'],
                  'approved_utc': datetime.datetime.now(datetime.timezone.utc).isoformat()}
        atomic_json(self.directory / (record['network_key'] + '.json'), record)


def worker_command(offline=False, unit=UNIT):
    properties = {'User': 'hearth-portal', 'Group': 'hearth-portal', 'PrivateTmp': 'yes',
                  'ProtectSystem': 'strict', 'ProtectHome': 'yes', 'PrivateDevices': 'yes',
                  'NoNewPrivileges': 'yes', 'CapabilityBoundingSet': '', 'ProtectKernelTunables': 'yes',
                  'ProtectKernelModules': 'yes', 'ProtectControlGroups': 'yes', 'KillMode': 'control-group',
                  'ReadWritePaths': '/var/lib/hearth/portals', 'InaccessiblePaths': '/run/hearth-wpa /run/hearth-wifi /var/lib/hearth/captive /etc/hearth/portal',
                  'RestrictAddressFamilies': 'AF_INET AF_UNIX AF_NETLINK',
                  'MemoryMax': '1G', 'TasksMax': '256', 'CPUQuota': '200%', 'RuntimeMaxSec': '90',
                  'TimeoutStopSec': '5', 'LimitFSIZE': '8M', 'UMask': '0077'}
    if offline:
        properties['PrivateNetwork'] = 'yes'
    else:
        properties['NetworkNamespacePath'] = '/run/netns/' + isolation.NS
        properties['BindReadOnlyPaths'] = '/run/hearth-captive/resolv.conf:/etc/resolv.conf'
        properties['BindsTo'] = 'hearth-captive.service'
        properties['After'] = 'hearth-captive.service'
    args = ['/usr/bin/systemd-run', '--quiet', '--wait', '--pipe', '--collect', '--unit=' + unit]
    for key, value in properties.items():
        args += ['--property=' + key + '=' + value]
    for key, value in {'HOME': '/var/lib/hearth/portals', 'PYTHONNOUSERSITE': '1', 'PYTHONDONTWRITEBYTECODE': '1',
                       'PLAYWRIGHT_BROWSERS_PATH': '/opt/hearth/browsers', 'LANG': 'C.UTF-8'}.items():
        args += ['--setenv=' + key + '=' + value]
    return args + ['/opt/hearth/venv/bin/python', '-B', WORKER]


def submission_permitted(approval, token, request, cancelled, context, guard):
    return bool(approval and request == {'token': token, 'fingerprint': approval['fingerprint']}
                and not cancelled.is_set() and isolation.context() == context and isolation.signature() == guard)


def _run_worker(context, approval, cancelled, offline=False):
    if not offline:
        isolation.setup(context)
    guard = isolation.signature() if not offline else None
    process = None
    unit = 'hearth-captive-fixture-' + uuid.uuid4().hex[:12] + '.service' if offline else UNIT
    permit_path = '/run/hearth-captive/permit.sock'
    permit_token = uuid.uuid4().hex
    class Permit(socketserver.StreamRequestHandler):
        def handle(self):
            self.request.settimeout(2)
            _, uid, _ = struct.unpack('3i', self.request.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
            allowed = False
            if uid == pwd.getpwnam('hearth-portal').pw_uid:
                try:
                    data = json.loads(self.rfile.readline(1025))
                    allowed = submission_permitted(approval, permit_token, data, cancelled, context, guard)
                except Exception:
                    pass
            self.wfile.write(json.dumps({'permitted': allowed}).encode() + b'\n')
    permit = None
    if not offline:
        Path(permit_path).unlink(missing_ok=True)
        permit = socketserver.UnixStreamServer(permit_path, Permit)
        os.chown(permit_path, 0, pwd.getpwnam('hearth-portal').pw_gid)
        os.chmod(permit_path, 0o660)
        threading.Thread(target=permit.serve_forever, daemon=True).start()
    try:
        job = {'context': context, 'permit_token': permit_token}
        if approval:
            job['approval'] = approval
        if offline:
            job = {'mode': 'self-test', 'fixture': str(Path(__file__).resolve().parent / 'samuels-watchguard.html')}
        process = subprocess.Popen(worker_command(offline, unit), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        process.stdin.write(json.dumps(job).encode())
        process.stdin.close()
        deadline, output, next_check = time.monotonic() + 95, bytearray(), 0
        while True:
            if cancelled.is_set() or time.monotonic() > deadline:
                raise RuntimeError('Job cancelled or timed out')
            if not offline and time.monotonic() >= next_check:
                if isolation.context() != context or isolation.signature() != guard:
                    raise RuntimeError('Network changed; stale job cancelled')
                next_check = time.monotonic() + 1
            readable, _, _ = select.select([process.stdout], [], [], 0.2)
            if readable:
                chunk = os.read(process.stdout.fileno(), 4096)
                if not chunk:
                    break
                output.extend(chunk)
                if len(output) > 131072:
                    raise RuntimeError('Worker response limit exceeded')
        process.wait(timeout=5)
        if process.returncode:
            raise RuntimeError('Worker failed')
        result = json.loads(output)
        if not isinstance(result, dict) or result.get('state') not in ('online', 'offline', 'dns_failed', 'degraded', 'captive', 'uncertain', 'awaiting_approval', 'approval_changed', 'authentication_failed', 'submission_failed', 'error', None):
            raise RuntimeError('Invalid worker result')
        return result
    finally:
        if process is not None:
            isolation.command('/usr/bin/systemctl', 'stop', unit, tolerate=True)
            if process.poll() is None:
                process.kill()
            process.wait(timeout=10)
            process.stdout.close()
        if permit is not None:
            permit.shutdown()
            permit.server_close()
            Path(permit_path).unlink(missing_ok=True)


def run_worker(context, approval, cancelled, offline=False):
    try:
        return _run_worker(context, approval, cancelled, offline)
    finally:
        if not offline:
            isolation.cleanup()


class Manager:
    def __init__(self, store=None, context_provider=isolation.context, runner=run_worker, manual=None):
        self.store = store or Store()
        self.manual = manual or Sessions(context_provider)
        self.context_provider, self.runner = context_provider, runner
        self.lock = threading.RLock()
        self.current = None
        self.view = {'wan': 'wan-wifi', 'state': 'waiting_network', 'busy': False}
        self.cancelled = threading.Event()
        self.thread = None
        self.suppressed = False
        self.attempts = 0
        self.next_probe = 0

    def status(self):
        with self.lock:
            return copy.deepcopy(self.view)

    def launch(self, approval=None):
        # Caller holds lock. Single job across detection and authentication.
        if self.view.get('busy') or not self.current:
            return
        context = copy.deepcopy(self.current)
        self.cancelled = threading.Event()
        self.view.update(busy=True, state='authenticating' if approval else 'checking', reason='')
        self.thread = threading.Thread(target=self.finish, args=(context, approval, self.cancelled), daemon=True)
        self.thread.start()

    def finish(self, context, approval, cancelled):
        try:
            result = self.runner(context, approval, cancelled)
        except Exception:
            result = {'state': 'error', 'reason': 'Isolated job stopped or failed; retry after checking the uplink'}
        with self.lock:
            if context != self.current or cancelled.is_set():
                self.view['busy'] = False
                return
            self.view = {'wan': 'wan-wifi', 'ssid': context['ssid'], 'busy': False, **result}
            plan = result.get('plan')
            if plan:
                self.view['review_id'] = uuid.uuid4().hex
                self.view['remembered'] = approval_matches(self.store.get(context), context, plan)
            else:
                self.view['remembered'] = False
            self.attempts += 1
            self.next_probe = time.monotonic() + min(300, 30 * 2 ** min(self.attempts, 4))
            if result['state'] == 'online':
                self.attempts = 0
                self.next_probe = time.monotonic() + 120
            if not approval and plan and plan.get('recognized') and self.view['remembered'] and not self.suppressed and self.attempts <= 3:
                self.launch(plan)
            # No automatic retry of a failed/changed authentication. Operator can retry.

    def operation(self, action, data):
        with self.lock:
            if action == 'status':
                return self.status()
            if action == 'manual_status':
                return self.manual.status()
            if action == 'manual_start':
                return self.manual.start(data.get('seconds', 900))
            if action == 'manual_stop':
                return self.manual.stop()
            if action == 'manual_verify':
                return self.manual.verify()
            if action == 'approvals':
                return {'approvals': self.store.list()}
            if action == 'approval_view':
                return self.store.view(data.get('profile_id'))
            if action in ('approval_disable', 'approval_forget'):
                identifier = data.get('profile_id')
                if action == 'approval_disable': self.store.disable(identifier)
                else: self.store.forget(identifier)
                if self.current and network_key(self.current) == identifier:
                    self.cancelled.set()
                    self.suppressed = True
                    self.view['remembered'] = False
                    self.view.pop('review_id', None)
                    if self.view.get('busy'): self.view['state'] = 'cancelled'
                return {'approvals': self.store.list()}
            if action == 'cancel':
                self.suppressed = True
                self.cancelled.set()
                self.view.update(state='cancelled', reason='Portal jobs cancelled for this network. Choose Retry to resume.')
                self.view.pop('review_id', None)
                return self.status()
            context = self.context_provider()
            if not context or context != self.current:
                self.cancelled.set()
                raise ValueError('Network changed. Wait for detection, then review the new proposal.')
            if self.view.get('busy'):
                raise ValueError('A portal job is already running')
            if action == 'retry':
                self.suppressed = False
                self.attempts = 0
                self.launch()
            elif action in ('approve_once', 'approve_remember'):
                plan = self.view.get('plan')
                if not plan or not plan.get('recognized') or data.get('review_id') != self.view.get('review_id') or data.get('fingerprint') != plan['fingerprint']:
                    raise ValueError('Approval is stale or the portal is unfamiliar. Retry and review the current terms.')
                if action == 'approve_remember':
                    self.store.remember(context, plan)
                self.suppressed = False
                self.view.pop('review_id', None)
                self.launch(plan)
            else:
                raise ValueError('Unsupported portal operation')
            return self.status()

    def tick(self):
        context = self.context_provider()
        with self.lock:
            if context != self.current:
                self.cancelled.set()
                # Wait for old job cleanup before reusing namespace/unit.
                if self.thread and self.thread.is_alive():
                    return
                self.current = context
                self.suppressed = False
                self.attempts = 0
                self.view = {'wan': 'wan-wifi', 'ssid': context['ssid'] if context else '', 'state': 'waiting_network', 'busy': False}
                if context:
                    self.launch()
            elif context and not self.view.get('busy') and not self.suppressed and time.monotonic() >= self.next_probe:
                if self.view['state'] not in ('awaiting_approval', 'approval_changed', 'authentication_failed', 'submission_failed'):
                    self.launch()


def serve():
    manager = Manager()
    allowed = pwd.getpwnam('hearth-web').pw_uid
    class Handler(socketserver.StreamRequestHandler):
        def handle(self):
            self.request.settimeout(5)
            _, uid, _ = struct.unpack('3i', self.request.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
            if uid not in (0, allowed):
                return
            try:
                line = self.rfile.readline(4097)
                if len(line) > 4096 or not line.endswith(b'\n'):
                    raise ValueError('Invalid request')
                data = json.loads(line)
                if not isinstance(data, dict) or set(data) - {'action', 'review_id', 'fingerprint', 'seconds', 'profile_id'}:
                    raise ValueError('Unsupported request fields')
                result = {'ok': True, 'data': manager.operation(data.get('action'), data)}
            except ValueError as error:
                result = {'ok': False, 'error': str(error)}
            except Exception:
                result = {'ok': False, 'error': 'Portal coordinator unavailable'}
            self.wfile.write(json.dumps(result, ensure_ascii=True).encode() + b'\n')
    class Server(socketserver.ThreadingUnixStreamServer):
        daemon_threads = True
        request_queue_size = 8
    Path(SOCKET).unlink(missing_ok=True)
    with Server(SOCKET, Handler) as server:
        os.chmod(SOCKET, 0o660)
        def monitor():
            while True:
                try:
                    manager.tick()
                except Exception:
                    pass
                time.sleep(2)
        threading.Thread(target=monitor, daemon=True).start()
        server.serve_forever()


if __name__ == '__main__':
    if '--offline-test' in __import__('sys').argv:
        result = run_worker(None, None, threading.Event(), offline=True)
        print(json.dumps(result))
        raise SystemExit(0 if result.get('offline_fixture') == 'passed' else 1)
    if '--cleanup' in __import__('sys').argv:
        try:
            manual_network.cleanup()
        finally:
            isolation.cleanup()
    else:
        serve()
