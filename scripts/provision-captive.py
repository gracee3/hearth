#!/usr/bin/env python3
"""Optional no-download portal deployment with staged offline validation and rollback."""
import base64
import fcntl
import hashlib
import json
import os
import pwd
from pathlib import Path
import subprocess
import sys
import uuid

BASE = Path('/opt/hearth')
RELEASES = BASE / 'captive-releases'
CURRENT = BASE / 'captive-current'
STATE = Path('/var/lib/hearth/captive')
CONFIG = Path('/etc/hearth/captive.json')
WIFI_HELPER = '/usr/local/lib/hearth/wifi.py'
TARGETS = {'wifi.py': WIFI_HELPER, 'server.py': '/usr/local/lib/hearth/server.py', 'index.html': '/usr/local/share/hearth/portal/index.html',
           'app.js': '/usr/local/share/hearth/portal/app.js', 'style.css': '/usr/local/share/hearth/portal/style.css',
           'hearth-captive.service': '/etc/systemd/system/hearth-captive.service'}


def run(*args):
    r = subprocess.run(args, capture_output=True, text=True, timeout=120)
    if r.returncode:
        raise RuntimeError('Deployment command failed: ' + args[0] + '\n' + r.stdout[-1000:] + r.stderr[-1000:])
    return r.stdout


def atomic(path, data, mode=0o644):
    if path.is_symlink():
        raise RuntimeError('Refusing unmanaged symlink: ' + str(path))
    temp = path.with_name('.' + path.name + '-' + uuid.uuid4().hex[:8])
    try:
        temp.write_bytes(data)
        temp.chmod(mode)
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def safe_dir(path, mode=0o755):
    if path.is_symlink() or path.exists() and (path.stat().st_uid != 0 or path.stat().st_mode & 0o022):
        raise RuntimeError('Unsafe owned directory: ' + str(path))
    path.mkdir(parents=True, exist_ok=True, mode=mode)


def pointer():
    if not CURRENT.is_symlink():
        if CURRENT.exists():
            raise RuntimeError('Unmanaged captive-current path')
        return None
    target = CURRENT.resolve()
    if target.parent != RELEASES.resolve():
        raise RuntimeError('Captive pointer escapes owned releases')
    return target


def activate(release):
    temp = BASE / ('.captive-current-' + uuid.uuid4().hex[:8])
    try:
        temp.symlink_to(release.relative_to(BASE))
        os.replace(temp, CURRENT)
    finally:
        temp.unlink(missing_ok=True)


def file_ok(path, content):
    try:
        return not path.is_symlink() and path.stat().st_uid == 0 and not path.stat().st_mode & 0o022 and path.read_bytes() == content
    except OSError:
        return False


def release_intact(release):
    try:
        manifest = release / 'release-manifest.json'
        if release.is_symlink() or release.stat().st_uid != 0 or release.stat().st_mode & 0o022:
            return False
        if manifest.is_symlink() or manifest.stat().st_uid != 0 or manifest.stat().st_mode & 0o022:
            return False
        hashes = json.loads(manifest.read_text())
        if not hashes or {p.name for p in release.iterdir()} != set(hashes) | {'release-manifest.json', 'rollback.json'}:
            return False
        for name, expected in hashes.items():
            path = release / name
            if Path(name).name != name or path.is_symlink() or path.stat().st_uid != 0 or path.stat().st_mode & 0o022 or hashlib.sha256(path.read_bytes()).hexdigest() != expected:
                return False
        return True
    except (OSError, ValueError, TypeError):
        return False


def proxy_account_ok():
    try:
        account = pwd.getpwnam('hearth-proxy')
        return account.pw_uid != 0 and account.pw_dir == '/nonexistent' and account.pw_shell == '/usr/sbin/nologin'
    except KeyError:
        return False


def ensure_proxy_account():
    try:
        pwd.getpwnam('hearth-proxy')
    except KeyError:
        run('useradd', '--system', '--user-group', '--no-create-home', '--home-dir', '/nonexistent', '--shell', '/usr/sbin/nologin', 'hearth-proxy')
    if not proxy_account_ok():
        raise RuntimeError('Existing hearth-proxy account is not the expected restricted service account')


def check(payload):
    issues = []
    if not proxy_account_ok():
        issues.append('Restricted manual proxy account is missing or mismatched')
    ns = {'__name__': 'browser_provisioner'}
    browser = payload['browser']
    exec(compile(browser['source'], '<browser-provisioner>', 'exec'), ns)
    browser_status = ns['Provisioner'](browser).check()
    if not browser_status['healthy']:
        issues.append('Pinned browser environment is not healthy; run --browser --apply first')
    current = pointer()
    if current and (current.stat().st_uid != 0 or current.stat().st_mode & 0o022):
        issues.append('Unsafe portal release directory')
    if current and not release_intact(current):
        issues.append('Portal release integrity manifest missing or drifted')
    for name, content in payload['files'].items():
        if not current or not file_ok(current / name, content.encode()):
            issues.append('Missing/drifted portal release component: ' + name)
    for name, target in TARGETS.items():
        if not file_ok(Path(target), payload['files'][name].encode()):
            issues.append('Missing/drifted installed file: ' + target)
    if not STATE.exists() or STATE.is_symlink() or STATE.stat().st_uid != 0 or STATE.stat().st_mode & 0o077:
        issues.append('Private root-owned approval state is missing or unsafe')
    if not CONFIG.exists() or CONFIG.is_symlink() or CONFIG.stat().st_uid != 0 or CONFIG.stat().st_mode & 0o077:
        issues.append('Root-owned portal configuration is missing or unsafe')
    try:
        config = json.loads(CONFIG.read_text())
        uids = config.get('manual_ssh_uids')
        if not isinstance(uids, list) or not uids or not all(type(uid) is int and 0 <= uid < 2**32 for uid in uids):
            issues.append('Manual SSH allowed user configuration is missing or invalid')
    except (OSError, ValueError):
        issues.append('Manual SSH configuration is unreadable')
    for operation in ('is-enabled', 'is-active'):
        result = subprocess.run(['systemctl', operation, '--quiet', 'hearth-captive.service'], capture_output=True)
        if result.returncode:
            issues.append('Portal coordinator is not ' + operation.removeprefix('is-'))
    return {'healthy': not issues, 'issues': issues, 'download_bytes': 0, 'new_dependencies': [],
            'active': str(current) if current else None, 'services_to_enable': [] if not issues else ['hearth-captive.service']}


def snapshot():
    current = pointer()
    if current and not release_intact(current):
        # Repair must not replace the last working recovery record with a
        # snapshot of the broken release. Retain its prior recovery point.
        return json.loads((current / 'rollback.json').read_text())
    files = {}
    for target in TARGETS.values():
        path = Path(target)
        if path.is_symlink():
            raise RuntimeError('Refusing unmanaged deployment symlink')
        files[target] = {'data': base64.b64encode(path.read_bytes()).decode(), 'mode': path.stat().st_mode & 0o777} if path.exists() else None
    previous = pointer()
    hashes = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in previous.iterdir() if p.is_file() and p.name != 'rollback.json'} if previous else {}
    return {'files': files, 'previous': str(previous) if previous else None, 'previous_hashes': hashes,
            'enabled': subprocess.run(['systemctl', 'is-enabled', '--quiet', 'hearth-captive.service'], capture_output=True).returncode == 0}


def restore(record):
    if record['previous']:
        previous = Path(record['previous'])
        hashes = record.get('previous_hashes', {})
        if previous.parent != RELEASES or not hashes or not release_intact(previous):
            raise RuntimeError('No verified previous release available')
        for name, expected in hashes.items():
            file = previous / name
            if Path(name).name != name or file.is_symlink() or file.stat().st_uid != 0 or file.stat().st_mode & 0o022 or hashlib.sha256(file.read_bytes()).hexdigest() != expected:
                raise RuntimeError('Previous release drift detected; rollback refused')
    subprocess.run(['systemctl', 'stop', 'hearth-captive.service'], capture_output=True, timeout=25)
    for target, entry in record['files'].items():
        if target not in TARGETS.values():
            raise RuntimeError('Rollback file outside owned deployment paths')
        path = Path(target)
        if entry:
            atomic(path, base64.b64decode(entry['data']), entry['mode'])
        else:
            path.unlink(missing_ok=True)
    if record['previous']:
        previous = Path(record['previous'])
        if previous.parent != RELEASES or not previous.is_dir():
            raise RuntimeError('Invalid rollback release')
        activate(previous)
    else:
        CURRENT.unlink(missing_ok=True)
    run('systemctl', 'daemon-reload')
    if record['enabled']:
        run('systemctl', 'enable', '--now', 'hearth-captive.service')
    else:
        subprocess.run(['systemctl', 'disable', 'hearth-captive.service'], capture_output=True)
    if WIFI_HELPER in record['files']:
        run('systemctl', 'restart', 'hearth-wifi.service')
    run('systemctl', 'restart', 'hearth-portal.service')


def missing_native_tools():
    return [tool for tool in ('/usr/sbin/ip', '/usr/sbin/nft', '/usr/sbin/wpa_cli', '/usr/bin/networkctl', '/usr/bin/systemd-run') if not Path(tool).exists()]


def main(payload):
    mode = payload['mode']
    if mode in ('check', 'plan'):
        result = check(payload)
        print(json.dumps(result, indent=2))
        return int(mode == 'check' and not result['healthy'])
    if os.geteuid() != 0:
        raise RuntimeError('Deployment requires root')
    if mode == 'apply':
        converged = check(payload)
        if converged['healthy']:
            print(json.dumps({'changed': False, **converged}))
            return 0
    safe_dir(BASE)
    safe_dir(RELEASES)
    with (BASE / '.captive-deploy.lock').open('a') as stream:
        fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if mode == 'rollback':
            active = pointer()
            if not active:
                raise RuntimeError('No deployed captive release to roll back')
            restore(json.loads((active / 'rollback.json').read_text()))
            print(json.dumps({'rolled_back': True, 'approvals_preserved': True}))
            return 0
        if mode != 'apply':
            raise RuntimeError('Unsupported deployment mode')
        before = check(payload)
        if before['healthy']:
            print(json.dumps({'changed': False, **before}))
            return 0
        if any('Pinned browser' in s for s in before['issues']):
            raise RuntimeError('Pinned browser provisioning must pass before portal deployment')
        if missing_native_tools():
            raise RuntimeError('Missing existing native dependencies: ' + ', '.join(missing_native_tools()))
        ensure_proxy_account()
        safe_dir(STATE, 0o700)
        if STATE.stat().st_mode & 0o077:
            raise RuntimeError('Approval state must be mode 0700')
        safe_dir(CONFIG.parent)
        if not CONFIG.exists():
            atomic(CONFIG, b'{"schema":1,"capport_urls":{}}\n', 0o600)
        elif CONFIG.is_symlink() or CONFIG.stat().st_uid != 0 or CONFIG.stat().st_mode & 0o077:
            raise RuntimeError('Unsafe portal configuration')
        config = json.loads(CONFIG.read_text())
        if 'manual_ssh_uids' not in config:
            config['manual_ssh_uids'] = [int(os.environ.get('SUDO_UID', '0'))]
            atomic(CONFIG, (json.dumps(config, indent=2) + '\n').encode(), 0o600)
        release = RELEASES / uuid.uuid4().hex
        release.mkdir(mode=0o755)
        for name, content in payload['files'].items():
            if Path(name).name != name:
                raise RuntimeError('Invalid deployment asset path')
            atomic(release / name, content.encode())
        run('systemd-analyze', 'verify', str(release / 'hearth-captive.service'))
        # No network/portal operations: PrivateNetwork=yes and synthetic routed fixture.
        validation = json.loads(run('/usr/bin/python3', '-B', str(release / 'broker.py'), '--offline-test'))
        if validation.get('offline_fixture') != 'passed':
            raise RuntimeError('Offline browser tests failed')
        proxy_validation = json.loads(run('systemd-run', '--quiet', '--wait', '--pipe', '--collect', '--unit=hearth-proxy-fixture-' + uuid.uuid4().hex[:12], '--property=User=hearth-proxy', '--property=PrivateNetwork=yes', '--property=PrivateTmp=yes', '--property=NoNewPrivileges=yes', '--property=CapabilityBoundingSet=', '--property=ProtectSystem=strict', '--property=ProtectHome=yes', '--property=MemoryMax=128M', '--property=RuntimeMaxSec=30', '/usr/bin/python3', '-B', str(release / 'proxy_fixture.py')))
        if not proxy_validation.get('proxy_fixture') == 'passed':
            raise RuntimeError('Offline proxy tests failed')
        validation['proxy_fixture'] = proxy_validation
        hashes = {name: hashlib.sha256(content.encode()).hexdigest() for name, content in payload['files'].items()}
        atomic(release / 'release-manifest.json', json.dumps(hashes, sort_keys=True).encode())
        current = pointer()
        # One-time adoption of an earlier deployment is allowed only when
        # every asset exactly matches this reviewed payload and is root-owned.
        if current and not (current / 'release-manifest.json').exists() and all(file_ok(current / name, content.encode()) for name, content in payload['files'].items()):
            atomic(current / 'release-manifest.json', json.dumps(hashes, sort_keys=True).encode())
        old = snapshot()
        atomic(release / 'rollback.json', json.dumps(old).encode(), 0o600)
        try:
            # Existing LAN/AP/WPA/networkd/firewall services are never restarted.
            subprocess.run(['systemctl', 'stop', 'hearth-captive.service'], capture_output=True, timeout=25)
            activate(release)
            dashboard_changed = any(not file_ok(Path(target), payload['files'][name].encode()) for name, target in TARGETS.items() if name != 'hearth-captive.service')
            wifi_changed = not file_ok(Path(WIFI_HELPER), payload['files']['wifi.py'].encode())
            for name, target in TARGETS.items():
                if not file_ok(Path(target), payload['files'][name].encode()):
                    atomic(Path(target), payload['files'][name].encode())
            run('systemctl', 'daemon-reload')
            run('systemctl', 'enable', '--now', 'hearth-captive.service')
            if wifi_changed:
                run('systemctl', 'restart', 'hearth-wifi.service')
            if dashboard_changed:
                run('systemctl', 'restart', 'hearth-portal.service')
            after = check(payload)
            if not after['healthy']:
                raise RuntimeError('Post-deployment checks failed')
        except Exception:
            restore(old)
            raise
        print(json.dumps({'changed': True, 'offline_validation': validation, **after}, indent=2))
        return 0


if __name__ == '__main__':
    try:
        sys.exit(main(PAYLOAD))
    except Exception as error:
        print('Captive deployment failed: ' + str(error), file=sys.stderr)
        sys.exit(1)
