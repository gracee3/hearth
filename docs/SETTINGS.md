# Hearth Settings

The Settings section uses the existing trusted HTTPS dashboard. The browser calls the authenticated JSON endpoints `GET /api/settings` and `GET /api/wifi/profiles`. The first reports management endpoints and interface presence. The second asks the unprivileged Wi-Fi helper for the supplicant profile list through its existing peer-checked Unix socket. It reports SSID and state only. Supplicant credentials and provider consent stay in their existing stores.

## Keep the native owners

networkd manages link addresses and routes, resolved manages resolver selection, dnsmasq currently serves trusted DHCP/DNS, hostapd manages downstream Wi-Fi, and wpa_supplicant manages saved upstream profiles. They already provide configuration files and narrow runtime controls. A second network manager or a broad configuration rewrite would add another owner for these settings. Continue supporting wired SSH for recovery. Extend only the fields that the dashboard manages.

Today, LAN address, prefix and hostname are repeated across networkd, dnsmasq, nftables, dashboard listeners and Host checks, TLS certificate names, metrics ACLs, and DNS policies. The settings inventory reads interface presence and shows the application management endpoints. It does not claim those values are now centralized.

## Intended controls

| Area | First writable controls | Dependencies |
| --- | --- | --- |
| Admin | Rotate password with current-password confirmation | Narrow local write operation, atomic update, new login verification |
| Wired WAN | Profiles for DHCP or manual IPv4, prefix, gateway, DNS and optional DHCP hostname | Per-link validation, reject overlap with managed LAN ranges, interface-bound verification |
| Main Wi-Fi | SSID and passphrase | hostapd config and WPA2 key generation, client reconnect and timed rollback |
| Alfa profiles | Connect using an existing profile, set preference, disable or forget | Supplicant control operations; lock against concurrent connect; saved portal consent remains separate |
| Kids and Guest Wi-Fi | SSID, passphrase and enablement per segment | Isolated interfaces, DHCP and IPv6 behavior, scoped DNS policies and firewall tests |
| Devices and access | Reservations, policy assignment, pause/resume, time-limited guest sessions and aggregate usage | Private device registry with explicit identity and durable accounting; lease or MAC observations alone are insufficient |

For writable settings, start with a small versioned model for only the fields being edited. Validate the full candidate, preview the affected services, and serialize changes using the Pi deployment lock. Render into staging, check native syntax, apply only changed files, and verify service and interface state. For changes that can break access, keep a timed rollback until the operator reconnects and confirms. Verify no-op repeat apply, partial failure recovery and reboot behavior. Move LAN renumbering and hostname changes into a later transaction that owns all affected files and management listeners.

Metrics stay on the existing Node Exporter and Python textfile path. Prioritize sample age, DNS and captive state, WAN reconnects, AP station count, interface errors, and current/historical undervoltage or throttling if readable. Probe RTT and loss depend on an approved target. This Pi is a Pi 4 and exposes CPU thermal and voltage-monitor hardware interfaces. Actual input watts require measured voltage and current for the same input. Keep household client and session identities in the authenticated local UI and use aggregate Prometheus labels.
