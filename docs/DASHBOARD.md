# Local Wi-Fi dashboard

The dashboard is installed on the existing Pi at **https://10.42.0.1:8443/** over either trusted USB Ethernet or the onboard **Hearth** Wi-Fi hotspot. Both use the [same trusted LAN bridge](TRUSTED_LAN.md). The admin page is not reachable through the Alfa WAN.

## Use it

1. Connect by USB Ethernet using the `hearth-lan` profile, or join **Hearth** Wi-Fi using the separate hotspot password documented in [the trusted LAN guide](TRUSTED_LAN.md).
2. Open the dashboard. It uses a self-signed certificate generated on this Pi; verify/accept the local certificate exception on first use.
3. Log in as `admin`. The generated password is in `/etc/hearth/portal/admin-password` on the Pi, readable by root and the web service. The provisioning laptop also has a private copy in `~/.local/state/hearth/portal-login.txt`, and the public certificate in `portal-server.crt` beside it. None are committed.
4. Click **Scan networks**, choose an SSID, confirm the security mode, enter its password, and connect. Hidden SSIDs can be entered manually.
5. Wait for Wi-Fi association and an IPv4 address. Internet access remains explicitly unverified; a library/campsite may require its own browser login.

For provider sign-in, keep the Ethernet or Hearth Wi-Fi connection active and disconnect other internet connections so browser traffic uses Hearth. The page includes an explicit external HTTP link that can trigger a provider redirect. It does not proxy provider pages, collect provider account credentials or promise compatibility with every captive portal.

The laptop profile now accepts the Pi's DHCP gateway/DNS at route metric 700 and DNS priority 200. The current Wi-Fi internet route at metric 600 remains preferred while connected; when that Wi-Fi connection is removed, the wired Hearth route is available. The Pi itself still needs an Alfa upstream connection before it can supply internet.

## Supported scope

- WPA2 Personal (RSN/PSK), WPA3 Personal (SAE), and open Wi-Fi.
- Passwords of 8–63 UTF-8 bytes without control characters for the two Personal modes. Raw 64-character PSKs and shorter SAE-only passwords are not supported by this first form.
- Scanned SSID identity is preserved as bytes; display names are rendered as text, including unusual characters. Hidden/manual SSIDs use UTF-8 and must fit 32 bytes.
- Enterprise/EAP, WEP and OWE are not implemented. Unsupported scan entries are labelled and disabled.
- Bounded manual scans, signal/band/security display, connection state, IPv4 address and disconnect.
- Saved profiles persist only after association and IPv4 acquisition. WPA2 passwords are derived to PSKs; SAE secrets must be retained in the root-only supplicant configuration. The current profile and at most one previous profile are retained. A failed attempt is removed and the previously active profile is reselected if available.
- Disconnect disables saved profiles and persists that state. Reboot does not silently undo an explicit disconnect.

The initial backend uses the Python standard library already installed in Raspberry Pi OS. It needs no pip modules, frontend tooling, desktop, Node.js or downloaded framework. This is an optional bootstrap portal; a future native Rust implementation can replace it without changing the radio/LAN separation.

## Components and trust boundary

| Component | Service/user | Role |
| --- | --- | --- |
| HTTPS frontend | `hearth-portal`, unprivileged `hearth-web` | Serves local assets, authenticates admin, validates Host/Origin and bounded JSON requests |
| Local helper | `hearth-wifi`, unprivileged `hearth-wifi` | Validates a fixed set of operations on `wan-wifi`; checks Unix peer credentials |
| Radio control | `hearth-wpa`, root supplicant | Controls only the Alfa, saves profiles with mode `0600` |
| IPv4/DNS | networkd, resolved, dnsmasq | WAN DHCP, DNS forwarding, trusted LAN DHCP/DNS |
| Router boundary | nftables | LAN → Alfa forwarding and IPv4 masquerade; unsolicited WAN management/forwarding dropped |

The helper uses the supplicant Unix control protocol. Wi-Fi credentials are not placed in argv, shell commands, URLs or access logs. The web process cannot open the supplicant socket directly. Both Python services have empty capability sets and restricted filesystem access. Only the supplicant startup step clears the Alfa's saved soft radio block; it does not unblock Bluetooth or configure the onboard radio.

The HTTPS service binds to `10.42.0.1:8443`, and the firewall also checks ingress on `br-lan`, the shared trusted Ethernet/AP bridge. Basic admin authentication is protected by TLS. Mutation requests require a matching Origin and custom header; no CORS is enabled. The page uses same-origin assets, no browser credential storage implemented by the app, and a restrictive content security policy.

Actual endpoints are synchronous/bounded, rather than the future operation-ID API in the broader design:

| Method/path | Behavior |
| --- | --- |
| `GET /api/status` | Sanitized adapter, connection, SAE support and IPv4 state |
| `POST /api/wifi/scan` | Wait up to 20 seconds for an Alfa scan; return deduplicated networks |
| `POST /api/wifi/connect` | Validate and begin a connection; status reports progress for up to 50 seconds |
| `POST /api/wifi/disconnect` | Disable profiles and disconnect the Alfa |

No API accepts an arbitrary interface, command, filesystem path or URL to fetch. No automatic speed tests, captive-portal probes, package downloads or internet polling are performed. Status polls are local.

## Configuration and installation

- [WAN hardware match](../config/networkd/30-hearth-wifi-wan.link.example), with the observed permanent MAC substituted privately on the Pi.
- [WAN networkd DHCP](../config/networkd/30-hearth-wifi-wan.network), metric 600, IPv4 only.
- [Supplicant starter configuration](../config/wpa/wan-wifi.conf.example), installed as `/etc/wpa_supplicant/wpa_supplicant-wan-wifi.conf`, mode `0600`. Never copy the live populated file into Git.
- [Current bridge DHCP/DNS](../config/dnsmasq/hearth-trusted-lan.conf), advertising the Pi as gateway/DNS and forwarding DNS to resolved. The [standalone wired template](../config/dnsmasq/hearth-wifi-lan.conf) remains for the earlier baseline.
- [Current bridge IPv4 firewall/NAT](../config/nftables/hearth-trusted-router.nft). The [standalone wired template](../config/nftables/hearth-wifi-router.nft) remains for the earlier baseline.
- [Forwarding settings](../config/sysctl/70-hearth-router.conf); IPv6 forwarding stays off.
- [Three systemd units](../config/systemd/), [backend source](../portal/), and [HTML/CSS/JS](../portal/index.html).

`scripts/install-portal.sh` is a targeted root installer for the existing Pi with the verified `lan-usb` baseline and `mt7921u` Alfa. Stage the repository files over SSH, then run the script on the Pi. It downloads nothing, preserves an existing admin login/certificate/saved Wi-Fi configuration, backs up the current routing/DHCP configuration, and arms a five-minute routing rollback. After fresh SSH and authenticated HTTPS access are verified, remove the backup's `pending` marker and stop `hearth-portal-rollback.timer`. The backup path is recorded in `/root/hearth-portal-current-backup`.

This is not a universal hardware installer; `install.sh --apply` remains unimplemented. Review interface ownership, subnet, country and existing firewall before using the targeted script on another machine. It uses the existing US regulatory setting. Restart/boot behavior for a disconnected Alfa uses the supplicant service's bounded restart delay; local management is independent of that radio.

## Validation and remaining field checks

Automated tests cover SSH argument boundaries, SSID/security parsing, input validation, WPA2 derivation/rollback, WPA3 capability rejection, authentication, Host/Origin/CSRF checks, request limits and API dispatch.

On the actual Pi, HTTPS certificate validation, authentication, static assets, status and an Alfa scan passed. The supplicant advertised SAE support. A real WPA3 profile for a deliberately nonexistent test SSID was accepted, timed out, removed, and left LAN HTTPS reachable. No real Wi-Fi password was used or saved during validation.

A real Chromium session loaded the page and rendered live scan results without JavaScript initialization errors. Desktop and mobile layouts were checked; mobile had no horizontal overflow. Firewall/dnsmasq syntax checks passed and services reported no failures.

Subsequent [maintenance testing](MAINTENANCE.md) verified association/DHCP on an open upstream, a one-off authorized portal acceptance, and direct HTTP/HTTPS internet access from the Pi. The session was recreated after a system-upgrade reboot without saving its profile. This did not use Playwright or implement reusable portal automation.

Successful authentication to a real WPA2/WPA3 AP, LAN-client internet forwarding/NAT and reboot recovery with a saved real profile still need field verification. They cannot be established by scanning or direct Pi internet access alone. The dashboard status deliberately continues to say internet unverified; no automatic reachability detector has been added.
