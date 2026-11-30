# Verified system maintenance

Optional browser provisioning was subsequently completed on 2026-11-30 without additional APT packages. See [the provisioning record](BROWSER_PROVISIONING.md) for pinned artifacts, sandbox validation, storage usage and rollback. The subsequent [captive engine implementation](CAPTIVE_IMPLEMENTATION.md) adds isolated detection, dashboard review and matching remembered acceptance without further packages. The [manual proxy milestone](MANUAL_PROXY.md) subsequently added SSH-only, expiring Alfa sessions and saved-approval controls without package downloads. The existing library authorization was preserved. Live provider submission remains pending a naturally captive session and explicit operator approval.

## 2026-11-30: system updates and temporary upstream access

This records maintenance performed after the [initial cleanup](BASELINE.md), [dashboard deployment](DASHBOARD.md) and [shared trusted LAN setup](TRUSTED_LAN.md). It is an observed machine state, not a general installer or a captive-portal profile.

### System upgrade

APT indexes were refreshed from the configured Debian trixie, trixie-updates, trixie-security and Raspberry Pi repositories. After reviewing the simulation and download estimate, a full upgrade completed:

- 234 packages upgraded, 16 dependency/kernel packages installed.
- One old camera library (`libcamera0.7`) replaced by `libcamera0.8`.
- Approximately 16.9 MB of index downloads and 370 MB of package archives.
- Existing Hearth configuration retained using the conffile-preservation policy; private configuration backups created before installation.
- The package operation ran as a detached systemd job so an SSH interruption would not interrupt dpkg.
- Old installed kernels and the existing package cache were retained. No automatic removal or cache purge was performed.

The Pi rebooted successfully into the new kernel. Verified package versions after reboot:

| Component | Observed version |
| --- | --- |
| Debian point release | `13.8` (trixie), ARM64 |
| Running kernel | `6.18.60+rpt-rpi-v8` |
| Python | `3.13.5`, Debian package `3.13.5-2+deb13u5` |
| OpenSSL | `3.5.9`, package `3.5.9-1~deb13u1+rpt1` |
| OpenSSH server | `1:10.0p1-7+deb13u4` |
| systemd / resolved | `257.13-1~deb13u1` |
| wpa_supplicant / hostapd | `2:2.10-24+rpt3` |
| dnsmasq | `2.91-1+deb13u2` |

The system Python upstream version remains 3.13.5; the Debian revision carries security fixes. No Chromium, Playwright or browser dependency provisioning was performed in this maintenance operation. The approved next-stage design is in [CAPTIVE_PORTALS.md](CAPTIVE_PORTALS.md); its pins and installation commands still need platform validation.

### Temporary upstream session

The Alfa joined an open public Wi-Fi network and obtained its own IPv4 lease and default route. The operator explicitly authorized a one-time acceptance-only captive-portal login. The acceptance was submitted from the Pi's Alfa connection, followed by independent HTTP and certificate-verified HTTPS checks to external destinations, including the Debian repository.

After reboot, the temporary association was recreated and direct HTTP/HTTPS access was verified again. The provider's existing authorization still permitted access. This verifies one authorized maintenance session; it is not browser automation, a reusable approved portal profile, or evidence that arbitrary captive portals work.

No `SAVE_CONFIG` was issued for this session. The saved supplicant configuration was verified byte-for-byte unchanged from before association, through the upgrade and reconnect. Session metadata/cookies remained under a root-only directory in `/run`; the session and runtime settings do not survive a supplicant restart/reboot without deliberate reconnection. Live SSIDs, upstream client addresses, cookies, portal documents and acceptance payloads are not published in this repository.

A DNS routing issue was observed with the current WAN networkd template: `UseDomains=route` and a provider-supplied domain resulted in resolved reporting `DefaultRoute=no`, leaving ordinary public DNS lookups without the intended uplink. An explicit `resolvectl default-route wan-wifi yes` corrected this session. That override was reapplied after reboot and remains runtime-only. General per-WAN DNS/routing behavior still needs to be designed and tested with the approved uplink-isolation work; the permanent template was not silently changed during this temporary session.

### Verification and operating policy

After upgrade and reboot:

- `dpkg --audit` reported no issues, `apt-get check` passed, and an APT full-upgrade simulation reported no remaining upgrades against the refreshed indexes.
- `systemctl is-system-running` returned `running`, with no failed services.
- `hearth-ap`, `hearth-portal`, `hearth-wifi`, `hearth-wpa` and dnsmasq were active.
- The onboard AP reported enabled; the shared `br-lan` address and Ethernet management path survived reboot.
- Authenticated dashboard HTTPS passed using the existing certificate and admin login.
- The Alfa associated and acquired IPv4; direct HTTP and certificate-verified Debian HTTPS returned 200 using the Pi's upstream address.
- The root filesystem used approximately 6.6 GiB with 21 GiB available; the boot partition had approximately 444 MiB available. Memory use was approximately 288 MiB with no swap in use. These are snapshots, not performance benchmarks.
- `vcgencmd get_throttled` returned `0x0`.

Automatic APT timers remain masked for future metered connections. The unused first-boot user-renaming dialog and networkd wait-online unit are now masked as well, preserving headless boot and LAN availability across package updates. The ordinary stock hostapd unit remains masked; `hearth-ap` owns the configured AP.

Root-only upgrade backups and logs are under `/root/hearth-system-upgrade-*`; `/root/hearth-current-system-upgrade` records the exact directory. Private workstation records remain under `~/.local/state/hearth/inventory/`, including `library-apt-update.txt`, `library-apt-upgrade-plan.txt`, `library-full-upgrade-complete.txt` and `library-upgrade-final-checks.txt`. These logs and configuration archives are not committed.

Still pending: successful real WPA2/WPA3 upstream authentication, internet forwarding from a LAN client through the Alfa, Wi-Fi client association/DHCP testing on the onboard AP, saved-profile reboot recovery, and the browser provisioning/portal-automation milestones. A successful direct Pi internet test does not establish these separate behaviors.
