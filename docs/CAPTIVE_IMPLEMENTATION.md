# Captive portals: detection, review and approved acceptance

This combines milestones 3–4 of [the design](CAPTIVE_PORTALS.md). The existing Python standard-library HTTPS server, vanilla JavaScript dashboard, supplicant/networkd configuration and pinned Playwright environment remain. The first supported template is a simple WatchGuard acceptance form, modeled on the supplied Samuels Public Library snapshot. The fixture contains synthetic terms, never copied provider policy, real portal URLs or credentials.

## Dashboard flow

Open `https://10.42.0.1:8443/` with the existing admin login. The **Provider portal** card checks the Alfa automatically after association/DHCP, and displays connectivity separately from Wi-Fi association. Portal checking never blocks the existing Wi-Fi controls.

When a supported acceptance page is detected, review the origin, HTTP/HTTPS transport, terms, other visible page text and proposed actions. **Approve Once** permits one bounded authentication attempt. **Approve & Remember** also saves a network-specific declarative profile for future matching acceptance. **Retry** starts fresh detection; it can reuse an existing matching remembered approval. **Cancel** stops/suppresses jobs for the current connection until Retry or a network change. Cancellation does not delete a remembered profile. Unknown forms, changed terms/origin/requirements, credential prompts, CAPTCHA, payments or external policies cannot be submitted automatically.

Provider content is always displayed as text using `textContent`, never provider HTML, iframe or a dashboard-origin document. A recognized HTTP portal can be explicitly approved, with an unencrypted-transport notice; Hearth never fills provider account secrets. Basic-auth, host allowlisting, same-origin checks, explicit request headers and request-size limits protect the existing API boundary.

## Components and privilege boundary

- `portal/server.py` forwards `/api/portal/status` and four fixed POST operations to a separate Unix socket. Existing Wi-Fi RPC remains independent.
- `captive/broker.py` implements root-owned approval storage, a single-job state machine and a peer-UID-checked local RPC socket. It accepts only fixed actions, a review ID and a fingerprint; the dashboard cannot supply URLs, scripts, interfaces, shell commands or browser selectors.
- `captive/isolation.py` creates only reserved namespace/veth/routing/firewall resources for the existing `wan-wifi` interface. The root coordinator never fetches or interprets provider HTML. It needs host network/mount privileges to create a named namespace visible to systemd; it intentionally stays in the host mount namespace. Provider content runs in a different, hardened, unprivileged process.
- `captive/worker.py` performs HTTP/HTTPS probes, rendered DOM inspection and the two permitted acceptance actions. Each job is an on-demand transient systemd service as `hearth-portal`, with fresh browser state, Chromium sandbox enabled, no capabilities, no-new-privileges, protected system/home, private temp/devices, inaccessible management secrets/approval state, 1 GiB memory, 256 tasks, 200% CPU and a 90-second deadline. Browser and driver close at completion; systemd kills the complete unit on cancellation/failure. No persistent browser process or cookies are required.
- `profiles/watchguard-acceptance-v1.json` is a versioned generic JSON template. Network-specific approval/profile JSON lives outside the repo. There is no runtime LLM, cloud service, package download, arbitrary profile JavaScript or frontend build.

The coordinator is a privileged local control boundary, not a sandbox against a compromised root administrator. Its RPC and worker output are bounded and parsed as data. Browser sandboxing and the kernel network boundary contain untrusted provider pages. A browser exploit is still a risk; maintain the pinned browser with reviewed security updates.

## WAN isolation and lifecycle

The worker sees only `lo` and `uplink` in network namespace `hearth-captive-wifi`. A veth pair connects it to the host using `169.254.231.0/30` (`hc-wifi-host`, worker `.2`). No physical WAN or LAN interface is moved, renamed or restarted.

Source routing uses reserved table/priority `10423`, containing a selected-WAN subnet route, a default through that WAN's DHCP gateway and an unreachable default. The unreachable route exists before the policy rule is installed, so a missing route cannot fall through to another WAN or the host's main default. The worker has its own read-only resolver file containing only that interface's advertised IPv4 DNS servers; it never uses the host resolver as a fallback.

A separate `inet hearth_captive` nftables table drops worker ingress to the host, all host-local destinations, trusted LAN, reserved addresses, other WAN interfaces and non-web/non-DNS traffic. Only TCP 80/443 and DNS to the selected resolvers can leave; private web destinations must belong to the selected WAN subnet. NAT uses the Alfa's existing address so the provider sees the Pi's uplink identity. Two narrowly scoped, tagged forwarding rules are added to the existing Hearth chain; no global ruleset flush or persistent base firewall rewrite occurs.

Namespace resources are created only for a bounded job and removed afterward. An ownership marker prevents cleanup from removing preexisting reserved namespace/interface/route resources. Cleanup stops the worker and disconnects the veth before removing guards/routes. The coordinator verifies network context and firewall integrity during the job; changes stop stale work. A separate worker-UID-only permit socket rechecks cancellation, network context, guard integrity and the approved fingerprint immediately before the one permitted POST. `BindsTo` stops the worker if its coordinator stops, and `ExecStopPost` removes transient networking. Abrupt power loss clears transient kernel state; the enabled coordinator reconstructs it after DHCP on boot.

The network context includes interface/index, DHCP address/subnet/gateway/DNS, supplicant network ID, SSID, BSSID and security mode. Non-UTF-8 SSIDs are conservatively unsupported in this first portal engine. Automatic checks use bounded backoff (up to five minutes); online connections are reverified every two minutes. Approval and authentication failures wait for operator Retry; there is no endless submission loop.

## Detection and independent verification

Probes run inside the same isolated worker path as the browser. Certificate-validated HTTPS must independently return the exact expected responses from both Cloudflare `generate_204` and Firefox `success.txt` to report `online`. Redirects or provider HTML are never HTTPS success. A successful button click, POST or CAPPORT response is also never connectivity proof. Two successful probes establish reachability to those endpoints; they cannot prove unrestricted access to every internet destination.

If HTTPS verification fails, a bounded HTTP 204 probe detects redirects or unexpected content. Outcomes distinguish `dns_failed`, `offline`, `degraded`, `uncertain`, review-required and failed authentication. HTTP redirects and portal requests have origin, method, count, size and time limits. Browser service workers, WebSockets, media, fonts, downloads and cross-origin resources are blocked. Responses with oversized declared bodies are rejected; total response bodies are checked against a 2 MiB job budget. Unknown-length upstream bodies can be buffered by Playwright before that check; the unit's memory/time limits remain the hard bound.

RFC 8908 CAPPORT JSON is supported for HTTPS API URLs explicitly exposed by networkctl or configured by a root administrator in `/etc/hearth/captive.json`:

```json
{"schema":1,"capport_urls":{"wan-wifi":"https://provider.example/api"}}
```

The API response must use `application/captive+json`; a captive indication and `user-portal-url` only start inspection. No HTTP CAPPORT API or guessed API URL is trusted. The current systemd/networkctl interface did not advertise a CAPPORT URL on the library connection; automatic RFC 8910 DHCP option discovery across other systemd versions remains a compatibility limitation. Ordinary HTTP detection works independently.

## Deterministic plans and renewed consent

The fixed DOM inspector examines title, visible terms/page text, form controls, names/types/static values, method/action/encoding, labels/links and unsupported fields. One visible WatchGuard form, terms region, acceptance checkbox and English Continue control are required. Textarea terms must be read-only. Additional forms, credentials, unexpected controls/hidden fields, CAPTCHA, frames, external policy links, submit overrides and action queries fail closed. The allowed mechanism is URL-encoded POST to same-origin `/wgcgi.cgi` after checking `#hsAcceptCkbId` and clicking `#hsContinueId`.

The JSON plan includes schema/template, portal origin, title, normalized terms/page text, terms and requirements hashes, a complete fingerprint, proposed actions, recognition reasons and transport. Dynamic redirect/language values are treated as template-defined navigation metadata; unknown dynamic auth fields are refused. Submitted non-hidden values must match inspected controls; only bounded known redirect/language fields can be added dynamically. The final POST is allowed once, only to the recognized same-origin path, after the coordinator permit check.

A remembered record is mode 0600 in root-owned mode-0700 `/var/lib/hearth/captive/<network-key>.json`. It contains network selectors, origin, template, terms/requirements hashes, fingerprint, actions, approval time and `auto_authenticate: true`. It is both the saved authentication profile and approval. The network key includes WAN, exact SSID, BSSID, security mode and gateway, not SSID alone. This deliberately requires new consent after AP roaming or gateway changes. It is not cryptographic authentication of an open Wi-Fi network; a sufficiently capable evil-twin attack remains possible, especially for HTTP portals.

A fresh browser re-inspects before acting. Changed normalized terms, origin/title, visible page content, form requirements, links or actions invalidate the fingerprint and require renewed approval. Unknown or disabled profiles never auto-submit. Approve Once is not persisted. To administratively revoke remembered automation, set the record's `auto_authenticate` to false (or remove that specific record); do not edit it while approving another job. New templates/recognition policies should use a new versioned ID. Credentials, cookies and live provider policy text never belong in git or logs.

## Installation, checks and rollback

Prerequisites are the existing trusted LAN/dashboard/supplicant baseline and a healthy [pinned browser installation](BROWSER_PROVISIONING.md). The feature uses already-installed Python, iproute2, nftables, networkctl, wpa_cli and systemd; it adds no APT/Python packages or downloads.

```sh
./install.sh --browser --check --identity ~/.ssh/id_ed25519_hearth admin@rpiiv.local
./install.sh --captive --plan --identity ~/.ssh/id_ed25519_hearth admin@rpiiv.local
./install.sh --captive --apply --identity ~/.ssh/id_ed25519_hearth admin@rpiiv.local
./install.sh --captive --check --identity ~/.ssh/id_ed25519_hearth admin@rpiiv.local
./install.sh --captive --rollback --identity ~/.ssh/id_ed25519_hearth admin@rpiiv.local
```

Use the existing account, key and trusted host name. Check/plan are read-only, offline local inspections: no probes, browser launches, downloads, restarts or state writes. Apply locks deployment and stages root-owned feature/dashboard files under `/opt/hearth/captive-releases/`. It validates the service and runs actual browser/JS fixtures in a `PrivateNetwork=yes` unit before activating `/opt/hearth/captive-current`. A healthy repeated apply returns `changed: false` without writes/restarts. Content/owner/mode manifests detect missing, altered or unexpected release components. Drifted owned release/deployment files are replaced; unrelated configuration and saved approvals remain untouched. Existing dashboard credentials/certificate, Wi-Fi profiles, LAN/AP/networkd and base firewall configuration are preserved.

Apply enables the new root `hearth-captive.service`, installs root-only default configuration only if absent, and creates private approval state. It updates/restarts the existing dashboard only when dashboard code/assets change; this entails a brief HTTPS process handoff, never a LAN/SSH/AP restart. Later engine-only updates leave the dashboard PID unchanged. Root-owned release metadata preserves prior dashboard assets, feature unit and active pointer for rollback. A failed activation restores them automatically. Repair of a corrupt release retains its prior recovery record instead of recording the broken version as a rollback target; corrupt prior releases are refused. Explicit rollback restores the immediately preceding deployment, including legacy dashboard on the first install, and preserves approval/configuration state. Retained releases are not automatically garbage-collected; remove only inactive releases after validating recovery.

`/run/hearth-captive/control.sock` is root:`hearth-web` 0660 and validates peer UID. The separate permit socket is root:`hearth-portal` 0660. Worker-owned private state remains `/var/lib/hearth/portals` 0700; the worker cannot read approvals, dashboard TLS/password files or supplicant control. Coordinator service logs contain lifecycle only, not credentials, request URLs or provider page contents.

## Validation and remaining scope

Run local tests with `python3 -m unittest discover -s tests -v` and `bash -n install.sh`. The deployment additionally runs synthetic Playwright fixtures using the installed ARM64 browser, including actual JavaScript checkbox enabling, approved submission, changed terms/origin, credentials/CAPTCHA/payment rejection, submission failure, all four dashboard controls and text-only rendering. Tests use mocked HTTP responses inside an offline namespace, never a live portal POST.

See [the Pi validation record](../provision/captive-observed-pi.json) for measured deployment, isolation, no-op and recovery results. Live detection and HTTPS verification are authorized diagnostics; they do not approve new terms. A current, already-authorized library session can be reported online without visiting or submitting a sign-in page. A real Samuels approval/submission test remains pending a captive session and appropriate operator approval through the dashboard.

The [Alfa manual SOCKS5 proxy and saved-approval controls](MANUAL_PROXY.md) now extend this engine with independent session lifecycles. Only the existing Alfa IPv4 WAN is wired into this implementation. IPv6, other WAN adapters, broad portal heuristics, login credentials, payments, CAPTCHA, externally linked terms, cross-origin resources and nonstandard ports are intentionally unsupported. This feature reports verified status; it does not add a multi-WAN admission/routing pool. The initial Alfa stage of SOCKS fallback is implemented; other WANs and broader routing integration remain pending. Subsequent live authentication must retain explicit or previously remembered matching consent.

Upstream references: [Playwright request interception and service workers](https://playwright.dev/python/docs/network), [systemd namespace and bind-mount settings](https://www.freedesktop.org/software/systemd/man/latest/systemd.exec.html).
