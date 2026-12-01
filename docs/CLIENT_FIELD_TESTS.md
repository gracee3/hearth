# Hearth client field tests

Latest client handoff: [2026-12-01 Latitude observations for the ThinkPad T14 agent](CLIENT_FIELD_STATUS_2026-12-01.md).

Use the Dell Latitude as the client and keep a separate trusted Ethernet session for Pi management. Start with the Dell on Hearth Wi-Fi only, with client VPNs off. Confirm the Pi's actual uplink in the dashboard, at `https://10.42.0.1:8443/`. A Dell on Hearth uses the Pi as its gateway. SPL is the Pi's upstream through Alfa when selected.

## Handoff for the Dell Codex agent

> Work from this checkout on the Dell. Follow this guide and run the client checks on the existing Hearth connection. Record the interface, default route, DNS, current Pi uplink if visible and the first failing layer. Reproduce the exact failing apt or Codex host with normal TLS verification. Compare with a known-good network if available. Keep live router settings, trust stores and APT configuration as-is during diagnosis. Return a redacted result matrix and a proposed fix for each confirmed issue.

Run with Python 3. The script uses available Linux tools and reports missing ones, so it can start even while APT is broken. Keep raw logs local because route output and TLS errors can reveal addresses or hostnames.

```bash
python3 scripts/client-check.py --local-only
python3 scripts/client-check.py
python3 scripts/client-check.py --https-url https://example.org/path
```

Replace the example URL with the exact failing public HTTPS URL stripped of credentials, query and fragment. The script sends small GETs and discards bodies, uses no explicit proxy, and keeps certificate verification enabled. HTTP redirects are reported as status codes and left unfollowed. This makes the direct path comparable across networks. Native tools can follow redirects and honor configured proxies, so exercise those separately. The IPv6 probe is informational. Review skips and optional checks even if the script exits zero. Expect gateway and DNS at `10.42.0.1`, local DNS returning `10.42.0.1`, and captive-check HTTP status 204. A DNS reply with SERVFAIL or an unexpected address counts as a field failure.

The default probes include `https://chatgpt.com/`. An HTTP 403 or browser challenge with valid TLS does not by itself establish a library block; compare browser access and the same probe on another path. This GET does not verify login, chat requests or streaming. Active WARP routing still applies despite curl's proxy bypass; label those results as tunneled rather than direct Hearth WAN tests.

## Fireware Web CA and package downloads

Capture the exact hostname and command, whether HTTP was redirected, the certificate subject and issuer if available, and the validation error. A Fireware issuer or wrong-host certificate is evidence of a certificate presented along the path. Compare the same hostname on a known-good uplink. Check the Dell clock, configured proxy settings, DNS answers, SPL portal status and whether the error affects all HTTPS or only certain destinations. Report proxy presence without reporting credentials. If the portal is pending, complete the authorized sign-in through Hearth's captive flow and retest. If the certificate remains wrong after sign-in and the alternate uplink works, take the comparison to the upstream operator. Keep hostname and peer verification enabled and keep unknown CAs out of the trust store.

Use APT's actual error to identify the mirror and repository path. Generic Debian and Ubuntu checks do not cover third-party sources, APT proxy settings or signed metadata. With permission to refresh package indexes, run the usual `sudo apt-get update` and record failed sources and signature or certificate errors. With an already cached package index, `apt-get download PACKAGE` in a scratch directory checks the package transfer without installing it. For npm, `npm view @openai/codex version` checks native registry access. `npm pack @openai/codex` in a scratch directory checks tarball retrieval without installing Codex. Check the exact distribution URL if Codex was installed another way.

## Field matrix

Record pass, fail, skip or unavailable for each row. Include which client path and uplink were used, and keep observations separate from hypotheses.

| Area | Try on the Dell |
| --- | --- |
| Wi-Fi and DHCP | Join Hearth, check lease, gateway and DNS, then reconnect and recheck. Compare trusted Ethernet when available. |
| Local access | Resolve the dashboard name over system DNS and direct UDP/TCP DNS, open the dashboard with its expected certificate, and verify authorized SSH if credentials exist. |
| Portal lifecycle | Compare before and after authorized sign-in when the portal naturally requires it. Record HTTP status, verified HTTPS and recovery. |
| Address families | Check IPv4 and IPv6 independently. Compare behavior with and without any client tunnel. |
| Downloads and uploads | Exercise signed APT metadata, a small package, native npm, a public Git HTTPS operation and a small upload to an authorized destination. |
| Web and app traffic | Normal browsing, a WebSocket app, HTTP/3 where the browser reports it, and a short voice/video call. Record protocol fallback and stalls. |
| Performance | Measure idle and loaded ping to the Pi and a permitted Internet target. Compare modest download and upload rates, loss and latency using identical endpoints. Get agreement on traffic budget before sustained transfers on SPL or metered WANs. |
| WARP | Repeat the same checks with Dell WARP on. Check Cloudflare trace, DNS, local access and what happens after disconnect. |
| Filtering and isolation | When configured, check one allowed and one intentionally blocked hostname, local resolution, any client exception, and expected access or denial to the known dashboard from each network. |
| WAN recovery | With a wired operator present and during an agreed test window, test alternate WANs and controlled interruption. Check new flows, established flows, DNS recovery and wired management access. |

Change one variable per run. Use the same Dell, probes and endpoints for Hearth over SPL, Hearth over another supported WAN, and a known-good direct connection. An optional direct SPL run, if permitted, helps distinguish an upstream issue from a Hearth forwarding issue.
