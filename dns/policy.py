"""Render a reviewed household policy to AdGuard Home custom DNS rules."""
import argparse
from ipaddress import IPv4Address, IPv4Network
import json
from pathlib import Path
import re

LAN = IPv4Network("10.42.0.0/24")
LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")


def hostname(value):
    if not isinstance(value, str):
        raise ValueError("DNS names must be strings")
    name = value.lower().removesuffix(".")
    labels = name.split(".")
    if len(name) > 253 or len(labels) < 2 or not all(LABEL.fullmatch(x) for x in labels):
        raise ValueError(f"Invalid DNS name: {value!r}")
    return name


def client_address(value):
    address = IPv4Address(value)
    if address not in LAN or address in {LAN.network_address, LAN.broadcast_address}:
        raise ValueError(f"Address must belong to a host on {LAN}")
    return str(address)


def rules(policy):
    if not isinstance(policy, dict) or type(policy.get("version")) is not int or policy["version"] != 1:
        raise ValueError("Expected policy version 1")
    if policy.keys() - {"version", "local_names", "exceptions", "blocked_domains", "client_blocks"}:
        raise ValueError("Unexpected policy field")
    local = policy.get("local_names", {})
    exceptions = policy.get("exceptions", {})
    blocked = policy.get("blocked_domains", [])
    client_blocks = policy.get("client_blocks", {})
    if not isinstance(local, dict) or not isinstance(exceptions, dict) or not isinstance(blocked, list):
        raise ValueError("Expected local_names and exceptions objects and a blocked_domains list")
    if not isinstance(client_blocks, dict):
        raise ValueError("Expected client_blocks to map household IPs to domain lists")
    result = [f"||{hostname(domain)}^" for domain in blocked]
    for address, domains in client_blocks.items():
        client = client_address(address)
        if client == "10.42.0.1" or not isinstance(domains, list):
            raise ValueError("Expected a block list for a household client IP")
        result.extend(f"||{hostname(domain)}^$client={client}" for domain in domains)
    result.append("|hearth.home.arpa|$dnsrewrite=10.42.0.1")
    seen = {"hearth.home.arpa"}
    for key, address in local.items():
        domain = hostname(key)
        if not domain.endswith(".home.arpa") or domain in seen:
            raise ValueError("Custom local names must be unique and under home.arpa")
        seen.add(domain)
        result.append(f"|{domain}|$dnsrewrite={client_address(address)}")
    for address, domains in exceptions.items():
        client = client_address(address)
        if client == "10.42.0.1" or not isinstance(domains, list):
            raise ValueError("Expected a list of exceptions for a household client IP")
        result.extend(f"@@||{hostname(domain)}^$client={client},important" for domain in domains)
    return sorted(set(result))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("policy", type=Path)
    args = parser.parse_args()
    try:
        print("\n".join(rules(json.loads(args.policy.read_text()))))
    except (ValueError, OSError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
