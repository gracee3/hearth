#!/usr/bin/env bash
# Run as root on the existing Pi from a staged checkout. No downloads.
set -euo pipefail
export PATH="/usr/sbin:/sbin:$PATH"
[[ $(id -u) == 0 ]] || { echo "Run on the Pi as root." >&2; exit 1; }
root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
lan=lan-usb
if ip -4 address show dev br-lan 2>/dev/null | grep -q '10.42.0.1/24'; then lan=br-lan; fi
ip -4 address show dev "$lan" | grep -q '10.42.0.1/24'
for tool in python3 openssl nft dnsmasq wpa_supplicant ethtool; do command -v "$tool" >/dev/null; done
interface=wan-wifi
[[ -d /sys/class/net/$interface ]] || interface=wlan1
[[ $(basename "$(readlink -f /sys/class/net/$interface/device/driver)") == mt7921u ]]
permanent=$(ethtool -P "$interface" | awk '{print $3}')
[[ $permanent =~ ^([[:xdigit:]]{2}:){5}[[:xdigit:]]{2}$ && $permanent != 00:00:00:00:00:00 ]]
backup=/root/hearth-portal-backup-$(date +%Y%m%d-%H%M%S)
install -d -m 700 "$backup"
cp -a /etc/nftables.conf "$backup/nftables.conf"
cp -a /etc/hearth/dnsmasq-lan.conf "$backup/dnsmasq-lan.conf"
sysctl -n net.ipv4.ip_forward >"$backup/ip_forward"
[[ ! -e /etc/sysctl.d/70-hearth-router.conf ]] || cp -a /etc/sysctl.d/70-hearth-router.conf "$backup/router.conf"
cat >"$backup/rollback.sh" <<'ROLLBACK'
#!/bin/bash
set -eu
backup=$(dirname "$0")
[[ -e "$backup/pending" ]] || exit 0
systemctl stop hearth-portal hearth-wifi hearth-wpa
cp -a "$backup/nftables.conf" /etc/nftables.conf
cp -a "$backup/dnsmasq-lan.conf" /etc/hearth/dnsmasq-lan.conf
nft -f /etc/nftables.conf
rm -f /etc/sysctl.d/70-hearth-router.conf
if [[ -e "$backup/router.conf" ]]; then cp -a "$backup/router.conf" /etc/sysctl.d/70-hearth-router.conf; fi
sysctl -w "net.ipv4.ip_forward=$(cat "$backup/ip_forward")"
systemctl restart dnsmasq
rm -f "$backup/pending"
logger -t hearth 'Dashboard routing rolled back; trusted LAN preserved'
ROLLBACK
chmod 700 "$backup/rollback.sh"
touch "$backup/pending"
systemd-run --unit=hearth-portal-rollback --on-active=5m /bin/bash "$backup/rollback.sh"
trap '/bin/bash "$backup/rollback.sh"' ERR
for account in hearth-web hearth-wifi; do
    getent group "$account" >/dev/null || groupadd --system "$account"
    id "$account" >/dev/null 2>&1 || useradd --system --gid "$account" --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin "$account"
done
install -d -m 755 /usr/local/lib/hearth /usr/local/share/hearth/portal
install -m 644 "$root/portal/wifi.py" "$root/portal/server.py" /usr/local/lib/hearth/
install -m 644 "$root/portal/index.html" "$root/portal/style.css" "$root/portal/app.js" /usr/local/share/hearth/portal/
install -d -m 750 -o root -g hearth-web /etc/hearth/portal
if [[ ! -e /etc/hearth/portal/admin-password ]]; then
    python3 -c 'import secrets; print(secrets.token_urlsafe(18))' >/etc/hearth/portal/admin-password
fi
if [[ ! -e /etc/hearth/portal/server.key ]]; then
    openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes -days 3650 \
      -keyout /etc/hearth/portal/server.key -out /etc/hearth/portal/server.crt \
      -subj '/CN=Hearth LAN' -addext 'subjectAltName=IP:10.42.0.1,DNS:rpiiv.local,DNS:hearth.home.arpa'
fi
chown root:hearth-web /etc/hearth/portal/*
chmod 640 /etc/hearth/portal/admin-password /etc/hearth/portal/server.key
chmod 644 /etc/hearth/portal/server.crt
if [[ ! -e /etc/wpa_supplicant/wpa_supplicant-wan-wifi.conf ]]; then
    install -m 600 "$root/config/wpa/wan-wifi.conf.example" /etc/wpa_supplicant/wpa_supplicant-wan-wifi.conf
fi
sed "s/REPLACE_WITH_ADAPTER_PERMANENT_MAC/$permanent/" "$root/config/networkd/30-hearth-wifi-wan.link.example" >/etc/systemd/network/30-hearth-wifi-wan.link
install -m 644 "$root/config/networkd/30-hearth-wifi-wan.network" /etc/systemd/network/
if [[ $interface != wan-wifi ]]; then
    ip link set "$interface" down
    ip link set "$interface" name wan-wifi
fi
networkctl reload
networkctl reconfigure wan-wifi
dns_config=$root/config/dnsmasq/hearth-wifi-lan.conf
firewall_config=$root/config/nftables/hearth-wifi-router.nft
if [[ $lan == br-lan ]]; then
    dns_config=$root/config/dnsmasq/hearth-trusted-lan.conf
    firewall_config=$root/config/nftables/hearth-trusted-router.nft
fi
dnsmasq --test --conf-file="$dns_config"
nft -c -f "$firewall_config"
install -m 644 "$dns_config" /etc/hearth/dnsmasq-lan.conf
install -m 644 "$firewall_config" /etc/nftables.conf
install -m 644 "$root/config/sysctl/70-hearth-router.conf" /etc/sysctl.d/
install -m 644 "$root/config/systemd/hearth-wpa.service" "$root/config/systemd/hearth-wifi.service" "$root/config/systemd/hearth-portal.service" /etc/systemd/system/
systemctl daemon-reload
systemd-analyze verify /etc/systemd/system/hearth-wpa.service /etc/systemd/system/hearth-wifi.service /etc/systemd/system/hearth-portal.service
nft -f /etc/nftables.conf
sysctl -p /etc/sysctl.d/70-hearth-router.conf
systemctl restart dnsmasq
systemctl enable --now hearth-wpa hearth-wifi hearth-portal
printf '%s\n' "$backup" >/root/hearth-portal-current-backup
printf 'Dashboard staged at https://10.42.0.1:8443; routing rollback remains armed.\n'
printf 'Admin password is in /etc/hearth/portal/admin-password (not printed).\n'
