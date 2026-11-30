"""Read optional energy inputs and recommend a mode without actuation."""
import json
import re
from pathlib import Path

MODES = ("full", "normal", "conservation", "critical", "offline", "recovery")
MODE_PATH = Path("/etc/hearth/energy-mode")
BATTERY_PATH = Path("/run/hearth-energy/battery.json")
MAX_AGE_SECONDS = 120


def read_mode(path):
    try:
        with path.open() as stream:
            raw = stream.read(33)
            mode = raw.strip() if len(raw) <= 32 else ""
    except FileNotFoundError:
        return "normal", True
    except (OSError, UnicodeError):
        return "normal", False
    if mode in MODES:
        return mode, True
    return "normal", False


def read_battery(path, now):
    try:
        with path.open() as stream:
            raw = stream.read(4097)
        if len(raw) > 4096:
            return None
        data = json.loads(raw)
        if type(data["version"]) is not int or data["version"] != 1:
            return None
        sampled_at = data["sampled_at"]
        soc = data["soc_percent"]
        charging = data["charging"]
        source = data["source"]
        if (type(sampled_at) in (int, float) and 0 <= now - sampled_at <= MAX_AGE_SECONDS
                and type(soc) in (int, float) and 0 <= soc <= 100
                and type(charging) is bool and isinstance(source, str)
                and re.fullmatch(r"[a-z][a-z0-9_-]{0,31}", source)):
            return {"sampled_at": sampled_at, "source": source,
                    "soc_percent": soc, "charging": charging}
    except (OSError, ValueError, KeyError, TypeError, RecursionError, OverflowError):
        pass
    return None


def voltage_alarm(sysfs):
    for sensor in sorted((sysfs / "class/hwmon").glob("hwmon*")):
        try:
            if (sensor / "name").read_text().strip() == "rpi_volt":
                alarm = (sensor / "in0_lcrit_alarm").read_text().strip()
                if alarm in {"0", "1"}:
                    return alarm == "1"
        except (OSError, UnicodeError):
            continue
    return None


def collect(sysfs, now, firmware, mode_path=MODE_PATH, battery_path=BATTERY_PATH):
    mode, valid = read_mode(mode_path)
    battery = read_battery(battery_path, now)
    match = re.fullmatch(r"throttled=(0x[0-9a-fA-F]{1,8})\s*", firmware)
    bits = int(match[1], 16) if match else None
    inherited_alarm = voltage_alarm(sysfs) if bits is None else None
    if battery is None:
        advisory, reason = None, "battery_unavailable"
    elif battery["soc_percent"] <= 15:
        advisory, reason = "critical", "battery_critical"
    elif battery["soc_percent"] <= 30:
        advisory, reason = "conservation", "battery_low"
    elif battery["charging"] and battery["soc_percent"] >= 40:
        advisory, reason = "recovery", "battery_charging"
    else:
        advisory, reason = "normal", "battery_nominal"
    return {
        "mode": mode, "mode_config_valid": valid,
        "advisory_mode": advisory, "reason": reason, "battery": battery,
        "undervoltage": inherited_alarm if bits is None else bool(bits & 1),
        "undervoltage_since_boot": None if bits is None else bool(bits & (1 << 16)),
        "throttled": None if bits is None else bool(bits & 4),
        "throttled_since_boot": None if bits is None else bool(bits & (1 << 18)),
    }
