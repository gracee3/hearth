#!/usr/bin/env python3
"""Provision the dedicated onboard Starlink uplink on the Pi."""
import argparse
import fcntl
import json
import os
from pathlib import Path
import stat
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
STATE = Path("/opt/hearth/starlink")
FIREWALL = Path("/etc/nftables.conf")
NETWORK = Path("/etc/systemd/network/20-hearth-starlink.network")
OLD = Path("/etc/systemd/network/20-hearth-provision.network")
RULES = (
    ("inet", "hearth", "forward", "hearth-starlink-out",
     'iifname "br-lan" oifname "eth0" ip saddr 10.42.0.0/24 accept'),
    ("inet", "hearth", "forward", "hearth-starlink-return",
     'iifname "eth0" oifname "br-lan" ip daddr 10.42.0.0/24 ct state established,related accept'),
    ("ip", "hearth_nat", "postrouting", "hearth-starlink-nat",
     'ip saddr 10.42.0.0/24 oifname "eth0" masquerade'),
)


def run(*args, data=None):
    return subprocess.run(args, check=True, input=data, text=True,
                          stdout=subprocess.PIPE, timeout=20).stdout


def put(path, data, mode=0o644):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        staged = Path(stream.name)
        try:
            stream.write(data)
            stream.close()
            staged.chmod(mode)
            staged.replace(path)
        finally:
            staged.unlink(missing_ok=True)


def rule_text(tag, expression):
    return f'{expression} comment "{tag}"'


def firewall_revision(base):
    result = base.decode()
    for chain in ("forward", "postrouting"):
        anchor = f"    chain {chain} {{\n"
        if result.count(anchor) != 1:
            raise ValueError(f"Unexpected persistent firewall chain: {chain}")
        end = result.index("\n    }", result.index(anchor))
        extra = "".join(f"\n        {rule_text(tag, expr)}"
                        for _, _, name, tag, expr in RULES if name == chain)
        result = result[:end] + extra + result[end:]
    return result.encode()


def handles():
    found = {}
    for family, table, chain in dict.fromkeys(rule[:3] for rule in RULES):
        data = json.loads(run("/usr/sbin/nft", "-j", "-a", "list", "chain", family, table, chain))
        for item in data["nftables"]:
            rule = item.get("rule", {})
            tag = rule.get("comment", "")
            if tag.startswith("hearth-starlink-"):
                if tag in found:
                    raise ValueError("Duplicate Starlink rule")
                found[tag] = (family, table, chain, rule["handle"])
    return found


def transaction(add):
    if add:
        commands = [f"add rule {family} {table} {chain} {rule_text(tag, expr)}"
                    for family, table, chain, tag, expr in RULES]
    else:
        commands = [f"delete rule {family} {table} {chain} handle {handle}"
                    for family, table, chain, handle in handles().values()]
    if commands:
        run("/usr/sbin/nft", "-f", "-", data="\n".join(commands) + "\n")


def network_reload():
    run("/usr/bin/networkctl", "reload")
    run("/usr/bin/networkctl", "reconfigure", "eth0")


def ownership(profile):
    expected = {rule[3]: rule[:3] for rule in RULES}
    actual = {tag: value[:3] for tag, value in handles().items()}
    if STATE.is_dir():
        base = (STATE / "nftables.conf").read_bytes()
        saved = (STATE / "provision.network").read_bytes()
        if (FIREWALL.read_bytes() != firewall_revision(base) or OLD.exists()
                or NETWORK.read_bytes() != profile or actual != expected):
            raise ValueError("Installed Starlink configuration has drift")
        return base, saved
    if NETWORK.exists() or not OLD.is_file() or actual:
        raise ValueError("Unmanaged Starlink configuration or missing provisioning profile")
    base = FIREWALL.read_bytes()
    if base != (ROOT / "config/nftables/hearth-trusted-router.nft").read_bytes():
        raise ValueError("Persistent trusted firewall differs from the reviewed template")
    return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("plan", "check", "apply", "rollback"))
    args = parser.parse_args()
    profile = (ROOT / "config/networkd/20-hearth-starlink.network").read_bytes()
    if os.geteuid():
        parser.error("Run with sudo to inspect the live firewall")
    with Path("/opt/hearth/.captive-deploy.lock").open("a" if args.mode in {"apply", "rollback"} else "r") as lock:
        fcntl.flock(lock, (fcntl.LOCK_EX if args.mode in {"apply", "rollback"} else fcntl.LOCK_SH) | fcntl.LOCK_NB)
        installed = ownership(profile)
        if args.mode in {"plan", "check"}:
            print(json.dumps({"installed": bool(installed), "interface": "eth0", "route_metric": 100}))
            return int(args.mode == "check" and not installed)
        if bool(installed) == (args.mode == "apply"):
            print("Starlink configuration already converged")
            return 0
        if (Path("/sys/class/net/eth0/carrier").read_text().strip() != "0"
                or not (Path("/sys/class/net/eth0/device/driver").resolve().name == "bcmgenet")):
            raise ValueError("Disconnect the onboard Ethernet cable before changing its configuration")
        if args.mode == "rollback":
            base, saved = installed
            transaction(False)
            put(FIREWALL, base, stat.S_IMODE(FIREWALL.stat().st_mode))
            put(OLD, saved)
            NETWORK.unlink()
            network_reload()
        else:
            base, saved = FIREWALL.read_bytes(), OLD.read_bytes()
            revised = firewall_revision(base)
            run("/usr/sbin/nft", "-c", "-f", "-", data=revised.decode())
            STATE.mkdir(mode=0o700)
            put(STATE / "nftables.conf", base, 0o600)
            put(STATE / "provision.network", saved, 0o600)
            try:
                transaction(True)
                put(FIREWALL, revised, stat.S_IMODE(FIREWALL.stat().st_mode))
                put(NETWORK, profile)
                OLD.unlink()
                network_reload()
                ownership(profile)
            except Exception:
                transaction(False)
                put(FIREWALL, base, stat.S_IMODE(FIREWALL.stat().st_mode))
                put(OLD, saved)
                NETWORK.unlink(missing_ok=True)
                network_reload()
                (STATE / "nftables.conf").unlink()
                (STATE / "provision.network").unlink()
                STATE.rmdir()
                raise
            print("Starlink configuration active. Plug in the Mini for field validation.")
            return 0
        (STATE / "nftables.conf").unlink()
        (STATE / "provision.network").unlink()
        STATE.rmdir()
        print("Starlink configuration rolled back")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
