# Alfa manual authentication proxy

Milestone 5 initially supports only the existing Alfa IPv4 WAN. It adds a standard-library Python SOCKS5 TCP CONNECT proxy, explicitly started and time limited, and dashboard management of saved portal approvals. It reuses the captive engine's namespace/routing/firewall implementation with separate resources. Automatic Playwright detection and approved authentication remain available.

The existing library session was not deliberately invalidated. Validation used its already-authorized internet connection, synthetic offline fixtures and simulated context changes. No live portal acceptance or credential submission was performed. A real sign-in remains conditional on a naturally captive session and operator authorization.

## Use a manual session

1. Open **https://10.42.0.1:8443/** with the existing admin login. Under **Temporary Alfa browser proxy**, choose 5, 15 or 30 minutes and click **Start manual session**. Wait for the connection instructions.
2. On the laptop, open an authenticated SSH local forward. Use your existing Pi SSH account and trusted key, for example:

   ```sh
   ssh -N -i ~/.ssh/id_ed25519_hearth \
     -o StrictHostKeyChecking=yes -o ExitOnForwardFailure=yes \
     -L 127.0.0.1:1081:/run/hearth-manual-access/proxy.sock \
     admin@rpiiv.local
   ```

   Substitute your existing SSH username. Keep this terminal running. The laptop listener is localhost-only. The remote endpoint is a Unix socket; there is no Pi TCP SOCKS listener and no namespace-IP forwarding target that could fall through host routing after teardown. Do not replace this with `ssh -D`: dynamic forwarding would use the SSH host's routing rather than the isolated proxy.
3. Use a **dedicated browser profile** configured for SOCKS5 at `127.0.0.1:1081`, with **DNS through the SOCKS proxy** enabled. Disable secure DNS and direct-connection fallback in that profile. Keep the normal browser profile for the Hearth dashboard. Do not use the profile for unrelated browsing or large downloads.
4. Open `http://neverssl.com/` in that profile to reach the provider's redirect, then inspect and accept terms yourself. Provider account/password, payment or CAPTCHA interactions stay in that browser; Hearth neither automates nor records them. A site incompatible with the proxy's IPv4/port restrictions needs a separately reviewed approach.
5. Click **Verify connectivity**. The Pi independently checks the expected responses of two certificate-validated HTTPS sites through the manual namespace; a clicked form/button is not proof of internet access. The automatic portal card has its own state: use **Retry** there to refresh a prior pending review after manual login.
6. Click **Stop proxy**, then close the SSH tunnel and dedicated browser. Expiry also closes existing connections and removes the endpoint. Closing SSH alone does not stop the server-side timer; it remains available to the allowed SSH user until Stop/expiry.

The proxy prevents fallback on the Pi. Laptop browser configuration remains a separate boundary: software that ignores the proxy or uses a direct/DNS fallback can use the laptop's other connections. Configure the dedicated profile accordingly; this feature does not change laptop-wide routing or browser policy.

## Access and consent management

The SOCKS handshake uses method 0 within an authenticated SSH forward. Before reading a SOCKS byte, the Unix listener checks Linux `SO_PEERCRED`: only root or configured SSH-user UIDs can use it. Other local service accounts are denied even though the socket is filesystem-visible. LAN/WAN clients cannot reach this Unix endpoint directly.

`/etc/hearth/captive.json` remains root-only mode 0600. Installation adds `manual_ssh_uids` only when absent, initialized to the invoking sudo user's numeric UID (`SUDO_UID`, or root for a direct-root install). Existing CAPPORT and user settings are retained. To authorize another SSH account, obtain its UID with `id -u USER`, stop existing manual sessions, and update the root-owned list:

```json
{"schema":1,"capport_urls":{},"manual_ssh_uids":[1000]}
```

The number is illustrative; use the actual Pi account UID. A configuration change applies to new sessions. SSH authentication/host-key verification and the peer UID check are both required for normal remote access. The account used to log in to the HTTPS dashboard is independent of the OS SSH account. Existing SSH forwarding settings already permitted TCP/Unix forwarding on the validated Pi; installation does not edit or restart sshd.

**Remembered portal approvals** displays saved network/origin/enabled status. **View** shows the saved terms and approval time. **Disable** retains the profile while setting `auto_authenticate: false`; **Forget** removes that network-specific record. Matching in-flight automatic permission is cancelled and automatic retry is suppressed until operator Retry or a network change, so a stale job cannot submit using revoked consent. Other networks' approvals and manual sessions are unaffected. Manual browsing or a successful manual verification never creates a remembered approval. Review again through the normal workflow to remember new/changed terms.

Approval listing is bounded to 100 metadata records per response; full terms are fetched separately for the selected record. Files remain root-only under `/var/lib/hearth/captive`. Nothing stores provider browser credentials, cookies, SOCKS traffic or destination logs. The manually used laptop browser profile may retain provider session data; protect or clear that profile as appropriate.

## Isolation and lifecycle

The default browser module keeps its existing names, table and semantics. `manual_isolation.py` creates an independent instance of `isolation.py` with these reserved resources:

| Resource | Automatic browser | Manual proxy |
| --- | --- | --- |
| Namespace | `hearth-captive-wifi` | `hearth-manual-wifi` |
| Host veth | `hc-wifi-host` | `hm-wifi-host` |
| Worker source/subnet | `169.254.231.2`, `.231.0/30` | `169.254.232.2`, `.232.0/30` |
| Route table/priority | `10423` | `10424` |
| nftables table/tag | `hearth_captive`, `hearth-captive-owned` | `hearth_manual`, `hearth-manual-owned` |
| Process user | `hearth-portal` | `hearth-proxy` |
| Main transient unit | `hearth-captive-job.service` | `hearth-manual-proxy.service` |
| Resolver runtime | `/run/hearth-captive/` | `/run/hearth-captive/manual/` |

The coordinator accepts fixed authenticated dashboard actions; the dashboard cannot select another interface, root command, URL, socket path or deadline. A manual session pins the same complete observed WAN context used by the captive worker: interface/index, SSID/BSSID/security, supplicant network ID, DHCP address/subnet/gateway/DNS and optional CAPPORT URL. A changed context or firewall signature stops the session. Tests simulated such a change without reconfiguring the real library interface.

The manual process sees only its own loopback and `uplink`. Source policy routing contains an unreachable default before its rule is activated, preventing fallback to main/other WAN routes if the selected route disappears. DNS servers are mounted from this WAN's context. A mounted NSS configuration explicitly uses `hosts: files dns`, avoiding host resolver-service plugins and their possible cross-WAN DNS paths. Address resolution uses AF_INET and the resulting literal addresses are validated before connecting; any prohibited address in a mixed answer rejects the request.

Both the application and kernel boundary deny Hearth management, loopback, link-local, reserved/multicast addresses, host-local addresses and private web destinations outside the selected WAN subnet. The proxy additionally rejects the Pi's WAN address. The selected provider subnet is allowed for its gateway/portal web service. DNS egress is restricted to that WAN's advertised resolvers. Only TCP ports 80/443 are relayed; BIND, UDP ASSOCIATE, IPv6 and other ports are rejected. There is no HTTP parsing or guessed portal submission in the relay.

The SSH connection reaches a filesystem socket across the network-namespace boundary. Its traffic is not forwarded into any host management service; all outbound web connections originate inside the manual namespace. `/run/hearth-manual-access` is owned by `hearth-proxy` and managed by systemd. The socket is mode 0666 with a mandatory kernel peer-UID check, and the parent directory is mode 0755. It disappears when the unit ends, so a stale SSH forward fails locally without an IP/DNS routing fallback.

A session is explicitly started, never boot-restored or extended by traffic. There is one manual session per Alfa, at most 16 simultaneous clients, bounded 64 KiB relay buffers per direction, a 64 MiB aggregate transfer budget, 5-second handshake/connect timeouts and a 60-second connection idle timeout. DNS inherits bounded resolver timeouts. A monotonic session deadline, supervisor checks and systemd `RuntimeMaxSec` bound its lifetime; existing connections close on expiry, stop, failure, context change or coordinator stop. Large/metered downloads are not the intended use.

The unprivileged `hearth-proxy` system account has no home or login shell. Transient services have no capabilities, no-new-privileges, protected system/home, private temp/devices, inaccessible management credentials/approvals, 128 MiB memory, 64 tasks, 50% CPU and a three-second stop timeout. The proxy's only host-shared writable system path is its transient socket directory. Its independent verification unit runs the existing HTTPS verifier in the same manual namespace; it has no browser dependency and a maximum 30-second unit deadline. Stale verification generations/results are discarded.

Automatic cancellation/retry affects only the Playwright job. Manual stop affects only manual proxy/verification units. Deployment/rollback stops the coordinator, which stops both kinds of jobs and removes their transient networking. Cleanup disconnects each owned veth before removing guards and routes. The existing LAN/AP/WPA/networkd and SSH services are not reconfigured or restarted.

## Install, verify and recover

Use the existing optional installer; there are no new APT/pip packages or downloads:

```sh
./install.sh --captive --plan --identity ~/.ssh/id_ed25519_hearth admin@rpiiv.local
./install.sh --captive --apply --identity ~/.ssh/id_ed25519_hearth admin@rpiiv.local
./install.sh --captive --check --identity ~/.ssh/id_ed25519_hearth admin@rpiiv.local
./install.sh --captive --rollback --identity ~/.ssh/id_ed25519_hearth admin@rpiiv.local
```

Apply checks/creates the restricted proxy account, adds the SSH UID default only if missing, stages all proxy/broker/UI/isolation code in the existing content/owner/mode manifest scheme, and runs the browser/UI fixture plus an unprivileged, private-network proxy protocol fixture before activation. No proxy session starts merely because the capability is installed. Existing approvals, admin credentials, Wi-Fi profiles and browser pins remain intact. An unchanged apply performs no writes/restarts and preserves an active manual connection.

A changed deployment or rollback intentionally terminates manual sessions before switching code. A prior release's verified manifest is required for rollback. Restoring code does not recreate a manual session. Restricted service accounts and root user configuration remain for repeatable reinstallation; they do not create a listener. Installer check/plan are read-only and launch no probes/services. Engine-only updates keep the dashboard PID; dashboard asset changes require the existing brief HTTPS process handoff.

Local tests: `python3 -m unittest discover -s tests -v` and `bash -n install.sh`. `captive/proxy_fixture.py` is also independently runnable with workstation Python and only synthetic loopback networking. The installer executes it as `hearth-proxy` in `PrivateNetwork=yes` with writable private temp storage. The pinned Playwright fixture exercises new dashboard start/stop/verify and approval view/disable/forget controls alongside all existing cases.

See [the recorded Pi results](../provision/manual-proxy-observed-pi.json) for actual SSH Unix forwarding, concurrent HTTPS, kernel denial, DNS/route failure, expiry, cancellation, simulated WAN change, rollback, preserved state and active-session repeat-apply checks. The broader [captive architecture](CAPTIVE_IMPLEMENTATION.md) remains the baseline. The merged [wave 1 telemetry/WAN work](GUEST_NETWORK_WAVE_1.md), including its health dashboard/API, is preserved; optional telemetry/DNS/QoS services remain opt-in and were not activated by this milestone.

Remaining scope: real provider sign-in when naturally captive and explicitly authorized; other WAN adapters; IPv6, nonstandard web ports, UDP; automatic conversion of manual browser activity into profiles; and multi-WAN admission/routing integration. Browser configuration on the laptop is outside the Pi enforcement boundary.

Browser setup references: [Firefox SOCKS proxy DNS settings](https://firefox-admin-docs.mozilla.org/reference/policies/proxy/), [Chromium SOCKS/DNS configuration](https://www.chromium.org/developers/design-documents/network-stack/socks-proxy/).

Protocol and forwarding references: [SOCKS5, RFC 1928](https://www.rfc-editor.org/rfc/rfc1928), [OpenSSH local TCP/Unix-socket forwarding](https://man.openbsd.org/ssh#L).
