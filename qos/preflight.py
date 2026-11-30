"""Read CAKE/IFB capability and generate a static shaping proposal."""
import argparse
import json
from pathlib import Path
import platform
import subprocess

from wan.health import WANS


def kernel_support(module):
    if (Path("/sys/module") / module).is_dir():
        return "present"
    builtin = Path("/lib/modules") / platform.release() / "modules.builtin"
    if builtin.is_file() and any(name.endswith("/" + module + ".ko")
                                 for name in builtin.read_text().splitlines()):
        return "built-in"
    try:
        if subprocess.run(["/usr/sbin/modinfo", "-F", "filename", module],
                          capture_output=True, timeout=2).returncode == 0:
            return "available"
    except (OSError, subprocess.TimeoutExpired):
        pass
    return "unverified"


def proposal(interface, upload, download):
    return {
        "interface": interface,
        "interface_present": (Path("/sys/class/net") / interface).is_dir(),
        "ifb": "ifb-" + interface,
        "capabilities": {name: kernel_support(name) for name in ("sch_cake", "ifb")},
        "upload": {"bandwidth_bps": upload, "cake_options": ["besteffort", "wash", "nat", "dual-srchost"]},
        "download": {"bandwidth_bps": download, "cake_options": ["besteffort", "wash",
                                                               "nat", "dual-dsthost", "ingress"]},
        "activation": False,
    }


def positive_rate(value):
    rate = int(value)
    if not 0 < rate <= 10_000_000_000:
        raise argparse.ArgumentTypeError("rate must be between 1 and 10000000000 bits/s")
    return rate


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("interface", choices=WANS)
    parser.add_argument("--upload-bps", required=True, type=positive_rate)
    parser.add_argument("--download-bps", required=True, type=positive_rate)
    args = parser.parse_args()
    print(json.dumps(proposal(args.interface, args.upload_bps, args.download_bps), indent=2))


if __name__ == "__main__":
    main()
