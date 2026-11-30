#!/usr/bin/env bash
set -eu
export PATH="/usr/sbin:/sbin:$PATH"
fail=0
check() { local name=$1; shift; if "$@" >/dev/null 2>&1; then printf 'PASS %s\n' "$name"; else printf 'FAIL %s\n' "$name"; fail=1; fi; }
echo "Hearth preflight"
check "ARM64 kernel" test "$(uname -m)" = aarch64
check "ARM64 userspace" test "$(dpkg --print-architecture 2>/dev/null || true)" = arm64
check "Debian-based OS" test -f /etc/debian_version
check "systemd PID 1" test "$(cat /proc/1/comm)" = systemd
check "APT available" command -v apt-get
check "Noninteractive sudo" sudo -n true
check "Debian repository DNS" timeout 10 getent hosts deb.debian.org
check "Network tooling" command -v ip
echo "DNS check does not establish repository HTTP reachability."
exit "$fail"
