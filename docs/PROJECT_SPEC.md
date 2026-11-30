# Hearth — Project Specification

Status: Shared trusted LAN and Alfa dashboard deployed, 2026-11-30. Open upstream association, one temporary authorized captive login and direct Pi internet access verified; real WPA2/WPA3 authentication and LAN-client internet forwarding remain field checks. The system is updated to Debian 13.8/kernel 6.18.60. See [maintenance](MAINTENANCE.md), [dashboard implementation](DASHBOARD.md), and [approved captive-portal design](CAPTIVE_PORTALS.md) for observed state versus planned work.

> Home is wherever you connect.

## Vision

Hearth is a portable, private, energy-aware household infrastructure platform. It provides a permanent local network independent of location and upstream connectivity. It is an appliance rather than a general-purpose computer requiring ongoing attention.

## Goals and principles

- Offline first: local services remain available without internet.
- Connection agnostic: four independent WAN sources at launch.
- Private by default: isolate household clients from untrusted upstream networks.
- Energy aware: minimize idle consumption and unnecessary active radios.
- Portable, modular, reproducible and recoverable after abrupt power loss.
- Minimize dependencies, background processes and SD card writes.
- Use existing Linux primitives rather than reimplementing them.
- CLI-first, with optional locally served HTML/CSS/JavaScript administration; no desktop or cloud service required.

## Base platform

Raspberry Pi 4, Raspberry Pi OS Lite 64-bit (Debian-based), stock kernel and firmware, ARM64, systemd, APT, ext4, SSH administration. Planned hostname: hearth; current hostname: rpiiv. No desktop, display server, Docker, Kubernetes or standalone Node.js/npm. Keep Python for the application as approved in [CAPTIVE_PORTALS.md](CAPTIVE_PORTALS.md); Rust migration is deferred unless justified. The dashboard currently uses the OS Python standard library without an added web framework. The optional pinned Playwright/headless-shell environment is provisioned and offline sandbox tested; see [browser provisioning](BROWSER_PROVISIONING.md). The isolated Alfa portal engine and dashboard approval workflow are implemented; see [captive portal implementation](CAPTIVE_IMPLEMENTATION.md). The initial Alfa manual SOCKS5 fallback is implemented; see [the proxy guide](MANUAL_PROXY.md). Other WANs and multi-WAN routing integration remain pending. A future bootable HearthOS image is a deployment option, not a separate distribution to maintain.

## Initial hardware and network topology

| Role | Device | Transport | Proposed stable interface |
| --- | --- | --- | --- |
| WAN 1 | Starlink Mini | Ethernet | wan-sat |
| WAN 2 | Netgear Nighthawk MR6500 | USB tethering | wan-cell |
| WAN 3 | Alfa USB Wi-Fi adapter | Wi-Fi station | wan-wifi |
| WAN 4 | Android phone | USB tethering | wan-phone |
| LAN | Pi 4 onboard Wi-Fi | Access point | wlan0, member of br-lan (configured) |
| Wired LAN | ASIX AX88179 USB Ethernet adapter | USB Ethernet | lan-usb (configured) |

The two trusted LAN ports share `br-lan` and `10.42.0.1/24`. SSID **Hearth** is configured with WPA2 Personal; credentials remain private outside Git. Ethernet and hotspot clients have the same trusted access. Guest networking is not implemented and will require a separate network and explicit isolation.

All four WANs terminate independently at the Pi. The Pi provides routing, firewall, NAT, DNS, DHCP and traffic policy to a permanent private Wi-Fi network. Proposed SSID: Hearth; subnet: 10.42.0.0/24; local name: hearth.home.arpa. Use WPA2/WPA3 as supported. Credentials must not be committed.

WAN and onboard Wi-Fi interface names are proposed; `lan-usb` is configured and observed. Verify USB network drivers (including Android and MR6500), Alfa association, AP capability, simultaneous USB operation and power budget. Use persistent hardware-based interface naming where practical. Account for tethering disconnects, Android user interaction and carrier restrictions. Starlink bypass mode is optional pending testing; do not assume power savings.

The first upstream integration is now the Alfa adapter, observed as USB `0e8d:7961` with the stock `mt7921u` driver. Keep the onboard radio dedicated to the private LAN so upstream scanning/reconnection does not take down management. The new ASIX USB Ethernet adapter supplies the trusted wired LAN at `10.42.0.1`, freeing the onboard Ethernet port for a later Starlink WAN role. See [the verified USB LAN configuration](USB_LAN.md).

## Networking requirements

- Maintain LAN connectivity and local DNS/DHCP independently of WAN state.
- Discover and monitor all four uplinks, including hotplug and reconnect.
- Configurable priority, manual preference and per-uplink enable/disable.
- Detect real internet reachability rather than link state alone; distinguish captive portals.
- Support automatic failover and recovery with hysteresis; avoid route flapping.
- Use separate routing tables and interface-bound probes where needed.
- Initial strategy: one preferred healthy uplink, not bonding. Existing sessions may break on WAN changes.
- Track traffic per uplink; support metered plans, quotas and conservation policies.
- DNS caching and configurable domain-based ad/tracker blocking; do not promise universal ad blocking or HTTPS compression.
- Traffic shaping and congestion management using native Linux facilities.
- Default-deny unsolicited WAN ingress; restrict management to trusted LAN or explicitly authorized access.
- Prevent unintended IPv6 bypass/leaks; explicitly configure or disable forwarding until supported.
- Handle public Wi-Fi captive portal authentication without exposing LAN clients directly.
- Provide clear status and diagnostics when all WANs are unavailable.

Illustrative priority: public Wi-Fi, dedicated cellular, Android tether, satellite. Actual ordering is configurable and should consider cost, reliability, power and security.

## Native Linux stack

- iproute2: interfaces, policy routing, routing tables, tc.
- nftables: firewall and NAT.
- hostapd: private access point.
- systemd-networkd DHCP initially; dnsmasq if required for guest lease integration; one DHCP authority per segment.
- AdGuard Home: preferred household DNS filtering and caching.
- Node Exporter, CAKE/tc/IFB and candidate openNDS: optional telemetry, shaping and guest admission; see [expanded roadmap](GUEST_NETWORK_ROADMAP.md).
- wpa_supplicant: upstream Wi-Fi station.
- systemd-networkd: interface configuration; migrate from NetworkManager carefully and avoid overlapping interface ownership.
- iw, ethtool, wireless-regdb, tcpdump, conntrack, ca-certificates: hardware support and diagnostics.

## Hearth software

Use native Linux configuration and installation scripts, with Python for the application. Keep the browser capability optional and follow the approved captive-portal provisioning contract; a Rust migration requires separate justification.

- hearthd: health checks, failover, routing policy, bandwidth accounting, power policy, configuration validation and status.
- hearthctl: local CLI for status, WAN listing/preference/enable/disable, Wi-Fi scanning and connection, traffic, power and configuration validation.
- Optional local web administration: offline HTML/CSS/JavaScript page for Alfa SSID selection, credential entry and connection status, backed by a narrow native API. Management remains on trusted LAN/provisioning interfaces; credentials remain outside the repository. Upstream captive-portal login is a separate provider browser flow. See [the design and acceptance criteria](WIFI_PORTAL.md).
- TOML configuration; no hard-coded credentials.
- systemd supervision, bounded logging, atomic configuration updates and safe rollback.
- Proposed paths: /usr/bin/hearthctl, /usr/sbin/hearthd, /etc/hearth/, /var/lib/hearth/, /run/hearth/, /srv/hearth/.
- Proposed monorepo: crates/hearthd, crates/hearth-cli, crates/hearth-net, crates/hearth-power, crates/hearth-api, config/, systemd/, scripts/, tests/, docs/, images/. API and additional crates are future options, not mandatory initial dependencies.

## Power and reliability

Measure baseline and per-uplink power consumption; account for USB tether charging and Pi supply capacity. Prefer shutting down unused uplinks where hardware permits, with explicit recovery behavior. Do not assume software can physically power off every device. Preserve local services during conservation mode. Minimize persistent writes, bound logs, and test unexpected power loss and reboot recovery.

## Roadmap

The [expanded guest networking and performance roadmap](GUEST_NETWORK_ROADMAP.md) is the current engineering handoff for implementation milestones 5–14, including parallel workstreams and acceptance gates. The original high-level roadmap below remains historical context; its numbering is not the implementation milestone numbering.

1. Preserve the verified headless Pi baseline, SSH and networkd management configuration; improve reproducibility without repeating destructive provisioning.
2. Identify and validate the Alfa adapter, then bring up the private AP, DHCP, DNS and firewall while preserving Ethernet management.
3. Implement optional local Wi-Fi administration and validate Alfa upstream association, routing and captive-portal browser login. Then integrate Starlink, MR6500 and Android tether individually and concurrently.
4. Implement priority routing, health checks, failover, captive portal handling and recovery.
5. Add DNS blocking, traffic accounting, shaping and metered policies.
6. Extend Python orchestration and CLI, reproducible optional provisioning, package installation/removal and automated tests; defer Rust migration unless justified.
7. Measure power, optimize energy policy and test unattended operation.
8. Future optional local storage, backups, offline educational library, media, power monitoring and bootable image. The local web UI remains optional; no desktop environment is required.

## Initial acceptance criteria

- All four WAN devices can be recognized and used individually; simultaneous attachment is validated.
- LAN SSID, addressing and local services remain stable during WAN changes and total WAN loss.
- Unplugging or losing the preferred uplink triggers selection of another healthy allowed uplink; recovery is tested.
- Upstream networks cannot initiate unauthorized access to LAN or management services.
- Reboot restores configuration without manual intervention except unavoidable upstream authentication or tether activation.
- CLI reports active uplink, health and useful diagnostics.
- Power consumption is measured rather than assumed.
- Installation is documented and reproducible.

## Open decisions

The observed baseline is Debian 13/ARM64 on a Pi 4, documented separately. Alfa model/USB chipset and hardware matching, power supply/hub requirements, failover timing, default priority, IPv6 support, captive portal workflow, storage hardware and package build pipeline remain to be validated. This specification records design intent except where the baseline explicitly documents a verified result.
