# Local Wi-Fi dashboard

The dashboard is installed on the existing Pi at **https://10.42.0.1:8443/** over either trusted USB Ethernet or the onboard **Hearth** Wi-Fi hotspot. Both use the [same trusted LAN bridge](TRUSTED_LAN.md). The admin page is not reachable through the Alfa WAN.

## Use it

1. Connect by USB Ethernet using the `hearth-lan` profile, or join **Hearth** Wi-Fi using the separate hotspot password documented in [the trusted LAN guide](TRUSTED_LAN.md).
2. Open the dashboard. It uses a self-signed certificate generated on this Pi; verify/accept the local certificate exception on first use.
3. Log in as `admin`. The generated password is in `/etc/hearth/portal/admin-password` on the Pi, readable by root and the web service. The provisioning laptop also has a private copy in `~/.local/state/hearth/portal-login.txt`, and the public certificate in `portal-server.crt` beside it. None are committed.
4. Click **Scan networks**, choose an SSID, confirm the security mode, enter its password, and connect. Hidden SSIDs can be entered manually.
5. Wait for Wi-Fi association and an IPv4 address, then check **Provider portal** for independent HTTPS connectivity verification or terms requiring review.

For a recognized simple acceptance portal, review the origin, terms and proposed actions, then choose **Approve Once** or **Approve & Remember**. This uses the Pi’s isolated Alfa path regardless of other laptop connections. Unknown portals and account/CAPTCHA/payment flows require manual assistance; The [temporary manual proxy](MANUAL_PROXY.md) provides operator-driven fallback. The dashboard never embeds provider HTML or collects provider account credentials.

The laptop profile now accepts the Pi's DHCP gateway/DNS at route metric 700 and DNS priority 200. The current Wi-Fi internet route at metric 600 remains preferred while connected; when that Wi-Fi connection is removed, the wired Hearth route is available. The Pi itself still needs an Alfa upstream connection before it can supply internet.

## Supported scope

- WPA2 Personal (RSN/PSK), WPA3 Personal (SAE), and open Wi-Fi.
- Passwords of 8–63 UTF-8 bytes without control characters for the two Personal modes. Raw 64-character PSKs and shorter SAE-only passwords are not supported by this first form.
- Scanned SSID identity is preserved as bytes; display names are rendered as text, including unusual characters. Hidden/manual SSIDs use UTF-8 and must fit 32 bytes.
- Enterprise/EAP, WEP and OWE are not implemented. Unsupported scan entries are labelled and disabled.
- Bounded manual scans, signal/band/security display, connection state, IPv4 address and disconnect.
- Saved profiles persist only after association and IPv4 acquisition. WPA2 passwords are derived to PSKs; SAE secrets must be retained in the root-only supplicant configuration. The current profile and at most one previous profile are retained. A failed attempt is removed and the previously active profile is reselected if available.
- Disconnect disables saved profiles and persists that state. Reboot does not silently undo an explicit disconnect.

The initial backend uses the Python standard library already installed in Raspberry Pi OS. It needs no pip modules, frontend tooling, desktop, Node.js or downloaded framework. The optional captive engine uses the separate pinned Playwright environment; the dashboard backend remains Python.

## Components and trust boundary

| Component | Service/user | Role |
| --- | --- | --- |
| HTTPS frontend | `hearth-portal`, unprivileged `hearth-web` | Serves local assets, authenticates admin, validates Host/Origin and bounded JSON requests |
| Local helper | `hearth-wifi`, unprivileged `hearth-wifi` | Validates a fixed set of operations on `wan-wifi`; checks Unix peer credentials |
| Portal coordinator | `hearth-captive`, root | Fixed local RPC, private approvals and transient WAN-only job plumbing |
| Browser job | transient `hearth-captive-job`, unprivileged `hearth-portal` | Bounded probes, DOM inspection and approved acceptance in a separate namespace |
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
| `GET /api/portal/status` | Current detection/verification, review text and proposed actions |
| `POST /api/portal/approve-once` | One attempt bound to review ID and fingerprint |
| `POST /api/portal/approve-remember` | Save a network-specific matching profile and approve one attempt |
| `POST /api/portal/retry` / `cancel` | Restart detection or suppress/cancel current-network jobs |
| `GET /api/portal/manual` | Manual session status, expiry, SSH instructions and verification |
| `POST /api/portal/manual/start` / `stop` / `verify` | Explicit timed proxy session, teardown or independent HTTPS check |
| `GET /api/portal/approvals` | Bounded saved-approval metadata list |
| `POST /api/portal/approvals/view` / `disable` / `forget` | View terms, revoke automatic matching acceptance or remove the profile |

No API accepts an arbitrary interface, command, filesystem path or URL to fetch. The optional captive coordinator performs small bounded WAN-specific probes and periodic HTTPS verification. Dashboard status polls themselves are local; no speed tests or package downloads occur.

## Configuration and installation

- [WAN hardware match](../config/networkd/30-hearth-wifi-wan.link.example), with the observed permanent MAC substituted privately on the Pi.
- [WAN networkd DHCP](../config/networkd/30-hearth-wifi-wan.network), metric 600, IPv4 only.
- [Supplicant starter configuration](../config/wpa/wan-wifi.conf.example), installed as `/etc/wpa_supplicant/wpa_supplicant-wan-wifi.conf`, mode `0600`. Never copy the live populated file into Git.
- [Current bridge DHCP/DNS](../config/dnsmasq/hearth-trusted-lan.conf), advertising the Pi as gateway/DNS and forwarding DNS to resolved. The [standalone wired template](../config/dnsmasq/hearth-wifi-lan.conf) remains for the earlier baseline.
- [Current bridge IPv4 firewall/NAT](../config/nftables/hearth-trusted-router.nft). The [standalone wired template](../config/nftables/hearth-wifi-router.nft) remains for the earlier baseline.
- [Forwarding settings](../config/sysctl/70-hearth-router.conf); IPv6 forwarding stays off.
- [Systemd units](../config/systemd/), [backend source](../portal/), and [HTML/CSS/JS](../portal/index.html).

`scripts/install-portal.sh` is a targeted root installer for the existing Pi with the verified `lan-usb` baseline and `mt7921u` Alfa. Stage the repository files over SSH, then run the script on the Pi. It downloads nothing, preserves an existing admin login/certificate/saved Wi-Fi configuration, backs up the current routing/DHCP configuration, and arms a five-minute routing rollback. After fresh SSH and authenticated HTTPS access are verified, remove the backup's `pending` marker and stop `hearth-portal-rollback.timer`. The backup path is recorded in `/root/hearth-portal-current-backup`.

This is not a universal hardware installer; `install.sh --apply` remains unimplemented. Review interface ownership, subnet, country and existing firewall before using the targeted script on another machine. It uses the existing US regulatory setting. Restart/boot behavior for a disconnected Alfa uses the supplicant service's bounded restart delay; local management is independent of that radio.

## Validation and remaining field checks

Automated tests cover SSH argument boundaries, SSID/security parsing, input validation, WPA2 derivation/rollback, WPA3 capability rejection, authentication, Host/Origin/CSRF checks, request limits and API dispatch.

On the actual Pi, HTTPS certificate validation, authentication, static assets, status and an Alfa scan passed. The supplicant advertised SAE support. A real WPA3 profile for a deliberately nonexistent test SSID was accepted, timed out, removed, and left LAN HTTPS reachable. No real Wi-Fi password was used or saved during validation.

A real Chromium session loaded the page and rendered live scan results without JavaScript initialization errors. Desktop and mobile layouts were checked; mobile had no horizontal overflow. Firewall/dnsmasq syntax checks passed and services reported no failures.

Subsequent [maintenance testing](MAINTENANCE.md) verified association/DHCP on an open upstream, a one-off authorized portal acceptance, and direct HTTP/HTTPS internet access from the Pi. The session was recreated after a system-upgrade reboot without saving its profile. This did not use Playwright or implement reusable portal automation.

Successful authentication to a real WPA2/WPA3 AP, LAN-client internet forwarding/NAT and reboot recovery with a saved real profile still need field verification. They cannot be established by scanning or direct Pi internet access alone. Wi-Fi association remains separate from internet verification; the Provider portal card now reports the independent isolated detector’s result.

## Captive portal review

The Provider portal card now detects and verifies the Alfa uplink independently, displays plain-text terms/actions, and offers Approve Once, Approve & Remember, Retry and Cancel. Simple recognized WatchGuard acceptance is supported, with renewed review for changed terms, origin or requirements. See [the operating and implementation guide](CAPTIVE_IMPLEMENTATION.md). Use `install.sh --captive` for idempotent feature upgrades; the targeted baseline installer above remains for the earlier radio/LAN bootstrap. The manual proxy and remembered-approval controls are now available; see [their guide](MANUAL_PROXY.md).

## Manual authentication and saved approvals

The manual session card starts a 5/15/30-minute Alfa SOCKS5 web proxy through an authenticated SSH Unix-socket forward, shows expiry, and offers Stop and Verify connectivity. Manual sessions are independent of automatic jobs. Saved consent has View, Disable and Forget controls; revocation cancels matching in-flight automatic permission without ending the provider or manual session. See [operation and account access setup](MANUAL_PROXY.md).

## Local credential changes

The admin password and trusted AP passphrase are separate. To rotate the dashboard password today, use wired SSH, edit `/etc/hearth/portal/admin-password` with `sudoedit`, retain its existing ownership and permissions, then run `sudo systemctl restart hearth-portal`. Verify the new login from a private browser window before closing SSH. Replace any separately saved local credential copy if you use it for scripts. Dashboard rotation does not restart the access point.

The baseline AP installer derives the WPA2 key from `/etc/hearth/trusted-wifi-password` and the fixed SSID `Hearth`, then writes `/etc/hostapd/hearth.conf`. An SSID change requires rebuilding the derived key with the new SSID even if the passphrase stays the same. The current installer does not expose an SSID setting. Avoid making ad hoc SSID changes in the generated file because a later baseline reinstall can overwrite them. Restarting `hearth-ap` disconnects Wi-Fi clients. Keep wired SSH available during any AP change. There is currently no dashboard credential editor.

The read-only **Settings** section lists the management endpoints, interface roles and saved Alfa connections. See [Settings and planned configuration transactions](SETTINGS.md).
