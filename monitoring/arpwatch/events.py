"""Summarize recent trusted arpwatch reports without printing addresses."""
import json
import re
import subprocess


KINDS = {
    "new station": "new_station",
    "changed ethernet address": "changed_address",
    "flip flop": "address_flip_flop",
    "ethernet mismatch": "ethernet_mismatch",
    "ethernet broadcast": "ethernet_broadcast",
    "bogon": "bogon",
}
LINES = 256
WINDOW_MINUTES = 15


def summarize(lines):
    counts = dict.fromkeys(KINDS.values(), 0)
    for line in lines[-LINES:]:
        match = re.match(r"^Subject: ([a-z ]+) \(", line)
        if match and match[1] in KINDS:
            counts[KINDS[match[1]]] += 1
    return counts


def main():
    try:
        result = subprocess.run(
            ["/usr/bin/journalctl", "-q", "--no-pager", "-o", "cat",
             "-u", "hearth-arpwatch.service", "--since", f"{WINDOW_MINUTES} min ago",
             "-n", str(LINES)],
            text=True, encoding="utf-8", errors="replace", capture_output=True,
            check=True, timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        print(json.dumps({"available": False}))
        return 1
    lines = result.stdout.splitlines()
    print(json.dumps({
        "available": True, "window_minutes": WINDOW_MINUTES,
        "possibly_truncated": len(lines) >= LINES, "events": summarize(lines),
    }))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
