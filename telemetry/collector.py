"""Bounded, read-only Hearth telemetry published into volatile storage."""
import json
from pathlib import Path
import re
import subprocess
import tempfile
import time

if __package__:
    from . import energy
else:
    import energy

WANS = ("wan-sat", "wan-cell", "wan-wifi", "wan-phone")
OUTPUT = Path("/run/hearth-telemetry")
HEALTH = Path("/run/hearth-wan/status.json")
STARLINK_PROFILE = Path("/etc/systemd/network/20-hearth-starlink.network")
STATES = {"absent", "unconfigured", "unknown", "online", "offline"}
SAMPLE_INTERVAL = 15


def read_health(path, now):
    try:
        with path.open() as stream:
            document = json.loads(stream.read(32769))
        timestamp = document["sampled_at"]
        rows = document["wans"]
        if (document["version"] == 1 and type(timestamp) in (int, float)
                and 0 <= now - timestamp <= 45 and isinstance(rows, dict)):
            return document
    except (OSError, ValueError, TypeError, KeyError):
        pass
    return {}


def number(value, minimum, maximum):
    if type(value) in (int, float) and minimum <= value <= maximum:
        return value
    return None


def read_int(path, base=10):
    try:
        return int(path.read_text().strip(), base)
    except (OSError, ValueError):
        return None


def command(*args):
    try:
        return subprocess.run(args, capture_output=True, text=True, timeout=2,
                              check=True).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def collect(sysfs=Path("/sys"), health=HEALTH, now=None, *,
            mode_path=energy.MODE_PATH, battery_path=energy.BATTERY_PATH,
            starlink_profile=STARLINK_PROFILE):
    now = time.time() if now is None else now
    snapshot = read_health(health, now)
    result = {"version": 1, "sampled_at": now, "active": None, "wans": {},
              "temperature_celsius": None, "throttled": None,
              "errors": [] if snapshot else ["wan_health_unavailable"]}
    temperature = read_int(sysfs / "class/thermal/thermal_zone0/temp")
    if temperature is not None:
        result["temperature_celsius"] = number(temperature / 1000, -40, 150)
    power = energy.collect(sysfs, now, command("/usr/bin/vcgencmd", "get_throttled"),
                           mode_path, battery_path)
    result["energy"] = power
    result["throttled"] = power["throttled"]
    for interface in WANS:
        device = sysfs / "class/net" / interface
        if interface == "wan-sat" and not device.exists() and starlink_profile.is_file():
            eth0 = sysfs / "class/net" / "eth0"
            if (eth0 / "device/driver").resolve().name == "bcmgenet":
                device = eth0
        health_row = snapshot.get("wans", {}).get(interface)
        if not isinstance(health_row, dict):
            health_row = {}
        if not device.exists():
            health_row = {}
        state = health_row.get("state")
        verified = health_row.get("verified_https")
        row = {
            "state": state if isinstance(state, str) and state in STATES else
            ("unknown" if device.exists() else "absent"),
            "verified_https": verified if type(verified) is bool else None,
            "rtt_seconds": number(health_row.get("rtt_seconds"), 0, 60),
            "packet_loss_ratio": number(health_row.get("packet_loss_ratio"), 0, 1),
        }
        for direction in ("rx", "tx"):
            row[f"{direction}_bytes_total"] = number(
                read_int(device / "statistics" / f"{direction}_bytes"), 0, 2**64 - 1)
        if interface == "wan-wifi" and device.exists():
            link = command("/usr/sbin/iw", "dev", interface, "link")
            row["associated"] = (True if link.startswith("Connected to ") else
                                 False if link.strip() == "Not connected." else None)
            signal = re.search(r"^\s*signal:\s*(-?\d+) dBm", link, re.MULTILINE)
            row["signal_dbm"] = number(int(signal.group(1)), -150, 0) if signal else None
        result["wans"][interface] = row
    active = snapshot.get("active")
    if active in WANS and result["wans"][active]["state"] != "absent":
        result["active"] = active
    return result


def prometheus(sample):
    lines = [f'hearth_sample_timestamp_seconds {sample["sampled_at"]}',
             f'hearth_collector_errors {len(sample["errors"])}']
    for field in ("temperature_celsius", "throttled"):
        value = sample[field]
        if value is not None:
            lines.append(f'hearth_system_{field} {int(value) if isinstance(value, bool) else value}')
    power = sample.get("energy")
    if power:
        if power["mode"] in energy.MODES:
            lines.append(f'hearth_energy_mode{{mode="{power["mode"]}"}} 1')
        if power["advisory_mode"] in energy.MODES:
            lines.append(f'hearth_energy_advisory_mode{{mode="{power["advisory_mode"]}"}} 1')
        lines.append(f'hearth_energy_mode_config_valid {int(power["mode_config_valid"])}')
        for field in ("undervoltage", "undervoltage_since_boot", "throttled_since_boot"):
            if power[field] is not None:
                lines.append(f'hearth_system_{field} {int(power[field])}')
        battery = power["battery"]
        if battery is not None:
            lines.extend((
                f'hearth_battery_sample_timestamp_seconds {battery["sampled_at"]}',
                f'hearth_battery_soc_ratio {battery["soc_percent"] / 100}',
                f'hearth_battery_charging {int(battery["charging"])}',
            ))
    for interface, row in sample["wans"].items():
        labels = f'{{wan="{interface}"}}'
        lines.append(f'hearth_wan_state{{wan="{interface}",state="{row["state"]}"}} 1')
        if row["state"] in {"online", "offline"}:
            lines.append(f'hearth_wan_online{labels} {int(row["state"] == "online")}')
        for field in ("verified_https", "rtt_seconds", "packet_loss_ratio", "rx_bytes_total",
                      "tx_bytes_total", "associated", "signal_dbm"):
            value = row.get(field)
            if value is not None:
                metric = f'hearth_wifi_{field}' if field in {"associated", "signal_dbm"} else f'hearth_wan_{field}'
                if field.endswith("_total") and not any(line == f"# TYPE {metric} counter" for line in lines):
                    lines.append(f"# TYPE {metric} counter")
                lines.append(f'{metric}{labels} {int(value) if isinstance(value, bool) else value}')
    return "\n".join(lines) + "\n"


def publish(path, content):
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(content)
            stream.flush()
            temporary.chmod(0o644)
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


if __name__ == "__main__":
    while True:
        start = time.monotonic()
        sample = collect()
        publish(OUTPUT / "status.json", json.dumps(sample, allow_nan=False) + "\n")
        publish(OUTPUT / "hearth.prom", prometheus(sample))
        time.sleep(max(0, SAMPLE_INTERVAL - (time.monotonic() - start)))
