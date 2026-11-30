"""Verify a local AdGuard Home archive or render an isolated lab config."""
import argparse
import hashlib
from ipaddress import IPv4Address
import json
from pathlib import Path
import re

if __package__:
    from . import policy
else:
    import policy

LOCK = json.loads(Path(__file__).with_name("adguard.lock.json").read_text())
BCRYPT = re.compile(r"\$2[aby]\$(?:1[0-6])\$[./A-Za-z0-9]{53}")


def verify_archive(archive, platform):
    asset = LOCK["assets"][platform]
    with archive.open("rb") as stream:
        digest = hashlib.sha256()
        count = 0
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            count += len(chunk)
            if count > asset["bytes"]:
                raise ValueError("Archive exceeds pinned size")
            digest.update(chunk)
    if count != asset["bytes"] or digest.hexdigest() != asset["sha256"]:
        raise ValueError("Archive does not match the pinned size and SHA-256")


def render(household, password_hash, upstream, dns_port, ui_port):
    if not BCRYPT.fullmatch(password_hash):
        raise ValueError("Expected a bcrypt hash with cost 10 through 16")
    if not all(type(port) is int and 1024 <= port <= 65535 for port in (dns_port, ui_port)):
        raise ValueError("Lab listeners require unprivileged ports")
    if dns_port == ui_port:
        raise ValueError("Lab listeners need different ports")
    upstream_host, separator, upstream_port = upstream.partition(":")
    if not separator or not re.fullmatch(r"[0-9]{1,5}", upstream_port):
        raise ValueError("Supply an explicit IPv4 loopback upstream and port")
    address = IPv4Address(upstream_host)
    port = int(upstream_port)
    if (not address.is_loopback or not 1 <= port <= 65535
            or (str(address) == "127.0.0.1" and port in {dns_port, ui_port})):
        raise ValueError("Upstream must be a distinct IPv4 loopback DNS endpoint")
    return {
        "schema_version": LOCK["schema_version"],
        "log": {"verbose": False, "file": ""},
        "http": {"address": f"127.0.0.1:{ui_port}", "session_ttl": "24h"},
        "users": [{"name": "admin", "password": password_hash}],
        "auth_attempts": 5,
        "block_auth_min": 15,
        "dns": {
            "bind_hosts": ["127.0.0.1"],
            "allowed_clients": ["127.0.0.0/8"],
            "port": dns_port,
            "upstream_dns": [f"{address}:{port}"],
            "fallback_dns": [],
            "local_ptr_upstreams": [f"{address}:{port}"],
            "use_private_ptr_resolvers": False,
            "cache_enabled": True,
            "cache_size": 4194304,
            "upstream_timeout": "2s",
        },
        "tls": {"enabled": False},
        "dhcp": {"enabled": False},
        "querylog": {"enabled": False, "file_enabled": False},
        "statistics": {"enabled": True, "interval": "24h"},
        "filters": [],
        "whitelist_filters": [],
        "user_rules": policy.rules(household),
        "filtering": {
            "protection_enabled": True, "filtering_enabled": True,
            "rewrites_enabled": True, "blocking_mode": "nxdomain",
            "safebrowsing_enabled": False, "parental_enabled": False,
            "safe_search": {"enabled": False},
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subcommand = parser.add_subparsers(dest="mode", required=True)
    verify = subcommand.add_parser("verify-archive")
    verify.add_argument("platform", choices=LOCK["assets"])
    verify.add_argument("archive", type=Path)
    config = subcommand.add_parser("render")
    config.add_argument("policy", type=Path)
    config.add_argument("hash_file", type=Path)
    config.add_argument("--upstream", required=True)
    config.add_argument("--dns-port", type=int, default=1053)
    config.add_argument("--ui-port", type=int, default=13000)
    args = parser.parse_args()
    try:
        if args.mode == "verify-archive":
            verify_archive(args.archive, args.platform)
            print(f"Verified AdGuard Home {LOCK['version']} {args.platform}")
        else:
            document = render(json.loads(args.policy.read_text()), args.hash_file.read_text().strip(),
                              args.upstream, args.dns_port, args.ui_port)
            print(json.dumps(document, indent=2))  # JSON is accepted as YAML by AdGuard Home.
    except (OSError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
