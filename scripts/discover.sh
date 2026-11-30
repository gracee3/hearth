#!/usr/bin/env bash
set -eu
export PATH="/usr/sbin:/sbin:$PATH"
echo "Hearth hardware discovery"
printf 'Kernel: '; uname -r
printf 'Architecture: '; uname -m
if [[ -r /proc/device-tree/model ]]; then printf 'Model: '; tr -d '\000' </proc/device-tree/model; echo; fi
grep -E '^(PRETTY_NAME|VERSION_CODENAME)=' /etc/os-release || true
free -m
echo "Block devices (no serial numbers or mount paths)"
lsblk -o NAME,SIZE,TYPE,FSTYPE
echo "USB IDs (no serial numbers)"
for dev in /sys/bus/usb/devices/*; do
  [[ -r "$dev/idVendor" && -r "$dev/idProduct" ]] || continue
  printf '%s %s:%s\n' "${dev##*/}" "$(cat "$dev/idVendor")" "$(cat "$dev/idProduct")"
done
echo "Network interfaces (no addresses, SSIDs or routes)"
for dev in /sys/class/net/*; do
  name=${dev##*/}
  [[ "$name" != lo ]] || continue
  # Predictable names can encode a MAC address.
  [[ "$name" != enx* && "$name" != wlx* ]] || name=redacted-interface
  driver=unknown
  if [[ -L "$dev/device/driver" ]]; then driver=$(basename "$(readlink "$dev/device/driver")"); fi
  printf '%s driver=%s state=%s\n' "$name" "$driver" "$(cat "$dev/operstate")"
done
if command -v iw >/dev/null; then
  echo "Wireless PHY capabilities"
  iw list | awk '/^Wiphy / {print} /Supported interface modes:/ {show=1; print; next} show && /^[[:space:]]*\*/ {print; next} {show=0}'
else echo "iw not installed; wireless capabilities unavailable"; fi
if command -v vcgencmd >/dev/null; then
  if throttled=$(vcgencmd get_throttled 2>/dev/null); then
    printf '%s\n' "$throttled"
  elif command -v sudo >/dev/null && throttled=$(sudo -n vcgencmd get_throttled 2>/dev/null); then
    printf '%s\n' "$throttled"
  else echo "Throttling flags unavailable with current permissions."; fi
fi
echo "Network service state"
for svc in NetworkManager systemd-networkd dhcpcd hostapd dnsmasq; do
  printf '%s: ' "$svc"; systemctl is-active "$svc" || true
done
echo "Review output before publishing."
