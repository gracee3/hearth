#!/usr/bin/env python3
"""Owned, optional browser provisioning. Check/plan never write or download."""
import contextlib
import datetime
import fcntl
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import platform
import pwd
import re
import shutil
import subprocess
import sys
import threading
import urllib.parse
import urllib.request
import uuid


class ProvisionError(Exception):
    pass


def digest(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def fingerprint(lock, smoke, requirements=""):
    return hashlib.sha256((json.dumps(lock, sort_keys=True) + smoke + requirements).encode()).hexdigest()


def safe_relative(name):
    path = Path(name)
    return not path.is_absolute() and bool(path.parts) and '..' not in path.parts


def tree_manifest(root):
    result = {}
    for directory, directories, files in os.walk(root, followlinks=False):
        for name in sorted(directories + files):
            path = Path(directory) / name
            relative = path.relative_to(root).as_posix()
            if relative == 'manifest.json':
                continue
            info = path.lstat()
            entry = {'mode': info.st_mode & 0o7777, 'uid': info.st_uid}
            if path.is_symlink():
                entry.update(kind='link', target=os.readlink(path))
            elif path.is_dir():
                entry.update(kind='directory')
            elif path.is_file():
                entry.update(kind='file', sha256=digest(path))
            else:
                raise ProvisionError('Unexpected special file in owned release: ' + relative)
            result[relative] = entry
    return result


def verify_tree(root, manifest):
    expected = manifest.get('files', {})
    if not expected or not all(safe_relative(name) for name in expected):
        return ['Invalid release file manifest']
    try:
        actual = tree_manifest(root)
    except (OSError, ProvisionError) as error:
        return [str(error)]
    issues = []
    for name in sorted(set(actual) | set(expected)):
        if actual.get(name) != expected.get(name):
            issues.append('Changed/missing owned component: ' + name)
        entry = actual.get(name, {})
        if entry.get('uid') != 0 or (entry.get('kind') != 'link' and entry.get('mode', 0) & 0o022):
            issues.append('Unsafe ownership/permissions: ' + name)
    return issues


def run(arguments, **kwargs):
    completed = subprocess.run(arguments, text=True, capture_output=True, timeout=kwargs.pop('timeout', 120), **kwargs)
    if completed.returncode:
        raise ProvisionError('Command failed: ' + ' '.join(map(str, arguments)) + '\n' + completed.stdout[-6000:] + completed.stderr[-6000:])
    return completed.stdout


class Provisioner:
    def __init__(self, payload, base=Path('/opt/hearth'), cache=Path('/var/cache/hearth'), state=Path('/var/lib/hearth/portals')):
        self.payload = payload
        self.lock = payload['lock']
        self.smoke_source = payload['smoke']
        self.identity = fingerprint(self.lock, self.smoke_source, payload['requirements'])
        self.base, self.cache, self.state = Path(base), Path(cache), Path(state)
        self.releases = self.base / 'browser-releases'
        self.account = 'hearth-portal'
        self.downloaded = 0
        self.validate_lock()

    def validate_lock(self):
        if self.lock.get('schema') != 1 or not self.lock.get('archives') or not self.lock.get('apt_packages'):
            raise ProvisionError('Incomplete reviewed browser lock')
        for item in self.lock['wheels'] + self.lock['archives']:
            if not re.fullmatch(r'[A-Za-z0-9_.+-]+', item['filename']) or not re.fullmatch(r'[a-f0-9]{64}', item['sha256']):
                raise ProvisionError('Invalid artifact identity')
            url = urllib.parse.urlsplit(item['url'])
            if url.scheme != 'https' or url.username or url.password or not item['size'] > 0:
                raise ProvisionError('Invalid artifact URL/size')
        if not all(re.fullmatch(r'[a-z0-9][a-z0-9+.-]+', name) for name in self.lock['apt_packages']):
            raise ProvisionError('Invalid APT package name')

    def platform_issues(self):
        release = dict(line.split('=', 1) for line in Path('/etc/os-release').read_text().splitlines() if '=' in line)
        issues = []
        if release.get('ID', '').strip('"') != 'debian' or release.get('VERSION_ID', '').strip('"') != '13':
            issues.append('Requires Debian 13')
        if platform.machine() not in ('aarch64', 'arm64') or sys.version_info[:2] != (3, 13):
            issues.append('Requires ARM64 CPython 3.13 for the locked binary wheels')
        return issues

    def apt_versions(self):
        result = subprocess.run(['dpkg-query', '-W', '-f=${binary:Package}\t${db:Status-Abbrev}\t${Version}\n', *self.lock['apt_packages']],
                                text=True, capture_output=True, check=False)
        return {parts[0].split(':')[0]: parts[2] for line in result.stdout.splitlines()
                if len(parts := line.split('\t')) == 3 and parts[1].startswith('ii')}

    def pointer(self, name):
        path = self.base / name
        if not path.is_symlink():
            if path.exists():
                raise ProvisionError('Refusing unmanaged path: ' + str(path))
            return None
        target = path.resolve()
        if target.parent != self.releases.resolve():
            raise ProvisionError('Pointer escapes owned releases: ' + str(path))
        return target

    def release_issues(self, release, require_current=True):
        try:
            if release.is_symlink() or release.stat().st_uid != 0 or release.stat().st_mode & 0o022:
                return ['Unsafe release directory']
            path = release / 'manifest.json'
            if path.is_symlink() or path.stat().st_uid != 0 or path.stat().st_mode & 0o022:
                return ['Unsafe release manifest']
            manifest = json.loads(path.read_text())
            if manifest.get('schema') != 1:
                return ['Unsupported manifest schema']
            if require_current and manifest.get('identity') != self.identity:
                return ['Active release differs from requested lock/smoke test']
            return verify_tree(release, manifest)
        except (OSError, ValueError):
            return ['Incomplete/unreadable release']

    def check(self):
        issues = self.platform_issues()
        versions = self.apt_versions()
        missing = sorted(set(self.lock['apt_packages']) - set(versions))
        issues += ['Missing APT package: ' + item for item in missing]
        active = self.pointer('browser-current')
        if active is None:
            issues.append('Browser environment not provisioned')
        else:
            issues += self.release_issues(active)
        for name in ('venv', 'browsers'):
            path = self.base / name
            if not path.is_symlink() or os.readlink(path) != 'browser-current/' + name:
                issues.append('Missing/unmanaged compatibility link: ' + name)
        try:
            account = pwd.getpwnam(self.account)
            if account.pw_uid == 0 or account.pw_dir != str(self.state) or account.pw_shell != '/usr/sbin/nologin':
                issues.append('Worker account differs from expected restricted account')
            info = self.state.stat()
            if self.state.is_symlink() or info.st_uid != account.pw_uid or info.st_mode & 0o077:
                issues.append('Worker private state permissions differ')
        except (KeyError, OSError):
            issues.append('Restricted worker account/state not provisioned')
        return {'healthy': not issues, 'identity': self.identity, 'active': str(active) if active else None,
                'issues': issues[:30], 'missing_apt': missing, 'apt_versions': versions}

    def cache_path(self, item, kind):
        return self.cache / ('browser-wheels' if kind == 'wheel' else 'browser-archives') / item['filename']

    def plan(self):
        result = self.check()
        downloads = []
        if not result['healthy']:
            for kind, items in [('wheel', self.lock['wheels']), ('archive', self.lock['archives'])]:
                for item in items:
                    path = self.cache_path(item, kind)
                    if not path.is_file() or path.is_symlink() or digest(path) != item['sha256']:
                        downloads.append({key: item[key] for key in ('filename', 'size', 'url', 'sha256')})
        result.update(mode='plan', downloads=downloads, download_bytes=sum(item['size'] for item in downloads),
                      services_to_enable=[], activation='atomic browser-current symlink after offline sandbox smoke test')
        if result['missing_apt']:
            result['apt_simulation'] = run(['apt-get', '-s', '--no-install-recommends', 'install', *result['missing_apt']])
        return result

    def owned_directory(self, path):
        if path.is_symlink():
            raise ProvisionError('Refusing directory symlink: ' + str(path))
        if path.exists() and (path.stat().st_uid != 0 or path.stat().st_mode & 0o022):
            raise ProvisionError('Directory is not safely root-owned: ' + str(path))
        path.mkdir(parents=True, exist_ok=True, mode=0o755)

    def fetch(self, item, kind):
        path = self.cache_path(item, kind)
        self.owned_directory(path.parent)
        if path.is_file() and not path.is_symlink() and digest(path) == item['sha256']:
            return path
        temporary = path.with_name(path.name + '.partial-' + uuid.uuid4().hex)
        try:
            print('Downloading locked artifact: ' + item['filename'], file=sys.stderr, flush=True)
            with urllib.request.urlopen(item['url'], timeout=45) as response, temporary.open('xb') as output:
                count = 0
                while chunk := response.read(1024 * 1024):
                    count += len(chunk)
                    if count > item['size']:
                        raise ProvisionError('Artifact exceeds locked size')
                    output.write(chunk)
            if count != item['size'] or digest(temporary) != item['sha256']:
                raise ProvisionError('Artifact checksum/size mismatch: ' + item['filename'])
            temporary.chmod(0o644)
            os.replace(temporary, path)
            self.downloaded += count
        finally:
            temporary.unlink(missing_ok=True)
        return path

    def ensure_account(self):
        try:
            entry = pwd.getpwnam(self.account)
            if entry.pw_uid == 0 or entry.pw_dir != str(self.state) or entry.pw_shell != '/usr/sbin/nologin':
                raise ProvisionError('Refusing to modify an unrelated existing account')
        except KeyError:
            run(['useradd', '--system', '--user-group', '--no-create-home', '--home-dir', str(self.state), '--shell', '/usr/sbin/nologin', self.account])
            entry = pwd.getpwnam(self.account)
        if self.state.is_symlink():
            raise ProvisionError('Refusing state symlink')
        if self.state.exists() and self.state.stat().st_uid not in (0, entry.pw_uid):
            raise ProvisionError('Refusing unrelated state owner')
        self.state.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chown(self.state, entry.pw_uid, entry.pw_gid)
        os.chmod(self.state, 0o700)

    @contextlib.contextmanager
    def archive_mirror(self):
        files = {item['filename']: self.cache_path(item, 'archive') for item in self.lock['archives']}

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                name = urllib.parse.urlsplit(self.path).path.rsplit('/', 1)[-1]
                if name not in files:
                    self.send_error(404)
                    return
                self.send_response(200)
                self.send_header('Content-Length', str(files[name].stat().st_size))
                self.end_headers()
                with files[name].open('rb') as stream:
                    shutil.copyfileobj(stream, self.wfile)

        server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield 'http://127.0.0.1:' + str(server.server_port)
        finally:
            server.shutdown()
            server.server_close()
            thread.join()

    def environment(self, release):
        return {'PATH': '/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin', 'LANG': 'C.UTF-8',
                'HOME': str(self.state), 'PYTHONNOUSERSITE': '1', 'PYTHONDONTWRITEBYTECODE': '1',
                'PIP_DISABLE_PIP_VERSION_CHECK': '1', 'PIP_NO_CACHE_DIR': '1',
                'PLAYWRIGHT_BROWSERS_PATH': str(release / 'browsers'), 'PLAYWRIGHT_SKIP_BROWSER_GC': '1'}

    def smoke(self, release, lock=None):
        lock = lock or self.lock
        command = ['systemd-run', '--quiet', '--wait', '--pipe', '--collect', '--unit=hearth-browser-smoke-' + uuid.uuid4().hex[:12]]
        properties = {'User': self.account, 'Group': self.account, 'PrivateNetwork': 'yes', 'PrivateTmp': 'yes',
                      'ProtectSystem': 'strict', 'ProtectHome': 'yes', 'PrivateDevices': 'yes',
                      'NoNewPrivileges': 'yes', 'CapabilityBoundingSet': '', 'ProtectKernelTunables': 'yes',
                      'ProtectKernelModules': 'yes', 'ProtectControlGroups': 'yes',
                      'ReadWritePaths': str(self.state), 'MemoryMax': '1G', 'TasksMax': '256',
                      'CPUQuota': '200%', 'RuntimeMaxSec': '90', 'TimeoutStopSec': '10', 'KillMode': 'control-group'}
        for key, value in properties.items():
            command += ['--property=' + key + '=' + value]
        for key, value in self.environment(release).items():
            command += ['--setenv=' + key + '=' + value]
        output = run(command + [str(release / 'venv/bin/python'), '-B', str(release / 'smoke.py'),
                                lock['browser']['version'], lock['playwright']], timeout=120)
        report = json.loads(output.strip().splitlines()[-1])
        if not report.get('offline_network') or report.get('renderer_seccomp') != 2:
            raise ProvisionError('Sandbox smoke test did not validate')
        return report

    def build(self, release):
        release.mkdir(mode=0o755)
        env = self.environment(release)
        (release / 'smoke.py').write_text(self.smoke_source)
        (release / 'lock.json').write_text(json.dumps(self.lock, indent=2) + '\n')
        (release / 'requirements.lock').write_text(self.payload['requirements'])
        output = run([sys.executable, '-m', 'venv', str(release / 'venv')], env=env)
        python = str(release / 'venv/bin/python')
        output += run([python, '-m', 'pip', 'install', '--no-index', '--find-links', str(self.cache / 'browser-wheels'),
                       '--require-hashes', '--only-binary=:all:', '--no-deps', '--no-compile', '-r', str(release / 'requirements.lock')], env=env)
        output += run([python, '-m', 'pip', 'check'], env=env)
        manifest_path = release / 'venv/lib/python3.13/site-packages/playwright/driver/package/browsers.json'
        bundled = json.loads(manifest_path.read_text())
        actual = next(item for item in bundled['browsers'] if item['name'] == 'chromium-headless-shell')
        if actual['revision'] != self.lock['browser']['revision'] or actual['browserVersion'] != self.lock['browser']['version']:
            raise ProvisionError('Wheel browser manifest differs from reviewed lock')
        with self.archive_mirror() as mirror:
            output += run([python, '-m', 'playwright', 'install', '--no-remove', '--only-shell', 'chromium'],
                          env={**env, 'PLAYWRIGHT_DOWNLOAD_HOST': mirror}, timeout=240)
        (release / 'install.log').write_text(output)
        if any(path.name.startswith(('chromium-', 'firefox-', 'webkit-')) for path in (release / 'browsers').iterdir()):
            raise ProvisionError('Unexpected full/other browser engine installed')
        report = self.smoke(release)
        versions = json.loads(run([python, '-c', 'import importlib.metadata,json; print(json.dumps({d.metadata["Name"]:d.version for d in importlib.metadata.distributions()}))'], env=env))
        inventory = {'schema': 1, 'created_utc': datetime.datetime.now(datetime.timezone.utc).isoformat(),
                     'os': 'Debian 13 ARM64', 'kernel': platform.release(), 'python': platform.python_version(),
                     'python_distributions': versions, 'apt_versions': self.apt_versions(), 'smoke': report,
                     'locked_artifact_bytes': sum(item['size'] for item in self.lock['wheels'] + self.lock['archives']),
                     'download_bytes_this_apply': self.downloaded, 'services_enabled': []}
        (release / 'inventory.json').write_text(json.dumps(inventory, indent=2) + '\n')
        manifest = {'schema': 1, 'identity': self.identity, 'files': tree_manifest(release)}
        (release / 'manifest.json').write_text(json.dumps(manifest, sort_keys=True, indent=2) + '\n')
        issues = self.release_issues(release)
        if issues:
            raise ProvisionError('; '.join(issues[:8]))
        return inventory

    def set_pointer(self, name, release):
        if release.parent != self.releases:
            raise ProvisionError('Activation target is outside owned releases')
        temporary = self.base / ('.' + name + '-' + uuid.uuid4().hex)
        try:
            temporary.symlink_to(release.relative_to(self.base))
            os.replace(temporary, self.base / name)
        finally:
            temporary.unlink(missing_ok=True)

    def compatibility_links(self):
        for name in ('venv', 'browsers'):
            path = self.base / name
            if path.is_symlink() and os.readlink(path) == 'browser-current/' + name:
                continue
            if path.exists() or path.is_symlink():
                raise ProvisionError('Refusing unmanaged compatibility path: ' + str(path))
            path.symlink_to('browser-current/' + name)

    def apply(self):
        if os.geteuid() != 0:
            raise ProvisionError('Apply requires root')
        before = self.check()
        if before['healthy']:
            return {'changed': False, **before}
        if self.platform_issues():
            raise ProvisionError('; '.join(self.platform_issues()))
        self.owned_directory(self.base)
        self.owned_directory(self.releases)
        for name in ('venv', 'browsers'):
            path = self.base / name
            if (path.exists() or path.is_symlink()) and (not path.is_symlink() or os.readlink(path) != 'browser-current/' + name):
                raise ProvisionError('Refusing unmanaged compatibility path: ' + str(path))
        with (self.base / '.browser-provision.lock').open('a') as stream:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
            before = self.check()
            if before['healthy']:
                return {'changed': False, **before}
            if shutil.disk_usage(self.base).free < 2 * 1024 ** 3:
                raise ProvisionError('Need at least 2 GiB free for staged browser provisioning')
            if before['missing_apt']:
                simulation = run(['apt-get', '-s', '--no-install-recommends', 'install', *before['missing_apt']])
                if re.search(r'^Remv ', simulation, re.M):
                    raise ProvisionError('APT proposes removals; review separately')
                run(['apt-get', '-y', '--no-install-recommends', 'install', *before['missing_apt']], timeout=600,
                    env={**os.environ, 'DEBIAN_FRONTEND': 'noninteractive'})
            for item in self.lock['wheels']:
                self.fetch(item, 'wheel')
            for item in self.lock['archives']:
                self.fetch(item, 'archive')
            self.ensure_account()
            release = self.releases / (self.identity[:16] + '-' + uuid.uuid4().hex[:8])
            inventory = self.build(release)
            old = self.pointer('browser-current')
            if old and not self.release_issues(old, require_current=False):
                self.set_pointer('browser-previous', old)
            self.compatibility_links()
            self.set_pointer('browser-current', release)
            return {'changed': True, 'active': str(release), 'inventory': inventory, 'healthy': self.check()['healthy']}

    def rollback(self):
        if os.geteuid() != 0:
            raise ProvisionError('Rollback requires root')
        with (self.base / '.browser-provision.lock').open('a') as stream:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
            previous, current = self.pointer('browser-previous'), self.pointer('browser-current')
            if previous is None or self.release_issues(previous, require_current=False):
                raise ProvisionError('No intact owned previous release available')
            lock = json.loads((previous / 'lock.json').read_text())
            report = self.smoke(previous, lock)
            self.set_pointer('browser-current', previous)
            if current and not self.release_issues(current, require_current=False):
                self.set_pointer('browser-previous', current)
            return {'rolled_back': True, 'active': str(previous), 'smoke': report}


def main(payload):
    provisioner = Provisioner(payload)
    mode = payload['mode']
    if mode == 'check':
        result = provisioner.check()
    elif mode == 'plan':
        result = provisioner.plan()
    elif mode == 'apply':
        result = provisioner.apply()
    elif mode == 'rollback':
        result = provisioner.rollback()
    else:
        raise ProvisionError('Unsupported provisioning mode')
    print(json.dumps(result, indent=2, sort_keys=True))
    return 1 if mode == 'check' and not result['healthy'] else 0


if __name__ == '__main__':
    try:
        if 'PAYLOAD' not in globals():
            root = Path(__file__).resolve().parents[1]
            PAYLOAD = {'mode': sys.argv[1].removeprefix('--'), 'lock': json.loads((root / 'provision/browser-lock.json').read_text()),
                       'requirements': (root / 'provision/browser-requirements.lock').read_text(),
                       'smoke': (root / 'provision/browser-smoke.py').read_text()}
        sys.exit(main(PAYLOAD))
    except (ProvisionError, OSError, ValueError, subprocess.TimeoutExpired) as error:
        print('Browser provisioning failed: ' + str(error), file=sys.stderr)
        sys.exit(1)
