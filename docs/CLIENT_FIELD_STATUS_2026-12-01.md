# Latitude client field status — 2026-12-01

## Latest update: Hearth with WARP

The user supplied another full run while on Hearth, with address `10.42.0.165/24`. Public IPv4 and IPv6 routes use `CloudflareWARP` table 65743, and global/tunnel DNS uses `127.0.2.2` and `127.0.2.3`. Wi-Fi link DNS remains `10.42.0.1`. Although `warp-cli status` still prompts for terms acceptance, the route output demonstrates public tunnel routing. These results do not establish that the direct Pi WAN captive/interception issue has been resolved.

| Check | Latest user-supplied result |
| --- | --- |
| Gateway ICMP | 3/3 replies; average 4.827 ms |
| Local system resolver | `getent ahostsv4 hearth.home.arpa` failed, exit 2 |
| Direct Hearth UDP/TCP DNS | Both returned `10.42.0.1` |
| Captive HTTP | HTTP 204 over the active public route |
| Cloudflare IPv4/IPv6 HTTPS | Both HTTP 200 with verified TLS |
| Debian, Ubuntu and GitHub HTTPS | HTTP 200 with verified TLS |
| npm registry HTTPS | HTTP 200; timeout after 7 seconds, 8,617,894 of 20,255,296 bytes received |
| npm OpenSSL follow-up | Verification OK, peer `*.npmjs.org`; no certificate failure |
| ChatGPT | Not included in this supplied run; now added to the script for subsequent runs |

The npm failure is a bounded full-response transfer timeout, not the prior Fireware certificate failure. The large registry metadata response makes this probe sensitive to transfer speed. System local-name failure despite successful direct DNS suggests resolver selection or WARP DNS interaction; confirm split DNS before changing configuration. Repeat matching public probes with WARP off in a coordinated test to isolate the Pi's direct WAN behavior, and compare local system resolution with and without the tunnel. Preserve TLS verification.

The agent's separate attempted rerun immediately before this supplied output observed SPL addressing (`172.17.1.24`) with WARP routes, so it is not counted as a Hearth retest. The table above records the user's explicit Hearth output.

Handoff to the ThinkPad T14 agent managing the Raspberry Pi over trusted Ethernet. Observations below come from the Latitude; no live Pi state was inspected. Times are America/New_York. The user restored direct SPL Wi-Fi after Hearth did not provide usable connectivity. Leave that client connection in place pending coordinated retesting.

## Direct SPL baseline

`python2 scripts/client-check.py` could not run because Python 2 is absent. The script requires Python 3; `python3 scripts/client-check.py` completed.

| Check | Result |
| --- | --- |
| Client path | `SPL Public wifi`, interface `wlp0s20f3`; IPv4 default gateway on SPL |
| Captive HTTP | HTTP 204 |
| Verified public IPv4 HTTPS | Cloudflare, Debian archive, Ubuntu archive, npm registry and GitHub all HTTP 200 |
| Hearth gateway/local DNS | Unreachable/unresolved on direct SPL, expected for this path |
| IPv6 | No public IPv6 route; optional probe failed |
| WARP | CLI status requested terms acceptance; tunnel state was not established by that check |

The script exited 1 because Hearth local DNS checks failed on the direct SPL path. This is not evidence of a public HTTPS failure. No certificate verification bypass or trust-store change was used. Native APT/npm downloads were not tested.

## Hearth connection evidence

NetworkManager and wpa_supplicant journals confirm:

- At 14:59:45, WPA key negotiation completed using CCMP and association to Hearth succeeded on 2437 MHz (channel 6).
- At 14:59:46, DHCP assigned `10.42.0.165`; NetworkManager selected Hearth for default IPv4 routing and DNS and reported activation successful.
- Association remained until the user initiated the return to SPL at 15:02:33. The journal shows a locally requested disconnect, not an AP authentication failure.
- An earlier attempt at 14:46 also completed authentication and obtained the same DHCP address.

The user initially reported unusable connectivity through Hearth. The agent session did not complete a client-check run on Hearth before the interruption. The subsequent user-run local check below confirms local connectivity; public forwarding, public DNS resolution, TLS and the Pi's selected WAN remain unverified. NetworkManager's CONNECTED_GLOBAL label is not sufficient evidence that those application probes pass.

The saved client profile uses automatic IPv4, permits a default route and accepts DHCP DNS. This does not establish which options were actually supplied in the Hearth lease.

## User-run Hearth local check

The user rejoined Hearth and supplied the output of `python3 scripts/client-check.py --local-only` in this session. All required local DNS checks passed, as did gateway ICMP:

| Check | Observed result |
| --- | --- |
| Client address | `10.42.0.165/24` on `wlp0s20f3` |
| Route to Pi | `10.42.0.1` directly through `wlp0s20f3` |
| Public IPv4 route | `1.1.1.1` via `10.42.0.1` (route selection only; no public traffic probe) |
| Link DNS | `10.42.0.1` |
| Gateway ICMP | 3/3 replies, 0% loss; min/avg/max 4.701/8.491/14.994 ms |
| System resolver | `hearth.home.arpa` resolves to `10.42.0.1` |
| Direct UDP DNS | `hearth.home.arpa` returns `10.42.0.1` |
| Direct TCP DNS | `hearth.home.arpa` returns `10.42.0.1` |
| Optional IPv6 | No public IPv6 route |
| Optional WARP status | Terms-acceptance prompt; status unavailable |

This verifies Wi-Fi client association, addressing, local gateway reachability and local DNS service. It does not test public DNS recursion, NAT/forwarding, captive status or public HTTPS. Focus the next investigation on those layers; there is no demonstrated local Wi-Fi/DHCP/DNS-name failure in this run. No full Hearth client-check result has yet been supplied.

## Next checks from trusted Ethernet

**Update: the full Hearth run below now confirms HTTP redirection and WatchGuard certificate substitution. Prioritize the Pi's upstream captive/authorization state and compare the same probes directly on the Pi.**

1. Record the Pi's actual selected WAN, route and captive-portal status; test verified public HTTPS directly from the Pi. Compare that with the successful direct SPL baseline.
2. Test public DNS resolution through the Pi separately from the now-verified local DNS name. Correlate the client lease with dnsmasq and inspect upstream resolver errors if public resolution fails.
3. Inspect IPv4 forwarding, the active nftables forwarding/NAT rules and counters for `br-lan` to the actual WAN. Separate a Pi upstream failure from a client forwarding failure before proposing changes.
4. During a coordinated client retest, run the full `python3 scripts/client-check.py` on Hearth. The local-only run has passed. Capture the first failing public probe and compare it with the same probe directly on the Pi. Preserve trusted Ethernet management throughout.

No router settings, credentials, trust stores, APT configuration or client profile settings were changed during this investigation. The only network action was activating the existing Hearth profile; the user subsequently restored SPL.

## Follow-up on direct SPL

After returning to SPL, a repository fetch failed with `Could not resolve hostname github.com: Temporary failure in name resolution`. This is a later observation than the successful baseline and means direct SPL DNS may also be intermittent; it does not establish the cause of the Hearth issue.

## User-run full Hearth check: public TLS failure confirmed

The user subsequently supplied a full `python3 scripts/client-check.py` run on Hearth. Address `10.42.0.165/24`, gateway and DNS `10.42.0.1`, local name resolution and direct UDP/TCP local DNS all passed again. Gateway ICMP returned 3/3 replies, 0% loss, average 5.387 ms.

| Public probe | Result through Hearth |
| --- | --- |
| Captive HTTP | HTTP 302 instead of expected 204; redirect destination was not captured |
| Cloudflare IPv4 HTTPS | curl exit 60: certificate subject `Fireware web CA` does not match `www.cloudflare.com` |
| Debian archive HTTPS | Same hostname mismatch for `deb.debian.org` |
| Ubuntu archive HTTPS | Same hostname mismatch for `archive.ubuntu.com` |
| npm registry HTTPS | Same hostname mismatch for `registry.npmjs.org` |
| GitHub HTTPS | Same hostname mismatch for `github.com` |
| OpenSSL evidence for every HTTPS host above | `depth=0 O=WatchGuard, OU=Fireware, CN=Fireware web CA`; verification error 18, self-signed certificate |
| Optional IPv6 | No public IPv6 route |
| Optional WARP | Status unavailable: terms-acceptance prompt |

Representative diagnostic excerpt supplied by the user:

```text
[Captive HTTP]
HTTP 302
FAIL: expected HTTP 204

[Public HTTPS IPv4]
curl: (60) SSL: certificate subject name 'Fireware web CA' does not match target hostname 'www.cloudflare.com'

[TLS evidence (verification required)]
Connecting to 104.16.123.96
depth=0 O=WatchGuard, OU=Fireware, CN=Fireware web CA
verify error:num=18:self-signed certificate
```

All five tested public HTTPS destinations failed in the same way. Direct SPL previously returned HTTP 204 and verified HTTP 200 for these same services. Public hostname resolution and TCP connectivity progressed far enough to receive certificates on Hearth; this is now a confirmed TLS validation failure along that path, beyond the working local LAN.

The combined redirect and WatchGuard certificate evidence suggests an upstream captive portal or interception/filtering policy affecting Hearth's WAN identity. This is an inference, not a confirmed portal diagnosis: the Pi's current WAN, redirect destination and authorization state were not observed from this client. It is not evidence that the Pi's dashboard certificate causes public HTTPS failures. The user suspects SPL is blocking services including ChatGPT; ChatGPT itself was not probed, and these results demonstrate a broader failure across all tested HTTPS services rather than a confirmed service-specific block.

For the ThinkPad T14 agent on trusted LAN:

1. Identify the Pi's actual WAN and capture the captive HTTP redirect location without following or submitting it. Keep any token-bearing URLs out of committed logs.
2. Run the same verified HTTPS probes directly on the Pi over that WAN. Inspect Hearth's existing captive detection/approval status and determine whether its upstream session needs authorized sign-in. Direct laptop SPL authorization may differ from the Pi's WAN session.
3. If a portal requires acceptance, use the existing reviewed Hearth captive flow under the applicable authorization; then repeat the public checks from both Pi and Latitude. Do not disable certificate/hostname verification or install the presented Fireware certificate as a workaround.
4. If the same certificate persists after valid sign-in, compare another supported WAN and take the evidence to the SPL operator. Investigate service-specific restrictions only after ordinary verified HTTPS works.
