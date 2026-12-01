# Hearth

Portable, private household networking on a Raspberry Pi 4. Home is wherever you connect.

The current Pi has a headless networkd baseline, a shared trusted Ethernet/**Hearth** Wi-Fi LAN at `10.42.0.1`, and a local HTTPS dashboard for Alfa Wi-Fi scanning/connection. Open upstream Wi-Fi, one authorized temporary portal acceptance, and direct Pi internet access have been verified. IPv4 LAN-to-Alfa routing/NAT is configured; LAN-client internet forwarding and real WPA2/WPA3 authentication remain field checks. The dashboard now supports isolated captive-portal detection, reviewed WatchGuard acceptance, and network-specific remembered approvals. A time-limited SSH-accessed SOCKS5 proxy supports manual sign-in, with separate saved-approval controls. Offline fixtures and live HTTPS verification passed; live portal submission remains an operator-approved field test. The complete multi-WAN appliance remains under development.

- [Project specification](docs/PROJECT_SPEC.md)
- [Intelligent WAN selection, energy management and arpwatch](docs/INTELLIGENT_WAN_ENERGY.md) — next implementation workstreams
- [Current engineering roadmap: multi-WAN, metrics, DNS, QoS and supervised guests](docs/GUEST_NETWORK_ROADMAP.md) — milestones 5–14 and parallel agent handoff
- [Temporary Alfa SOCKS5 sessions and saved-approval controls](docs/MANUAL_PROXY.md)
- [Use, deploy and recover captive portal automation](docs/CAPTIVE_IMPLEMENTATION.md)
- [Captive portal automation and reproducible browser provisioning](docs/CAPTIVE_PORTALS.md)
- [Installed browser capability and rollback](docs/BROWSER_PROVISIONING.md) — provisioning only; portal automation pending
- [Verified Pi baseline](docs/BASELINE.md)
- [Latest verified system update and maintenance state](docs/MAINTENANCE.md) — Debian 13.8, kernel 6.18.60
- [Trusted USB Ethernet LAN and cable handoff](docs/USB_LAN.md)
- [Current shared trusted Ethernet/Wi-Fi LAN](docs/TRUSTED_LAN.md)
- [Use the Wi-Fi dashboard](docs/DASHBOARD.md) — `https://10.42.0.1:8443/`
- [Installation and SSH provisioning](docs/INSTALL.md)
- [Alfa Wi-Fi and local admin portal plan](docs/WIFI_PORTAL.md)

```sh
./install.sh --check --identity ~/.ssh/id_ed25519_hearth admin@rpiiv.local
./install.sh --discover --identity ~/.ssh/id_ed25519_hearth admin@rpiiv.local
./install.sh --wifi-discover --identity ~/.ssh/id_ed25519_hearth admin@rpiiv.local
```

Substitute the existing administrative username. Discovery does not scan nearby networks, change interfaces, install packages, or download updates. Base `--apply` remains unimplemented. Optional pinned browser provisioning supports `--browser --plan`, `--browser --apply`, `--browser --check` and `--browser --rollback`; see the browser provisioning guide.

Tests require only workstation Python: `python3 -m unittest discover -s tests -v`. The optional dashboard uses the Pi's existing Python standard library and locally served HTML/CSS/JS; no frontend build or package download is required.

## Client field testing

Use the [client field test guide](docs/CLIENT_FIELD_TESTS.md) to baseline a Hearth client and diagnose captive portal, DNS, TLS, package downloads and WARP behavior.
