# Guest network wave 1

Wave 1 started from `efd10a6`. Networking/QoS and telemetry/DNS were developed in separate worktrees. Integration used a third checkout so in-progress work in the original checkout could continue.

## Implementation status

| Milestone | Delivered in wave 1 | Still open |
| --- | --- | --- |
| 5 | Four WAN identities, bound ICMP and lease DNS sampling, hotplug awareness, hysteresis, read-only readiness checks, and a forwarding design | Other adapter matching, multi-WAN routing/NAT and real failover; Alfa manual SOCKS is now delivered separately (see below) |
| 6 | Atomic volatile telemetry, authenticated dashboard summary, opt-in collector and Node Exporter lifecycle, example Prometheus and Grafana configurations | Pi baseline and resource measurements, WAN scrape denial, restart/reboot validation, and captive-state metrics |
| 7 | Household DNS policy compiler and staged AdGuard Home cutover and rollback procedure | Pinned ARM64 release, reviewed blocklist, and live cache, filtering, failure, and rollback tests |
| 8 | Read-only CAKE/IFB preflight and static shaping proposal | Pi capability and latency tests, activation, and rollback |

See [WAN health and QoS](WAN_HEALTH_QOS.md) and [telemetry and DNS](TELEMETRY_DNS.md) for ownership, dependencies, commands and field gates. The existing base installer dispatch, routing rules, DHCP and captive automation retain their current configuration.

## Offline results

- All 60 Python tests passed. The integration fixture passed an advisory WAN health sample through the textfile collector and dashboard API.
- The WAN timer/service and telemetry collector passed systemd verification. Node Exporter binary validation was unavailable on the development host, where the executable is absent.
- The DNS example rendered and Grafana JSON parsed. The WAN plan reported all four managed interfaces absent. The QoS plan confirmed that activation was disabled.

## Dashboard integration

The trusted HTTPS dashboard reads version 1 of `/run/hearth-telemetry/status.json` via the authenticated `GET /api/network/status` endpoint. The response includes the sample timestamp, the four fixed WAN states, the WAN preferred by the probes if available, and temperature. The dashboard treats samples older than 90 seconds as stale. The endpoint works independently of the Wi-Fi and captive local control sockets. Existing portal installers already package the dashboard assets and server.

## Deployment observations

The following observations describe the earlier wave-1 attempt; [verified access was subsequently restored using the existing `emmy` account](INSTALL.md#verified-access-from-the-current-provisioning-laptop). The Pi hostname resolved to the trusted gateway at `10.42.0.1`. The existing dashboard answered HTTPS with HTTP 401 on an unauthenticated request. SSH reached the host using its known hostname but rejected the Hearth key for both documented account names. The numeric address lacked a trusted host-key entry. No Pi services, routes, packages, or firewall settings were changed. An unprivileged network namespace attempt on the integration workstation failed at the UID mapping step.

The development host ran Python 3.14.4, Linux 7.0.0-42-generic, systemd 259, and iproute2 6.19.0. The CAKE preflight found module metadata for both CAKE and IFB on this host. The browser smoke test used Chromium 154 and synthetic loopback HTTP fixtures.

Debian trixie lists Node Exporter 1.9.0-1+b4 for ARM64. The Pi's installed version and package candidate remain unverified. See [Debian's ARM64 package entry](https://packages.debian.org/trixie/arm64/prometheus-node-exporter).

## Field validation

1. Restore verified SSH access and record the Pi's live route, DHCP, DNS listener, dashboard and captive baseline before changing any services.
2. Validate the telemetry listener from the trusted LAN and verify that it is inaccessible from each WAN. Compare dashboard state, counters, association and sample age with the Pi's read-only tools.
3. Exercise each available WAN separately, then test overlapping WANs, hotplug, captive transitions, DNS and route isolation, and forced failures. Check that SSH, dashboard and captive automation survive. Test SOCKS authentication, expiry and WAN loss once the per-WAN transport is ready.
4. Stage DNS alongside the existing service, check local names and household exceptions, then simulate failure and recover the original DNS path. Verify that captive namespace resolution still uses the provider resolver.
5. Verify CAKE and IFB on the Pi and measure idle and loaded latency, CPU, and throughput before choosing rates. Test both directions and measure after rollback.

### Read-only Pi follow-up

SSH succeeded as `emmy` over the wired trusted LAN with the existing Hearth key and `HostKeyAlias=rpiiv.local`. Passwordless sudo worked. The dashboard, Wi-Fi controller, captive coordinator, and dnsmasq were all active. The Pi runs kernel `6.18.60+rpt-rpi-v8`; on-disk CAKE and IFB modules were found, and the Alfa reported a `noqueue` root qdisc. Its interface counters, temperature, and Wi-Fi association were available to a one-shot collector run streamed over SSH. Only the Alfa among the four managed WAN identities was present. The Pi reported Node Exporter candidate `1.9.0-1+b4`, with no package installed or TCP listener on port 9100. This pass left Pi services and laptop Wi-Fi in place while coordinating deployment ownership.

## Subsequent Alfa manual proxy milestone

The [Alfa SOCKS5 implementation](MANUAL_PROXY.md) subsequently verified SSH Unix-socket access with the existing administrative account, isolated remote DNS/HTTPS, expiry, cancellation, simulated context changes, denied destinations, rollback and no-op apply on the Pi. It preserves this wave's dashboard health summary and optional telemetry API. It does not activate telemetry, household DNS, QoS, new WAN adapters or routing selection, and it does not close their field gates. Its isolated manual table/priority is 10424, separate from captive 10423 and the reserved future WAN tables 10430–10433.

### Collector activation after handoff

After the manual-proxy deployment at `01c2df6`, all 75 Python tests passed in the integration worktree. Over wired SSH, the collector-only plan, apply, check, and unchanged repeat apply succeeded. The authenticated dashboard returned a fresh sample and the existing captive endpoint reported verified online connectivity. The collector reported Alfa association, RSSI, interface counters, and Pi temperature. Its process RSS was about 12.6 MiB after reapply. Rollback removed the runtime snapshot and left the dashboard, Wi-Fi controller, captive coordinator, and dnsmasq active. Reapply restored the collector and passed check. It is enabled for boot. No reboot was performed.

The collector was enabled without Node Exporter or a WAN probe target. The package installation and LAN-only listener test, independent WAN failover, AdGuard Home cutover, and CAKE activation remain open. No changes were made to Pi routes, DNS, firewall, or laptop Wi-Fi.

### Node Exporter activation

Debian trixie ARM64 package `prometheus-node-exporter=1.9.0-1+b4` was installed from the Debian HTTPS package archive. The apt simulation showed one install and zero upgrades or removals. The 3,984,952-byte package matched SHA-256 `1717bb967ca111dda6ce39c12d1da934cef37045a68905fa67e3150e9b65df1e` in the Pi's authenticated apt metadata. The package service was persistently masked before package configuration, and port 9100 stayed closed until the Hearth unit started. No recommended packages were installed.

The live socket was bound to `10.42.0.1:9100`. A scrape over trusted wired Ethernet returned the WAN byte counters and Wi-Fi association, and `node_textfile_scrape_error` was zero. A connection to the Alfa WAN address from the laptop's SPL Wi-Fi timed out. That result covers the tested path and may also reflect AP peer isolation. The Pi's existing input chain drops new WAN TCP connections, and the Hearth unit allows the trusted source subnet via systemd. A dedicated WAN-side negative ingress test and reboot test remain pending. The exporter used about 18.9 MiB RSS in the observed process.

Apply, check, unchanged repeat apply, rollback, and reapply with the exporter succeeded. Rollback closed port 9100 and left the existing dashboard, Wi-Fi controller, captive coordinator, and dnsmasq active. The final state has both Hearth telemetry units enabled, with the packaged stock service masked. The feature's rollback removes its managed units and collector. The Debian package and its stock service mask remain installed so the package's default listener cannot start as a side effect of rollback.
