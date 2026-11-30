# Hearth Settings

The Settings section uses the existing trusted HTTPS dashboard. The browser calls the authenticated JSON endpoints `GET /api/settings` and `GET /api/wifi/profiles`. The first reports management endpoints and interface presence. The second asks the unprivileged Wi-Fi helper for the supplicant profile list through its existing peer-checked Unix socket. It reports SSID and state only. Supplicant credentials and provider consent stay in their existing stores.

## Keep the native owners

networkd manages link addresses and routes, resolved manages resolver selection, dnsmasq currently serves trusted DHCP/DNS, hostapd manages downstream Wi-Fi, and wpa_supplicant manages saved upstream profiles. They already provide configuration files and narrow runtime controls. A second network manager or a broad configuration rewrite would add another owner for these settings. Continue supporting wired SSH for recovery. Extend only the fields that the dashboard manages.

Today, LAN address, prefix and hostname are repeated across networkd, dnsmasq, nftables, dashboard listeners and Host checks, TLS certificate names, metrics ACLs, and DNS policies. The settings inventory reads interface presence and shows the application management endpoints. It does not claim those values are now centralized.

## Settings and maintenance

Settings remains read-only. Use [the credential runbook](CREDENTIALS.md) and the native service tools to make changes. The existing dashboard still supports connecting to an upstream Alfa network and managing portal approvals.

For future network changes, validate the full candidate, preview affected services, and serialize changes using the Pi deployment lock. Stage files, check native syntax, apply only changed files, and verify service and interface state. For changes that can break access, keep a timed rollback until the operator reconnects and confirms. LAN renumbering and hostname changes need coordinated updates to all affected services and management listeners.

Metrics stay on the existing Node Exporter and Python textfile path. Prioritize sample age, DNS and captive state, WAN reconnects, AP station count, interface errors, and current/historical undervoltage or throttling if readable. Probe RTT and loss depend on an approved target. This Pi is a Pi 4 and exposes CPU thermal and voltage-monitor hardware interfaces. Actual input watts require measured voltage and current for the same input. Keep household client and session identities in the authenticated local UI and use aggregate Prometheus labels.
