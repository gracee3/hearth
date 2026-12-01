# Latitude client field status — 2026-12-01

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

1. Record the Pi's actual selected WAN, route and captive-portal status; test verified public HTTPS directly from the Pi. Compare that with the successful direct SPL baseline.
2. Test public DNS resolution through the Pi separately from the now-verified local DNS name. Correlate the client lease with dnsmasq and inspect upstream resolver errors if public resolution fails.
3. Inspect IPv4 forwarding, the active nftables forwarding/NAT rules and counters for `br-lan` to the actual WAN. Separate a Pi upstream failure from a client forwarding failure before proposing changes.
4. During a coordinated client retest, run the full `python3 scripts/client-check.py` on Hearth. The local-only run has passed. Capture the first failing public probe and compare it with the same probe directly on the Pi. Preserve trusted Ethernet management throughout.

No router settings, credentials, trust stores, APT configuration or client profile settings were changed during this investigation. The only network action was activating the existing Hearth profile; the user subsequently restored SPL.

## Follow-up on direct SPL

After returning to SPL, a repository fetch failed with `Could not resolve hostname github.com: Temporary failure in name resolution`. This is a later observation than the successful baseline and means direct SPL DNS may also be intermittent; it does not establish the cause of the Hearth issue.
