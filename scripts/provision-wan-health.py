"""Stage or retire the optional WAN health sampler on the local router."""
import argparse
import fcntl
import hashlib
import ipaddress
import json
import os
import re
from pathlib import Path
import subprocess
import stat
import tempfile

ROOT = Path(__file__).resolve().parents[1]
BASE = Path("/opt/hearth/wan-health")
UNITS = Path("/etc/systemd/system")
RUNTIME = Path("/run/hearth-wan")
TIMER = "hearth-wan-health.timer"
SERVICE = "hearth-wan-health.service"
TOOLS = ("/usr/bin/python3", "/usr/bin/networkctl", "/usr/bin/ping",
         "/usr/bin/systemctl", "/usr/bin/systemd-analyze")


def run(*args):
    return subprocess.run(args, capture_output=True, text=True, timeout=30, check=True)


def digest(data):
    return hashlib.sha256(data).hexdigest()


class Provisioner:
    def __init__(self, base=BASE, units=UNITS):
        self.base = base
        self.manifest = base / "manifest.json"
        self.paths = {name: directory / name for directory, name in (
            (base, "health.py"), (base, "wan-health.env"), (units, SERVICE), (units, TIMER),
        )}

    def payload(self, target, https_host=None):
        environment = f"HEARTH_WAN_PROBE_IPV4={target}\n"
        if https_host:
            if not re.fullmatch(r"[a-zA-Z0-9.-]{1,253}", https_host):
                raise ValueError("Invalid HTTPS probe hostname")
            environment += f'HEARTH_WAN_HTTPS_ARGS="--https-host {https_host}"\n'
        return {
            "health.py": (ROOT / "wan/health.py").read_bytes(),
            "wan-health.env": environment.encode(),
            **{name: (ROOT / "config/systemd" / name).read_bytes() for name in (SERVICE, TIMER)},
        }

    def inventory(self):
        if self.base.is_symlink():
            raise RuntimeError(f"Refusing symlink at {self.base}")
        paths = self.paths | {"manifest": self.manifest}
        for path in paths.values():
            if path.is_symlink() or (path.exists() and not path.is_file()):
                raise RuntimeError(f"Refusing unmanaged path: {path}")
        current = {name: digest(path.read_bytes()) for name, path in self.paths.items() if path.exists()}
        if not current and not self.base.exists():
            return {}
        if not self.manifest.is_file() or not current or json.loads(self.manifest.read_text()) != current:
            raise RuntimeError("WAN health paths have unmanaged contents or deployment drift")
        if set(current) != set(self.paths) or {p.name for p in self.base.iterdir()} != {
                "health.py", "wan-health.env", "manifest.json"}:
            raise RuntimeError("WAN health deployment has missing files or unrecognized contents")
        return current

    def check(self):
        installed = bool(self.inventory())
        active = False
        snapshot_valid = False
        if installed:
            try:
                run("/usr/bin/systemctl", "is-enabled", "--quiet", TIMER)
                run("/usr/bin/systemctl", "is-active", "--quiet", TIMER)
                active = True
                run("/usr/bin/python3", "-B", str(self.paths["health.py"]), "--check")
                snapshot_valid = True
            except subprocess.CalledProcessError:
                pass
        return {"installed": installed, "timer_active": active, "snapshot_valid": snapshot_valid,
                "healthy": active and snapshot_valid}

    def stop(self):
        run("/usr/bin/systemctl", "disable", "--now", TIMER)
        run("/usr/bin/systemctl", "stop", SERVICE)
        if RUNTIME.exists():
            run("/usr/bin/systemctl", "clean", "--what=runtime", SERVICE)

    def remove(self):
        for path in self.paths.values():
            path.unlink(missing_ok=True)
        self.manifest.unlink(missing_ok=True)
        self.base.rmdir()
        run("/usr/bin/systemctl", "daemon-reload")

    def apply(self, target, https_host=None):
        data = self.payload(target, https_host)
        expected = {name: digest(content) for name, content in data.items()}
        current = self.inventory()
        if current:
            if current != expected:
                raise RuntimeError("Retire the installed version before changing the probe target or package")
            report = self.check()
            if not report["healthy"]:
                raise RuntimeError("Installed sampler is unhealthy. Inspect its service and roll back before retrying")
            return {"changed": False, **report}
        missing = [tool for tool in TOOLS if not Path(tool).is_file()]
        if missing:
            raise RuntimeError("Missing native dependencies: " + ", ".join(missing))
        # Refuse units loaded from other systemd search paths, including transient overrides.
        for name in (SERVICE, TIMER):
            try:
                unit = run("/usr/bin/systemctl", "show", "-p", "LoadState", "--value", name)
                state = unit.stdout.strip()
            except subprocess.CalledProcessError as error:
                if not error.stdout or error.stdout.strip() != "not-found":
                    raise
                state = "not-found"
            if state != "not-found":
                raise RuntimeError(f"Refusing existing systemd unit: {name}")
        self.base.mkdir(mode=0o755)
        created = []
        loaded = False
        try:
            for name in ("health.py", "wan-health.env"):
                self.paths[name].write_bytes(data[name])
                created.append(self.paths[name])
            with tempfile.TemporaryDirectory() as stage:
                for name in (SERVICE, TIMER):
                    (Path(stage) / name).write_bytes(data[name])
                run("/usr/bin/systemd-analyze", "verify", str(Path(stage) / SERVICE), str(Path(stage) / TIMER))
                for name in (SERVICE, TIMER):
                    # Exclusive creation also protects against a concurrent manual install.
                    with self.paths[name].open("xb") as stream:
                        created.append(self.paths[name])
                        stream.write(data[name])
            created.append(self.manifest)
            self.manifest.write_text(json.dumps(expected))
            run("/usr/bin/systemctl", "daemon-reload")
            loaded = True
            run("/usr/bin/systemctl", "start", SERVICE)
            run("/usr/bin/python3", "-B", str(self.paths["health.py"]), "--check")
            run("/usr/bin/systemctl", "enable", "--now", TIMER)
            report = self.check()
            if not report["healthy"]:
                raise RuntimeError("WAN health activation did not pass checks")
            return {"changed": True, **report}
        except Exception:
            if loaded:
                self.stop()
            for path in reversed(created):
                path.unlink(missing_ok=True)
            self.base.rmdir()
            run("/usr/bin/systemctl", "daemon-reload")
            raise

    def rollback(self):
        if not self.inventory():
            return {"changed": False, "installed": False}
        self.stop()
        self.remove()
        return {"changed": True, "installed": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("plan", "check", "apply", "rollback"))
    parser.add_argument("--target", type=ipaddress.IPv4Address)
    parser.add_argument("--https-host", help="approved TLS hostname for the target IPv4")
    args = parser.parse_args()
    if args.mode == "apply" and args.target is None:
        parser.error("apply requires --target")
    if args.target and (not args.target.is_global or args.target.is_multicast):
        parser.error("target must be a public unicast IPv4 address")
    install = Provisioner()
    try:
        if args.mode in ("plan", "check"):
            result = install.check()
            if args.mode == "plan":
                result.update(missing_native_tools=[tool for tool in TOOLS if not Path(tool).is_file()],
                              target=str(args.target) if args.target else None, https_host=args.https_host,
                              files=[str(p) for p in install.paths.values()])
        else:
            if os.geteuid() != 0:
                parser.error("apply and rollback require root")
            install.base.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
            parent = install.base.parent.lstat()
            if not stat.S_ISDIR(parent.st_mode) or parent.st_uid != 0 or parent.st_mode & 0o022:
                raise RuntimeError("Deployment parent must be a root-owned directory without group/other write access")
            lock_path = install.base.parent / ".captive-deploy.lock"
            with os.fdopen(os.open(lock_path, os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600), "a") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                result = install.apply(args.target, args.https_host) if args.mode == "apply" else install.rollback()
        print(json.dumps(result, indent=2))
        return int(args.mode == "check" and not result["healthy"])
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        parser.exit(1, f"WAN health provisioning failed: {error}\n")


if __name__ == "__main__":
    raise SystemExit(main())
