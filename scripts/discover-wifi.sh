#!/usr/bin/env bash
set -euo pipefail
export PATH="/usr/sbin:/sbin:$PATH"

echo "Hearth Wi-Fi hardware discovery (read-only; no nearby-network scan)"
printf 'Kernel: '; uname -r
echo "USB vendor/product IDs (no serial numbers)"
for device in /sys/bus/usb/devices/*; do
  [[ -r "$device/idVendor" && -r "$device/idProduct" ]] || continue
  printf 'USB %s:%s\n' "$(cat "$device/idVendor")" "$(cat "$device/idProduct")"
done

command -v iw >/dev/null || { echo "FAIL: iw unavailable; cannot inspect wireless PHYs." >&2; exit 1; }
usb_radios=0
radios=0
for phy in /sys/class/ieee80211/*; do
  [[ -d "$phy" ]] || continue
  radios=$((radios + 1))
  name=${phy##*/}
  bus=unknown
  driver=unknown
  [[ ! -L "$phy/device/subsystem" ]] || bus=$(basename "$(readlink -f "$phy/device/subsystem")")
  [[ ! -L "$phy/device/driver" ]] || driver=$(basename "$(readlink -f "$phy/device/driver")")
  printf '%s bus=%s driver=%s\n' "$name" "$bus" "$driver"
  if [[ "$bus" == usb ]]; then usb_radios=$((usb_radios + 1)); fi
  # Do not print interface MACs, SSIDs, scan results, or full device paths.
  iw phy "$name" info | awk '
    /Supported interface modes:/ {show=1; print; next}
    show && /^[[:space:]]*\*/ {print; next}
    {show=0}
  '
done
printf 'Wireless radios: %s; USB wireless radios: %s\n' "$radios" "$usb_radios"
if [[ "$usb_radios" == 0 ]]; then
  echo "NOT DETECTED: no USB Wi-Fi radio. Check adapter model, cable/port, power, and driver binding."
  echo "A USB ID above without a wireless PHY can indicate a driver/firmware problem."
  exit 2
fi
echo "USB Wi-Fi radio detected. Match its USB ID/driver to the physical Alfa before configuring it."
echo "Detection does not establish scanning, association, DHCP, internet access, or AP operation."
