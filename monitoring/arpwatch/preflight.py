"""Report readiness for the scope-limited Hearth arpwatch service."""
import json
from pathlib import Path
import re
import subprocess


def output(*args):
    try:
        return subprocess.run(args, text=True, capture_output=True, check=True,
                              timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def preflight(sysfs=Path("/sys"), binary=Path("/usr/sbin/arpwatch")):
    policy = output("/usr/bin/apt-cache", "policy", "arpwatch")
    candidate = re.search(r"^\s*Candidate:\s*(\S+)\s*$", policy, re.MULTILINE)
    stock = output("/usr/bin/systemctl", "list-units", "--all", "--plain", "--no-legend",
                   "arpwatch*.service")
    active_stock = any(len(row.split()) >= 3 and row.split()[2] in
                       {"active", "activating", "reloading", "deactivating"}
                       for row in stock.splitlines())
    return {"interface": "br-lan",
            "bridge_present": (sysfs / "class/net/br-lan/bridge").is_dir(),
            "binary_present": binary.is_file(),
            "apt_candidate": candidate[1] if candidate and candidate[1] != "(none)" else None,
            "stock_service_active": active_stock,
            "hearth_service_active": output("/usr/bin/systemctl", "is-active",
                                             "hearth-arpwatch.service").strip() == "active"}


if __name__ == "__main__":
    print(json.dumps(preflight(), indent=2))
