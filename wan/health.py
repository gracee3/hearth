"""Bound IPv4 WAN probes and an advisory priority decision."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import ipaddress
import json
import math
import os
from pathlib import Path
import re
import secrets
import socket
import ssl
import struct
import subprocess
import tempfile
import time

WANS = ("wan-sat", "wan-wifi", "wan-cell", "wan-phone")
STATUS = Path("/run/hearth-wan/status.json")
PROBE_NAME = b"\x07example\x03com\x00"
MAX_AGE = 45
LOCAL_SEGMENTS = tuple(map(ipaddress.IPv4Network, (
    "10.42.0.0/24", "10.42.10.0/24", "10.42.20.0/24", "169.254.0.0/16",
)))


def device_name(wan):
    if wan == "wan-sat" and not Path("/sys/class/net/wan-sat").exists():
        if Path("/sys/class/net/eth0/device/driver").resolve().name == "bcmgenet":
            return "eth0"
    return wan


def association(interface):
    if interface != "wan-wifi":
        return None
    try:
        result = subprocess.check_output(
            ["/usr/sbin/iw", "dev", interface, "link"], text=True, timeout=2,
            stderr=subprocess.DEVNULL,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    match = re.match(r"Connected to ([0-9a-f:]{17}) ", result)
    return match[1] if match else None


def probe_route_ready(interface, source, gateway, target):
    try:
        command = ["/usr/sbin/ip", "-j", "-4", "route", "get", target,
                   "from", source, "oif", interface]
        route, = json.loads(subprocess.check_output(command, timeout=2, stderr=subprocess.DEVNULL))
        return route.get("dev") == interface and route.get("gateway") == gateway
    except (OSError, subprocess.SubprocessError, ValueError, AttributeError, TypeError):
        return False


def https_check(interface, source, target, hostname):
    context = ssl.create_default_context()
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as raw:
        raw.settimeout(2)
        raw.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, interface.encode() + b"\0")
        raw.bind((source, 0))
        raw.connect((target, 443))
        with context.wrap_socket(raw, server_hostname=hostname) as tls:
            tls.sendall(f"GET /generate_204 HTTP/1.1\r\nHost: {hostname}\r\nConnection: close\r\n\r\n".encode("ascii"))
            # Only the status line is needed. A redirect is never followed.
            response = bytearray()
            deadline = time.monotonic() + 2
            while b"\n" not in response and len(response) < 128:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return False
                tls.settimeout(remaining)
                chunk = tls.recv(128 - len(response))
                if not chunk:
                    break
                response.extend(chunk)
            return bool(re.match(rb"HTTP/1\.[01] 204[ \r]", response))


def https_hostname(value):
    if len(value) > 253 or not re.fullmatch(
        r"(?:[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?\.)+"
        r"[a-zA-Z](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?", value
    ):
        raise argparse.ArgumentTypeError("Use a fully qualified HTTPS hostname")
    return value


def lease(interface):
    if not (Path("/sys/class/net") / interface).exists():
        return "absent", None
    try:
        command = ["/usr/bin/networkctl", "--json=short", "status", interface]
        data = json.loads(subprocess.check_output(command, timeout=2, stderr=subprocess.DEVNULL))
        if data["CarrierState"] != "carrier" or data["AdministrativeState"] != "configured":
            return "unconfigured", None
        lease_address = next(item
                       for item in data["Addresses"]
                       if item["Family"] == socket.AF_INET and item["ConfigSource"] == "DHCPv4")
        address = str(ipaddress.IPv4Address(bytes(lease_address["Address"])))
        subnet = ipaddress.IPv4Network((address, lease_address["PrefixLength"]), strict=False)
        if any(subnet.overlaps(segment) for segment in LOCAL_SEGMENTS):
            return "unconfigured", None
        gateway = next(str(ipaddress.IPv4Address(bytes(item["Gateway"])))
                       for item in data["Routes"]
                       if item["Family"] == socket.AF_INET and item["DestinationPrefixLength"] == 0
                       and item["Table"] == 254 and item.get("Gateway"))
        dns = next(str(ipaddress.IPv4Address(bytes(item["Address"])))
                   for item in data["DNS"] if item["Family"] == socket.AF_INET)
        dns_address = ipaddress.IPv4Address(dns)
        if (ipaddress.IPv4Address(gateway) not in subnet or dns_address.is_loopback
                or dns_address.is_multicast or dns_address.is_unspecified
                or any(dns_address in segment for segment in LOCAL_SEGMENTS)):
            return "unconfigured", None
        return "unknown", (data["Index"], address, gateway, dns, subnet.prefixlen)
    except (OSError, ValueError, TypeError, KeyError, StopIteration, subprocess.SubprocessError):
        return "unconfigured", None


def dns_ok(interface, source, server):
    query_id = secrets.randbits(16)
    question = PROBE_NAME + struct.pack("!HH", 1, 1)
    request = struct.pack("!6H", query_id, 0x0100, 1, 0, 0, 0) + question
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.settimeout(1.5)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, interface.encode() + b"\0")
        sock.bind((source, 0))
        sock.connect((server, 53))
        sock.send(request)
        reply = sock.recv(4096)
    if len(reply) < 12:
        return False
    response_id, flags, questions, answers, _, _ = struct.unpack("!6H", reply[:12])
    return (response_id == query_id and flags & 0xFA0F == 0x8000 and questions == 1
            and answers > 0 and reply[12:12 + len(question)] == question
            and len(reply) >= 12 + len(question) + 11)


def ping(interface, target):
    # iputils -I with a device name binds the sockets to that device.
    result = subprocess.run(
        ["/usr/bin/ping", "-4", "-n", "-I", interface, "-c", "2", "-W", "1", "-w", "3", target],
        capture_output=True, text=True, timeout=4, env={**os.environ, "LC_ALL": "C"},
    )
    loss = re.search(r"(\d+(?:\.\d+)?)% packet loss", result.stdout)
    rtt = re.search(r"= [\d.]+/([\d.]+)/[\d.]+/[\d.]+ ms", result.stdout)
    return (float(rtt[1]) / 1000 if rtt else None, float(loss[1]) / 100 if loss else None)


def lease_identity(details, bssid):
    return hashlib.sha256(repr((details, bssid)).encode()).hexdigest()


def observe(interface, target, previous, https_host=None):
    interface = device_name(interface)
    state, details = lease(interface)
    result = {"state": state, "rtt_seconds": None, "packet_loss_ratio": None}
    if details is None:
        return result
    if https_host and not probe_route_ready(interface, details[1], details[2], target):
        return result
    bssid = association(interface)
    identity = lease_identity(details, bssid)
    if previous.get("lease") != identity:
        previous = {}
    try:
        rtt, loss = ping(interface, target)
    except (OSError, subprocess.SubprocessError):
        rtt, loss = None, None
    try:
        resolved = dns_ok(interface, details[1], details[3])
    except OSError:
        resolved = False
    verified = None
    if https_host:
        try:
            verified = https_check(interface, details[1], target, https_host)
        except OSError:
            verified = False
    # Hotplug, roaming and lease changes invalidate in-flight evidence.
    if lease(interface)[1] != details or association(interface) != bssid:
        return result
    healthy = resolved and (verified if https_host else loss is not None and loss < 1)
    streak = previous.get("streak", 0)
    if healthy:
        count = min(2, max(0, streak) + 1)
    else:
        count = max(-3, min(0, streak) - 1)
    state = previous.get("state", "unknown")
    if count >= 2:
        state = "online"
    if count <= -3:
        state = "offline"
    return dict(result, state=state, rtt_seconds=rtt, packet_loss_ratio=loss,
                lease=identity, streak=count, verified_https=verified)


def checked_snapshot(path, now):
    try:
        snapshot = json.loads(path.read_text())
        if snapshot["version"] != 1 or not 0 <= now - snapshot["sampled_at"] <= MAX_AGE:
            return None
        if set(snapshot["wans"]) != set(WANS):
            return None
        for entry in snapshot["wans"].values():
            if entry["state"] not in ("absent", "unconfigured", "unknown", "online", "offline"):
                return None
            for key, upper in (("rtt_seconds", 4), ("packet_loss_ratio", 1)):
                measurement = entry[key]
                if measurement is not None and (type(measurement) not in (int, float)
                                                or not math.isfinite(measurement)
                                                or not 0 <= measurement <= upper):
                    return None
        active = next((name for name in WANS if snapshot["wans"][name]["state"] == "online"), None)
        return snapshot if snapshot["active"] == active else None
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return None


def recent(path, now):
    snapshot = checked_snapshot(path, now)
    if snapshot is None:
        return {}
    return {name: entry for name, entry in snapshot["wans"].items()
            if type(entry.get("streak")) is int and -3 <= entry["streak"] <= 3
            and entry["state"] in ("unknown", "online", "offline")}


def sample(path, target, https_host=None):
    now = time.time()
    old = recent(path, now)
    with ThreadPoolExecutor(max_workers=len(WANS)) as pool:
        rows = pool.map(lambda name: observe(name, target, old.get(name, {}), https_host), WANS)
        wans = dict(zip(WANS, rows))
    active = next((name for name, row in wans.items() if row["state"] == "online"), None)
    return {"version": 1, "sampled_at": now, "active": active, "wans": wans}


def publish(path, snapshot):
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as output:
        temp = Path(output.name)
        try:
            os.fchmod(output.fileno(), 0o644)
            json.dump(snapshot, output)
            output.close()
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", type=ipaddress.IPv4Address)
    parser.add_argument("--https-host", type=https_hostname)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--publish", action="store_true", help="write the runtime snapshot")
    mode.add_argument("--plan", action="store_true", help="inspect link readiness without probing")
    mode.add_argument("--check", action="store_true", help="validate the current runtime snapshot")
    args = parser.parse_args()
    if args.plan:
        print(json.dumps({"wans": {name: lease(device_name(name))[0] for name in WANS}, "activation": False}, indent=2))
        return
    if args.check:
        snapshot = checked_snapshot(STATUS, time.time())
        if snapshot is None:
            parser.exit(1, "WAN snapshot missing, stale or invalid\n")
        print(json.dumps(snapshot, indent=2))
        return
    if args.target is None or not args.target.is_global or args.target.is_multicast:
        parser.error("target must be a public unicast IPv4 address")
    result = sample(STATUS, str(args.target), args.https_host)
    if args.publish:
        publish(STATUS, result)
    else:
        print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
