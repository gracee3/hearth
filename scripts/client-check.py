#!/usr/bin/env python3
"""Bounded Linux client checks for a Hearth field test."""

import argparse
import shutil
import subprocess
import sys
from urllib.parse import urlsplit


GATEWAY = "10.42.0.1"
LOCAL_NAME = "hearth.home.arpa"


def run(label, command, timeout=8, expected=None):
    print(f"\n[{label}]", flush=True)
    if shutil.which(command[0]) is None:
        print(f"SKIP: {command[0]} unavailable")
        return None
    try:
        result = subprocess.run(
            command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, text=True, errors="replace",
            timeout=timeout, check=False,
        )
    except subprocess.TimeoutExpired:
        print("FAIL: timed out")
        return False
    print(result.stdout.strip()[:3200])
    if result.returncode:
        print(f"FAIL: exit {result.returncode}")
        return False
    if expected is not None and result.stdout.strip() != expected:
        print(f"FAIL: expected {expected}")
        return False
    print("OK")
    return True


def curl_options():
    # Ignore user curl configuration and environment proxies for the direct test.
    return ["curl", "-q", "--noproxy", "*", "--connect-timeout", "4",
            "--max-time", "7", "--silent", "--show-error"]


def https_probe(label, url, family=None):
    command = curl_options()
    if family:
        command.append(family)
    result = run(label, command + [
        "--fail", "--output", "/dev/null", "--write-out",
        "HTTP %{http_code} peer=%{remote_ip} connect=%{time_connect}s "
        "TLS=%{time_appconnect}s total=%{time_total}s\n", url,
    ])
    if result is False:
        target = urlsplit(url)
        host = target.hostname
        port = target.port or 443
        address = f"[{host}]" if ":" in host else host
        run("TLS evidence (verification required)", [
            "openssl", "s_client", *([family] if family else []),
            "-connect", f"{address}:{port}", "-servername", host,
            "-verify_hostname", host, "-verify_return_error", "-brief",
        ])
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--local-only", action="store_true",
                        help="skip all public probes")
    parser.add_argument("--https-url", action="append", default=[],
                        help="test an exact failing public HTTPS URL (no credentials, query or fragment)")
    args = parser.parse_args()
    for url in args.https_url:
        try:
            target = urlsplit(url)
            valid = (target.scheme == "https" and target.hostname
                     and target.username is None and not target.query
                     and not target.fragment and not any(c.isspace() for c in url))
            target.port  # Validate port syntax before any probes.
        except ValueError:
            valid = False
        if not valid:
            parser.error("--https-url requires a public HTTPS URL without credentials, query or fragment")

    run("Interface addresses", ["ip", "-br", "address"])
    run("IPv4 route to Hearth", ["ip", "-4", "route", "get", GATEWAY])
    run("Public IPv4 route", ["ip", "-4", "route", "get", "1.1.1.1"])
    run("Public IPv6 route (optional)", ["ip", "-6", "route", "get", "2606:4700:4700::1111"])
    run("Link DNS", ["resolvectl", "dns"])
    run("WARP state (optional)", ["warp-cli", "status"])
    run("Gateway ICMP", ["ping", "-n", "-c", "3", "-W", "1", GATEWAY])
    local = run("Local name through system resolver", ["getent", "ahostsv4", LOCAL_NAME])
    failures = []
    if local is not True:
        failures.append("Local name through system resolver")
    for transport in ("+notcp", "+tcp"):
        label = f"Hearth DNS {transport}"
        if run(label, [
            "dig", "@"+GATEWAY, LOCAL_NAME, "A", transport,
            "+time=2", "+tries=1", "+short",
        ], expected=GATEWAY) is False:
            failures.append(label)
    if args.local_only:
        return int(bool(failures))

    # A captive network may return a redirect or a login page. Never follow it.
    if run("Captive HTTP", curl_options() + [
        "--output", "/dev/null", "--write-out", "HTTP %{http_code}\n",
        "http://connectivitycheck.gstatic.com/generate_204",
    ], expected="HTTP 204") is not True:
        failures.append("Captive HTTP")
    probes = [
        ("Public HTTPS IPv4", "https://www.cloudflare.com/cdn-cgi/trace", "-4"),
        ("Public HTTPS IPv6 (optional)", "https://www.cloudflare.com/cdn-cgi/trace", "-6"),
        ("Debian archive HTTPS", "https://deb.debian.org/debian/", None),
        ("Ubuntu archive HTTPS", "https://archive.ubuntu.com/ubuntu/", None),
        ("npm registry HTTPS", "https://registry.npmjs.org/@openai%2fcodex", None),
        ("GitHub HTTPS", "https://github.com/", None),
        ("ChatGPT HTTPS", "https://chatgpt.com/", None),
    ]
    probes.extend(("Custom HTTPS", url, None) for url in args.https_url)
    for label, url, family in probes:
        if https_probe(label, url, family) is not True and family != "-6":
            failures.append(label)
    print("\nRequired probe failures: " + (", ".join(failures) or "none"))
    return int(bool(failures))


if __name__ == "__main__":
    sys.exit(main())
