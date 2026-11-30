"""Install or remove only Hearth's opt-in telemetry units on the local Pi."""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time

SOURCE = Path(__file__).resolve().parent
BASE = Path("/opt/hearth")
UNITS = Path("/etc/systemd/system")
EXPORTER = Path("/usr/bin/prometheus-node-exporter")
MANIFEST = BASE / "telemetry/manifest.json"
STATUS = Path("/run/hearth-telemetry/status.json")


def systemctl(*args, check=True):
    return subprocess.run(["systemctl", *args], check=check, timeout=45).returncode == 0


def files(exporter):
    result = {BASE / "telemetry/collector.py": SOURCE / "collector.py",
              BASE / "telemetry/energy.py": SOURCE / "energy.py",
              UNITS / "hearth-telemetry.service": SOURCE / "hearth-telemetry.service"}
    if exporter:
        unit = "hearth-node-exporter.service"
        result[UNITS / unit] = SOURCE / unit
    return result


def same(path, source):
    return not path.is_symlink() and path.is_file() and path.read_bytes() == source.read_bytes()


def put(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(data)
            stream.flush()
            temporary.chmod(0o644)
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def fresh_sample(since=0):
    try:
        data = json.loads(STATUS.read_text())
        return (data["version"] == 1 and data["sampled_at"] >= since
                and 0 <= time.time() - data["sampled_at"] <= 45)
    except (OSError, ValueError, KeyError, TypeError):
        return False


def converged(desired, units, since=0):
    return (all(same(path, source) for path, source in desired.items()) and fresh_sample(since)
            and all(systemctl("is-enabled", "--quiet", unit, check=False)
                    and systemctl("is-active", "--quiet", unit, check=False) for unit in units))


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def ownership():
    allowed = files(True)
    if MANIFEST.is_symlink() or (MANIFEST.exists() and not MANIFEST.is_file()):
        raise RuntimeError(f"Unexpected manifest path: {MANIFEST}")
    entries = json.loads(MANIFEST.read_bytes()) if MANIFEST.exists() else {}
    if not isinstance(entries, dict) or entries.keys() - {str(path) for path in allowed}:
        raise RuntimeError("Invalid telemetry manifest")
    for path in allowed:
        if path.is_symlink() or (path.exists() and not path.is_file()):
            raise RuntimeError(f"Unexpected installation path: {path}")
        if path.exists() and entries.get(str(path)) != digest(path):
            raise RuntimeError(f"Refusing to modify unmanaged or locally edited path: {path}")
    return entries


def apply(desired, units, entries):
    old = {path: path.read_bytes() if path.is_file() else None for path in desired}
    before = {unit: (systemctl("is-enabled", "--quiet", unit, check=False),
                     systemctl("is-active", "--quiet", unit, check=False)) for unit in units}
    try:
        for path, source in desired.items():
            if not same(path, source):
                put(path, source.read_bytes())
        systemctl("daemon-reload")
        activation_started = time.time()
        for unit in units:
            systemctl("enable", unit)
            systemctl("restart", unit)
        for _ in range(25):
            if converged(desired, units, activation_started):
                entries.update({str(path): digest(path) for path in desired})
                put(MANIFEST, (json.dumps(entries, sort_keys=True) + "\n").encode())
                print("Telemetry active")
                return
            time.sleep(0.2)
        raise RuntimeError("Telemetry activation check failed")
    except BaseException:
        systemctl("stop", *reversed(units), check=False)
        for unit, (enabled, _) in before.items():
            if not enabled:
                systemctl("disable", unit, check=False)
        for path, prior in old.items():
            if prior is None:
                path.unlink(missing_ok=True)
            else:
                put(path, prior)
        systemctl("daemon-reload")
        for unit, (enabled, active) in before.items():
            if enabled:
                systemctl("enable", unit)
            if active:
                systemctl("start", unit)
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("plan", "check", "apply", "rollback"))
    parser.add_argument("--with-exporter", action="store_true")
    args = parser.parse_args()
    desired = files(args.with_exporter or args.mode == "rollback")
    units = [path.name for path in desired if path.suffix == ".service"]
    if args.mode == "plan":
        print(json.dumps({"paths": [str(path) for path in desired],
                          "units": units, "listen": "10.42.0.1:9100" if args.with_exporter else None,
                          "exporter_binary_present": EXPORTER.is_file()}, indent=2))
        return 0
    if args.mode == "check":
        healthy = converged(desired, units)
        print(json.dumps({"healthy": healthy}))
        return int(not healthy)
    if os.geteuid():
        parser.error("apply and rollback require root")
    if args.with_exporter and args.mode == "apply":
        if not EXPORTER.is_file():
            parser.error("review and install the Debian prometheus-node-exporter package first")
        default = "prometheus-node-exporter.service"
        state = subprocess.run(["systemctl", "is-enabled", default], capture_output=True,
                               text=True, timeout=45).stdout.strip()
        if state not in {"disabled", "masked"} or systemctl(
                "is-active", "--quiet", default, check=False):
            parser.error("stop and disable or persistently mask the package's default listener before applying")
    BASE.mkdir(parents=True, exist_ok=True)
    with (BASE / ".captive-deploy.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        entries = ownership()
        if args.mode == "rollback":
            installed = [unit for unit in reversed(units) if (UNITS / unit).is_file()]
            if installed:
                systemctl("disable", "--now", *installed)
            for path in desired:
                path.unlink(missing_ok=True)
            MANIFEST.unlink(missing_ok=True)
            if installed:
                systemctl("daemon-reload")
        elif converged(desired, units):
            print("Telemetry already active")
        else:
            if not shutil.which("systemd-analyze"):
                raise RuntimeError("systemd-analyze is required to validate units")
            with tempfile.TemporaryDirectory() as stage:
                staged = []
                for source in desired.values():
                    if source.suffix == ".service":
                        staged.append(shutil.copyfile(source, Path(stage) / source.name))
                subprocess.run(["systemd-analyze", "verify", *staged], check=True, timeout=45)
            apply(desired, units, entries)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
