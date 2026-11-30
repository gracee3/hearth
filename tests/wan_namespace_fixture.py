"""Run as root in a disposable network namespace: sudo unshare --net python3 -m tests.wan_namespace_fixture."""
from ipaddress import IPv4Address
import json
from pathlib import Path
import select
import socket
import struct
import subprocess
import time

from wan.reconcile import compile_plan


def run(*command, data=None):
    return subprocess.run(command, input=data, text=True, capture_output=True, check=True).stdout


def ip(*args, data=None):
    return run("/usr/sbin/ip", *args, data=data)


def nft(batch):
    if batch:
        run("/usr/sbin/nft", "-f", "-", data=batch)


def mac(interface):
    return json.loads(ip("-j", "link", "show", "dev", interface))[0]["address"]


def setup_link(interface, address):
    peer = interface + "p"
    ip("link", "add", interface, "type", "veth", "peer", "name", peer)
    ip("addr", "add", address, "dev", interface)
    for name in (interface, peer):
        ip("link", "set", name, "up")


def checksum(data):
    result = sum(struct.unpack(f"!{len(data) // 2}H", data))
    while result >> 16:
        result = (result & 0xffff) + (result >> 16)
    return result ^ 0xffff


def send(sender, frame, destination, port, payload):
    udp = struct.pack("!4H", port, 7777, 8 + len(payload), 0) + payload
    header = struct.pack("!BBHHHBBH4s4s", 0x45, 0, 20 + len(udp), 0, 0, 64, 17, 0,
                         IPv4Address("10.42.0.2").packed, IPv4Address(destination).packed)
    header = header[:10] + struct.pack("!H", checksum(header)) + header[12:]
    sender.send(frame + header + udp)


def receivers(sockets, payload):
    end = time.monotonic() + 0.3
    seen = set()
    while time.monotonic() < end:
        ready, _, _ = select.select(sockets, [], [], max(0, end - time.monotonic()))
        for client in ready:
            data = client.recv(2048)
            if data.endswith(payload):
                seen.add((client.getsockname()[0], socket.inet_ntoa(data[26:30])))
    return seen


def plan_for(wan, age=0):
    now = time.time()
    leases = {"wan-sat": {"address": "192.0.2.2/24", "gateway": "192.0.2.1", "lease": "sat"},
              "wan-wifi": {"address": "192.0.2.3/24", "gateway": "192.0.2.1", "lease": "wifi"}}
    decision = {"version": 1, "evaluated_at": now - age, "selected": wan,
                "selected_lease": leases[wan]["lease"], "wans": {wan: {"eligible": True}}}
    return compile_plan(decision, leases, now)


def main():
    if Path("/proc/1/ns/net").stat().st_ino == Path("/proc/self/ns/net").stat().st_ino:
        raise SystemExit("Refusing to run outside a disposable network namespace")
    if {row["ifname"] for row in json.loads(ip("-j", "link", "show"))} != {"lo"}:
        raise SystemExit("Refusing a network namespace with pre-existing interfaces")
    Path("/proc/sys/net/ipv4/ip_forward").write_text("1\n")
    for interface, address in (("br-lan", "10.42.0.1/24"), ("eth0", "192.0.2.2/24"),
                               ("wan-wifi", "192.0.2.3/24")):
        setup_link(interface, address)
    for interface in ("eth0", "wan-wifi"):
        ip("neigh", "replace", "192.0.2.1", "lladdr", mac(interface + "p"),
           "nud", "permanent", "dev", interface)
    alfa, starlink = plan_for("wan-wifi"), plan_for("wan-sat")
    nft(alfa["guard_install"])
    ip("-4", "-batch", "-", data="\n".join(alfa["route_install"]) + "\n")
    # Main deliberately points at the opposite WAN. Block must not fall through.
    ip("route", "add", "default", "via", "192.0.2.1", "dev", "eth0")
    with (socket.socket(socket.AF_PACKET, socket.SOCK_RAW, socket.htons(0x0800)) as sender,
          socket.socket(socket.AF_PACKET, socket.SOCK_RAW, socket.htons(0x0800)) as sat,
          socket.socket(socket.AF_PACKET, socket.SOCK_RAW, socket.htons(0x0800)) as wifi,
          socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as management):
        for client, interface in ((sender, "br-lanp"), (sat, "eth0p"), (wifi, "wan-wifip")):
            client.bind((interface, 0))
        management.bind(("10.42.0.1", 7777))
        management.settimeout(1)
        frame = bytes.fromhex(mac("br-lan").replace(":", "") + mac("br-lanp").replace(":", "") + "0800")
        send(sender, frame, "10.42.0.1", 50000, b"local-management")
        assert management.recv(100) == b"local-management"
        send(sender, frame, "203.0.113.7", 50001, b"blocked-before-activation")
        assert receivers([sat, wifi], b"blocked-before-activation") == set()
        nft(alfa["guard_release"])
        send(sender, frame, "203.0.113.7", 50002, b"alfa-selected")
        assert receivers([sat, wifi], b"alfa-selected") == {("wan-wifip", "192.0.2.3")}
        nft(alfa["guard_block"])
        nft(starlink["guard_release"])
        send(sender, frame, "203.0.113.7", 50002, b"old-flow-blocked")
        assert receivers([sat, wifi], b"old-flow-blocked") == set()
        send(sender, frame, "203.0.113.7", 50003, b"starlink-selected")
        assert receivers([sat, wifi], b"starlink-selected") == {("eth0p", "192.0.2.2")}
        nft(starlink["guard_block"])
        nft(plan_for("wan-sat", age=44)["guard_release"])
        send(sender, frame, "203.0.113.7", 50005, b"before-expiry")
        assert receivers([sat, wifi], b"before-expiry") == {("eth0p", "192.0.2.2")}
        time.sleep(1.1)
        send(sender, frame, "203.0.113.7", 50006, b"after-expiry")
        assert receivers([sat, wifi], b"after-expiry") == set()
        nft(starlink["guard_block"])
        nft(starlink["guard_release"])
        ip("route", "del", "default", "via", "192.0.2.1", "dev", "eth0", "metric", "100", "table", "10430")
        send(sender, frame, "203.0.113.7", 50004, b"failed-route-no-fallback")
        assert receivers([sat, wifi], b"failed-route-no-fallback") == set()
    nft(starlink["guard_block"])
    ip("-4", "-batch", "-", data="\n".join(starlink["route_remove"]) + "\n")
    nft(starlink["guard_remove"])
    assert "10430" not in ip("-4", "rule", "show")
    assert "dev eth0" in ip("-4", "route", "show", "default")
    print("Namespace forwarding, strict pin, old-flow block, lease expiry, unreachable fallback, local access and rollback passed")


if __name__ == "__main__":
    main()
