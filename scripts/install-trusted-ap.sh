#!/usr/bin/env bash
# First migration of the existing standalone USB LAN to a shared AP bridge.
# Stage this checkout on the Pi and invoke as root. No package downloads.
set -euo pipefail
export PATH="/usr/sbin:/sbin:$PATH"
[[ $(id -u) == 0 ]] || { echo "Run on the Pi as root." >&2; exit 1; }
root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
ip -4 address show dev lan-usb | grep -q '10.42.0.1/24'
[[ $(basename "$(readlink -f /sys/class/net/wlan0/device/driver)") == brcmfmac ]]
[[ ! -e /etc/systemd/network/05-hearth-lan.netdev ]]
mac=$(cat /sys/class/net/lan-usb/address)
[[ $mac =~ ^([[:xdigit:]]{2}:){5}[[:xdigit:]]{2}$ ]]
backup=/root/hearth-trusted-ap-backup-$(date +%Y%m%d-%H%M%S)
install -d -m 700 "$backup"
cp -a /etc/systemd/network/10-hearth-usb-lan.network "$backup/usb.network"
cp -a /etc/hearth/dnsmasq-lan.conf "$backup/dnsmasq.conf"
cp -a /etc/nftables.conf "$backup/nftables.conf"
dnsmasq --test --conf-file="$root/config/dnsmasq/hearth-trusted-lan.conf"
nft -c -f "$root/config/nftables/hearth-trusted-router.nft"
if [[ ! -e /etc/hearth/trusted-wifi-password ]]; then
    (umask 077; python3 -c 'import secrets; alphabet="ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789"; print("".join(secrets.choice(alphabet) for _ in range(16)))' >/etc/hearth/trusted-wifi-password)
fi
chown root:root /etc/hearth/trusted-wifi-password
chmod 600 /etc/hearth/trusted-wifi-password
install -d -m 755 /etc/hostapd
python3 - "$root/config/hostapd/hearth.conf.example" <<'PYTHON'
from pathlib import Path
import hashlib, os, sys
password = Path('/etc/hearth/trusted-wifi-password').read_text().strip()
psk = hashlib.pbkdf2_hmac('sha1', password.encode(), b'Hearth', 4096, 32).hex()
content = Path(sys.argv[1]).read_text().replace('WPA_PSK_HEX', psk)
fd = os.open('/etc/hostapd/hearth.conf', os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
with os.fdopen(fd, 'w') as stream:
    stream.write(content)
PYTHON
chmod 600 /etc/hostapd/hearth.conf
install -m 644 "$root/config/systemd/hearth-ap.service" /etc/systemd/system/
systemctl daemon-reload
systemd-analyze verify /etc/systemd/system/hearth-ap.service
cat >"$backup/rollback.sh" <<'ROLLBACK'
#!/bin/bash
set -eu
backup=$(dirname "$0")
[[ -e "$backup/pending" ]] || exit 0
systemctl disable --now hearth-ap.service || true
systemctl stop dnsmasq
cp -a "$backup/usb.network" /etc/systemd/network/10-hearth-usb-lan.network
cp -a "$backup/dnsmasq.conf" /etc/hearth/dnsmasq-lan.conf
cp -a "$backup/nftables.conf" /etc/nftables.conf
rm -f /etc/systemd/network/05-hearth-lan.netdev /etc/systemd/network/05-hearth-lan.network /etc/systemd/network/15-hearth-onboard-ap.network
networkctl reload
ip link set wlan0 nomaster 2>/dev/null || true
ip link set lan-usb nomaster 2>/dev/null || true
ip link delete br-lan type bridge 2>/dev/null || true
networkctl reconfigure lan-usb
nft -f /etc/nftables.conf
systemctl start dnsmasq
rm -f "$backup/pending"
logger -t hearth 'Trusted AP migration rolled back to standalone wired LAN'
ROLLBACK
chmod 700 "$backup/rollback.sh"
printf 'root=%q\nbackup=%q\nmac=%q\n' "$root" "$backup" "$mac" >"$backup/activate.sh"
cat >>"$backup/activate.sh" <<'ACTIVATE'
set -euo pipefail
trap '/bin/bash "$backup/rollback.sh"' ERR
sed "/^Kind=bridge$/a MACAddress=$mac" "$root/config/networkd/05-hearth-lan.netdev" >/etc/systemd/network/05-hearth-lan.netdev
install -m 644 "$root/config/networkd/05-hearth-lan.network" /etc/systemd/network/
install -m 644 "$root/config/networkd/15-hearth-onboard-ap.network" /etc/systemd/network/
install -m 644 "$root/config/networkd/10-hearth-usb-bridge.network" /etc/systemd/network/10-hearth-usb-lan.network
install -m 644 "$root/config/dnsmasq/hearth-trusted-lan.conf" /etc/hearth/dnsmasq-lan.conf
install -m 644 "$root/config/nftables/hearth-trusted-router.nft" /etc/nftables.conf
# Permit both interfaces only during the address handoff, before USB enslaving.
# Neither is a WAN interface; the final persisted rules trust only the bridge.
nft -f /etc/nftables.conf
nft insert rule inet hearth input iifname '"lan-usb"' accept
networkctl reload
for attempt in $(seq 1 30); do
    if ip -4 address show dev br-lan 2>/dev/null | grep -q '10.42.0.1/24'; then break; fi
    sleep 1
done
ip -4 address show dev br-lan | grep -q '10.42.0.1/24'
networkctl reconfigure lan-usb
ip -4 address flush dev lan-usb
networkctl reconfigure wlan0
systemctl restart dnsmasq
systemctl enable --now hearth-ap
nft -f /etc/nftables.conf
ACTIVATE
chmod 700 "$backup/activate.sh"
touch "$backup/pending"
systemd-run --unit=hearth-trusted-ap-rollback --on-active=5m /bin/bash "$backup/rollback.sh"
printf '%s\n' "$backup" >/root/hearth-trusted-ap-current-backup
systemd-run --unit=hearth-trusted-ap-activate /bin/bash "$backup/activate.sh"
echo "Bridge/AP migration started with a five-minute rollback. SSID: Hearth. Password not printed."
