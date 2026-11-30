# Verified Pi baseline

Observed over SSH on 2026-11-30, including two successful reboots during the network migration and cleanup. This describes the existing Pi; it is not an automated installation recipe.

This is the snapshot immediately after headless cleanup. The subsequent [trusted USB LAN configuration](USB_LAN.md) supersedes the management/service state below and records detection of both new USB adapters.

For the current OS/package versions and post-upgrade verification, see [the maintenance record](MAINTENANCE.md). This historical cleanup snapshot intentionally retains its original kernel and measurements.

## Hardware and OS

| Item | Observed state |
| --- | --- |
| Board | Raspberry Pi 4 Model B Rev 1.5, 4 GB RAM |
| Storage | 32 GB microSD; FAT boot partition and ext4 root |
| OS | Raspberry Pi packages on Debian 13 (trixie), ARM64 |
| Kernel | `6.12.75+rpt-rpi-v8` |
| Current hostname | `rpiiv`; `hearth` remains the planned appliance hostname |
| Installed packages | 814 after cleanup |
| Memory after final reboot | Approximately 193 MiB used; no swap in use |
| Root filesystem | Approximately 6.0 GiB used, 22 GiB available |
| Package cache retained | Approximately 1.1 GiB for possible offline reuse |
| Onboard Wi-Fi | `wlan0`, `brcmfmac`; managed and AP modes advertised |
| Alfa USB Wi-Fi | Absent during this baseline snapshot; subsequently detected as USB `0e8d:7961` with `mt7921u`, see [USB LAN follow-up](USB_LAN.md) |

Memory is a snapshot, not a power or performance benchmark. AP capability advertisement does not establish a working hotspot.

## Changes made

- Removed 107 desktop/browser/media/printing/GUI management packages, then another 776 unused packages and services. Package configurations were generally retained; this was removal, not a wholesale purge of configuration or user data.
- Removed NetworkManager, Bluetooth userspace, NFS/RPC, USB gadget sharing, Unbound, Suricata and ModemManager. Firmware and the stock kernel packages were retained for later USB adapter testing.
- Disabled onboard Bluetooth with `dtoverlay=disable-bt` in the `[all]` section of `/boot/firmware/config.txt`.
- Disabled the graphical boot target, stale VNC startup units, and the first-boot account-renaming dialog. Default boot target is `multi-user.target`.
- Disabled AdGuard Home, preserving its files. Its old configuration attempted to bind to an address no longer assigned to the Pi.
- Migrated Ethernet from NetworkManager to systemd-networkd with a timed rollback, verified a fresh SSH connection, rebooted, then retired the rollback timer. A second reboot verified the completed cleanup.
- Installed systemd-resolved, hostapd and dnsmasq. Package payload downloads totaled about 1.2 MB. Two exact package versions were retrieved from Debian Snapshot after stale mirror URLs returned 404; SHA-256 values were checked against the existing APT metadata before installation.
- Removed the unused `armhf` package architecture. No installed 32-bit ARM packages depended on it.

No APT index refresh, system upgrade, or security upgrade was performed. This is not a claim that the installed versions are current.

## Current network and services

Ethernet `eth0` is a DHCP client. During laptop provisioning, the laptop supplies `10.77.0.1/24` and the Pi obtained `10.77.0.177`. The lease can change; use `rpiiv.local` or check the laptop's DHCP/neighbor inventory.

The applied configuration is captured in [the networkd template](../config/networkd/20-hearth-provision.network). DNS comes from DHCP through systemd-resolved; `/etc/resolv.conf` points to its local stub. [The resolved template](../config/resolved/20-hearth.conf) disables LLMNR and resolved's mDNS implementation. Avahi supplies `.local` discovery.

SSH, systemd-networkd, systemd-resolved, Avahi, time synchronization and wpa_supplicant remain available. systemd-networkd-wait-online is disabled; the management connection does not hold up boot.

hostapd and dnsmasq are installed but masked. There is no Hearth hotspot, client DHCP service, NAT, admin web service, or upstream Wi-Fi profile yet. IPv4 and IPv6 forwarding remain off; the existing nftables rules are accept-all. The current setup is an Ethernet-managed host, not a deployed router.

## Update policy and recovery

`apt-daily.timer` and `apt-daily-upgrade.timer` remain masked to conserve the current Starlink connection. Restore scheduled updates deliberately when suitable connectivity is available. No GUI updater remains installed.

On the Pi, `/root/hearth-baseline-backup` contains the original resolver, NetworkManager and networkd configuration, boot configuration, and the retired network rollback units. Some backups contain credentials; keep this directory root-only and do not commit its contents. Disabled Suricata log rotation configuration is preserved under `/root/hearth-disabled-config`.

Detailed package manifests and operation logs remain privately on the provisioning laptop under `~/.local/state/hearth/inventory/`. Raw inventories are not published here because they may contain local identifiers or private network information.

## Verification

After cleanup and reboot:

- Fresh SSH key authentication succeeded.
- Ethernet acquired its DHCP address, gateway and DNS through networkd.
- DNS resolution succeeded through resolved.
- `dpkg --audit` reported no issues; `apt-get check` passed.
- APT proposed no further automatic removals.
- `systemctl is-system-running` returned `running`; no services reported failure.
- `vcgencmd get_throttled` returned `0x0`.

The subsequent USB LAN follow-up identified the Alfa USB device and driver. Upstream association, a stable WAN name and the admin portal remain next milestones. See [the Wi-Fi portal plan](WIFI_PORTAL.md).
