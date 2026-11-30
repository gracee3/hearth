# Alfa Wi-Fi uplink and local administration

Status: architecture and future plan, 2026-11-30. An initial [local dashboard](DASHBOARD.md) is deployed, with live scanning, connection controls and IPv4 routing configuration. The Alfa enumerates as USB `0e8d:7961` with `mt7921u`; its stable name is `wan-wifi`. [Maintenance testing](MAINTENANCE.md) verified an open upstream, a temporary authorized captive login and direct Pi internet access. Real WPA2/WPA3 authentication, LAN-client internet forwarding and reusable portal automation remain pending. The details below include future work; DASHBOARD.md records the implemented scope.

## User flow

1. Connect the laptop to Hearth's private onboard Wi-Fi, or to an Ethernet port explicitly configured as a trusted LAN port.
2. Open Hearth's local admin page. All HTML, CSS, JavaScript and fonts are served locally; operation does not require a CDN or internet connection.
3. Scan using the Alfa adapter. Select a network, enter its password if required, and connect. Hidden networks can be entered manually.
4. See association, address acquisition and upstream connectivity as separate states. A Wi-Fi connection alone does not establish working internet access.
5. If the upstream requires a library/campsite sign-in page, complete that provider's login in the laptop browser through the selected uplink. Hearth's admin page remains reachable on the private LAN.

```mermaid
flowchart LR
    laptop[Laptop / browser] --> lan[Pi onboard Wi-Fi: private LAN]
    laptop --> ethernet[Optional trusted Ethernet LAN]
    lan --> portal[Hearth local admin page]
    ethernet --> portal
    portal --> manager[Wi-Fi management service]
    manager --> alfa[Alfa USB Wi-Fi: WAN station]
    alfa --> upstream[Library / campsite / other upstream Wi-Fi]
```

The two radios have independent roles. Selecting or losing an upstream must not restart the private AP, renumber its subnet, or remove LAN access to the admin page.

## Ethernet roles

The new ASIX USB Ethernet adapter provides a separate trusted LAN as `lan-usb` at `10.42.0.1`. This resolves the single-port conflict: the onboard Ethernet port can later serve Starlink WAN while the USB adapter continues to serve trusted wired clients. The onboard port's earlier laptop-provisioning role is retired after the new LAN is verified.

The management path is now laptop DHCP client → USB Ethernet LAN → Pi `10.42.0.1`; Hearth supplies the laptop's address. Onboard Wi-Fi can join this trusted LAN role later without making the Alfa responsible for management availability.

The combined wired/wireless LAN now uses `br-lan` containing `lan-usb` and the onboard **Hearth** AP. The LAN address, DHCP service and trusted firewall binding moved to this bridge during a protected handoff. The Alfa remains outside the bridge as a routed WAN station. See [the current LAN configuration](TRUSTED_LAN.md).

## First hardware milestone: Alfa

Use `./install.sh --wifi-discover --identity KEY admin@rpiiv.local`. This is read-only hardware discovery and does not scan nearby SSIDs. The script reports USB vendor/product IDs, wireless driver and bus type, advertised modes, and whether a USB Wi-Fi radio is present. It omits MAC addresses, serial numbers, configured credentials and nearby SSIDs.

Before making changes:

- Confirm the adapter's model, USB ID, chipset and loaded driver. Do not select a Realtek/MediaTek driver based on the Alfa brand alone.
- Confirm managed/station mode, supported bands and regulatory settings, including any restrictions on active scanning.
- Prefer a driver already supported by the installed stock kernel and firmware. Do not download a kernel, headers or an out-of-tree driver until a concrete missing capability is identified.
- Identify a stable hardware match for the adapter. The `wan-wifi` name remains proposed until observed hardware can be matched reliably; never claim the onboard `wlan0` as the Alfa fallback.
- Verify unplug/replug behavior and power stability while preserving Ethernet management.

If the adapter is absent, the portal must say so and leave LAN services running. Do not silently move the upstream onto the onboard AP radio.

## Local UI and API design

An optional small web interface complements the planned `hearthctl`. Use plain HTML5, CSS and JavaScript, responsive layout, no frontend build step, and no remotely hosted assets. The implementation uses the already-installed Python standard library with separated unprivileged HTTP/helper services. The approved [captive-portal design](CAPTIVE_PORTALS.md) keeps Python for the application and defers a Rust migration unless justified. Its optional pinned browser capability is not yet installed; no desktop, standalone Node.js stack or Python web framework is installed on the Pi.

The first screen should show:

- Private LAN and management availability.
- Alfa present/absent, adapter identity, and radio state.
- Nearby SSIDs, signal, band/frequency and security type, refreshed on request.
- Current SSID, association state, DHCP address and gateway.
- Upstream state: disconnected, associating, obtaining address, connected but unverified, captive login suspected, or internet verified.
- Clear connect/disconnect controls and actionable failure messages.

Keep the privileged Wi-Fi operations separate from HTTP request handling. The API should operate on the configured Alfa interface only, through a narrow local helper/control socket. It must not accept arbitrary shell commands, file paths, interface names, or caller-supplied URLs to fetch as root.

Proposed endpoints, not an implemented contract:

| Method and path | Purpose |
| --- | --- |
| `GET /api/status` | Sanitized LAN, adapter and upstream state |
| `POST /api/wifi/scan` | Start a bounded Alfa scan; return an operation ID |
| `GET /api/operations/{id}` | Poll scan/connect progress and sanitized results |
| `POST /api/wifi/connect` | Submit SSID, supported security mode and credentials |
| `POST /api/wifi/disconnect` | Disconnect the Alfa without touching the LAN |

Use wpa_supplicant for station association and systemd-networkd/resolved for addressing and DNS. Serialize connection operations, bound scans and timeouts, and use structured inputs or a validated control protocol rather than interpolating credentials into commands. Preserve the previous working profile on failure. While provisioning, keep the laptop Ethernet route preferred; do not replace it with an unverified Wi-Fi default route.

## Credentials and management boundary

- Serve management only on explicit LAN/provisioning addresses, with firewall rules that also restrict the ingress interface. Binding a LAN address alone does not prevent access from a routed WAN.
- Require authenticated administration with no factory/default password. Use HTTPS for direct credential entry; an SSH tunnel is acceptable for initial development before local TLS is configured.
- Validate Host and Origin, use same-origin requests and CSRF protection, and keep credentials out of URL parameters, access logs, error text, analytics and browser storage.
- Render SSIDs as text, never HTML. Validate SSID byte lengths/encoding and reject unsupported security modes without guessing. Initial support should explicitly cover open networks and WPA2-Personal; WPA3/OWE/enterprise support needs separate capability checks and testing.
- Store saved profiles outside the repo, root-owned with mode `0600`. WPA2 PSKs can be derived where appropriate; other modes may require retaining a secret. Never return stored secrets from the API or include them in discovery output.
- A failed or unplugged WAN must leave the admin page and private LAN available. Stage routing/firewall changes with rollback and verify access before retiring the current Ethernet management path.

## Captive portals and bandwidth

Hearth's admin page and the upstream provider's captive portal are different services. Association, DHCP, DNS and internet reachability need separate checks. Redirects or an unexpected response can indicate a captive login but are not proof of working internet.

Provide a browser action for provider login after LAN forwarding through the Alfa is configured. Do not promise that every provider's session, client/device binding or login workflow will work through a router. Do not proxy arbitrary provider pages into Hearth's origin or collect provider account credentials in Hearth's Wi-Fi form.

Use manual scans and small, bounded, interface-specific connectivity checks. Avoid speed tests, automatic package updates, automatic driver downloads and continuous background scanning on metered links.

## Implementation order and acceptance

1. Enumerate and verify the Alfa using the existing kernel/firmware. USB enumeration and stock-driver binding are now observed; scanning/association tests remain.
2. Preserve the verified USB Ethernet LAN, then bring up the private AP on the onboard radio with DHCP/DNS and a firewall. Verify that both trusted paths remain available during WAN changes.
3. Implement the local API/helper and static page, initially reachable through a protected development path. Test authentication, input validation and secret handling before direct LAN credential entry.
4. Join an explicitly selected upstream through the Alfa. Verify association/DHCP/DNS, maintain management access, then test routing/NAT and provider captive login.
5. Test failed passwords, missing/hidden networks, repeated requests, unplug/replug, lost upstream, captive redirects and reboot persistence. Confirm that none remove LAN access or expose the admin service to the WAN.

The first deployment is complete only when the laptop can remain on Hearth's LAN, select an upstream through the portal, complete any required provider login, and retain local management through connection failure and reboot. Until those checks pass, describe the interface as a development implementation rather than a working appliance.
