"""Compile an isolated WAN routing candidate. This command never applies it."""
import argparse
from ipaddress import IPv4Address, IPv4Interface, IPv4Network
import json
from pathlib import Path
import time

from wan.health import LOCAL_SEGMENTS, MAX_AGE
from wan.policy import LINKS, TABLES, bounded, load

LAN = IPv4Network("10.42.0.0/24")
MARKS = {wan: 0x4840 + index for index, wan in enumerate(LINKS)}
BLOCK = 0x484f
TABLE = "hearth_wan_candidate"


def leases_from(document):
    if set(document) - LINKS.keys():
        raise ValueError("Unknown WAN in lease inventory")
    leases = {}
    for wan, row in document.items():
        if not isinstance(row, dict) or set(row) != {"address", "gateway", "lease"}:
            raise ValueError(f"Invalid lease inventory for {wan}")
        address, gateway = IPv4Interface(row["address"]), IPv4Address(row["gateway"])
        if (gateway not in address.network or gateway == address.ip or
                (address.network.prefixlen < 31 and
                 ({address.ip, gateway} & {address.network.network_address, address.network.broadcast_address})) or
                any(address.network.overlaps(segment) for segment in LOCAL_SEGMENTS) or
                not isinstance(row["lease"], str) or not 1 <= len(row["lease"]) <= 128):
            raise ValueError(f"Conflicting subnet, gateway or lease identity for {wan}")
        leases[wan] = address, gateway, row["lease"]
    return leases


def selected_wan(decision, leases, now):
    if decision.get("version") != 1:
        raise ValueError("Expected a version 1 WAN decision")
    wan = decision.get("selected")
    if wan is not None and (not isinstance(wan, str) or wan not in LINKS):
        raise ValueError("Unknown selected WAN")
    if wan not in leases or not bounded(decision.get("evaluated_at"), now - MAX_AGE, now):
        return None
    evidence = decision.get("wans", {})
    row = evidence.get(wan) if isinstance(evidence, dict) else None
    if not isinstance(row, dict) or row.get("eligible") is not True:
        return None
    return wan if decision.get("selected_lease") == leases[wan][2] else None


def compile_plan(decision, inventory, now):
    leases = leases_from(inventory)
    selected = selected_wan(decision, leases, now)
    routes, remove_rules = [], []
    for wan, table in TABLES.items():
        link = LINKS[wan]
        routes.append(f"route replace unreachable default metric 32767 table {table}")
        if wan in leases:
            address, gateway, _ = leases[wan]
            routes.extend((
                f"route replace {address.network} dev {link} src {address.ip} table {table}",
                f"route replace default via {gateway} dev {link} metric 100 table {table}",
            ))
        selector = f"priority {table} fwmark {MARKS[wan]:#x}/0xffffffff lookup {table}"
        routes.append(f"rule add {selector}")
        remove_rules.append(f"rule del {selector}")
    block_rule = f"priority {max(TABLES.values()) + 1} fwmark {BLOCK:#x}/0xffffffff unreachable"
    routes.append(f"rule add {block_rule}")
    remove_rules.append(f"rule del {block_rule}")
    initial = f'''
table inet {TABLE} {{
    set allowed {{ type mark . ifname; }}
    map selected {{ type ifname : mark; elements = {{ "br-lan" : 0 }}; }}
    chain classify {{
        type filter hook prerouting priority mangle; policy accept;
        iifname != "br-lan" return
        meta nfproto != ipv4 return
        ip saddr != {LAN} return
        fib daddr type local return
        ip daddr {LAN} return
        ct mark 0 ct mark set iifname map @selected
        meta mark set ct mark
        ct mark 0 meta mark set {BLOCK:#x}
    }}
    chain guard {{
        type filter hook forward priority -5; policy accept;
        iifname "br-lan" oifname "br-lan" return
        iifname "br-lan" ip saddr {LAN} meta mark . oifname @allowed return
        iifname "br-lan" drop
        oifname "br-lan" meta nfproto ipv4 ct state established,related ct mark . iifname @allowed return
        oifname "br-lan" drop
    }}
    chain nat {{
        type nat hook postrouting priority srcnat - 1; policy accept;
        iifname "br-lan" ip saddr {LAN} meta mark . oifname @allowed masquerade
    }}
}}
'''.lstrip()
    release = ""
    if selected:
        mark, link = MARKS[selected], LINKS[selected]
        release = (
            f"delete element inet {TABLE} selected {{ \"br-lan\" }}\n"
            f"add element inet {TABLE} selected {{ \"br-lan\" : {mark:#x} }}\n"
            f"add element inet {TABLE} allowed {{ {mark:#x} . \"{link}\" }}\n"
        )
    block = (
        f"flush set inet {TABLE} allowed\n"
        f"delete element inet {TABLE} selected {{ \"br-lan\" }}\n"
        f"add element inet {TABLE} selected {{ \"br-lan\" : 0 }}\n"
    )
    return {"version": 1, "apply": False, "selected": selected, "guard_install": initial,
            "route_install": routes, "guard_release": release, "guard_block": block,
            "route_remove": remove_rules + [f"route flush table {table}" for table in TABLES.values()],
            "guard_remove": f"delete table inet {TABLE}\n"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--decision", type=Path, required=True)
    parser.add_argument("--leases", type=Path, required=True)
    args = parser.parse_args()
    try:
        print(json.dumps(compile_plan(load(args.decision), load(args.leases), time.time()), indent=2))
    except (OSError, ValueError, TypeError) as error:
        parser.exit(1, f"Cannot compile WAN routing candidate: {error}\n")


if __name__ == "__main__":
    main()
