# WAN health sampling and static CAKE groundwork

The health sampler provides IPv4 observations and an advisory priority decision. It leaves the main routing table, trusted LAN, firewall, DHCP, dashboard and Alfa captive namespace under their existing owners. No guest forwarding is enabled. There are no new relay listeners or port allocations.

| Interface | Adapter | Advisory priority | Reserved future table and rule priority |
| --- | --- | --- | --- |
| wan-sat | Starlink Mini, onboard Ethernet after hardware matching | 1 | 10430 |
| wan-wifi | Alfa, current station | 2 | 10431 |
| wan-cell | Nighthawk MR6500 USB | 3 | 10432 |
| wan-phone | Android USB | 4 | 10433 |

The reservation doesn't install any rules or tables. Existing captive plumbing retains table and priority 10423. WAN names are explicit identities. No generic USB driver or Ethernet match is made because it could claim the trusted USB LAN. Assign and test matches on the actual adapters before activating DHCP on any of the three new WAN names.

The sampler reads carrier, DHCPv4 address, main-table IPv4 default and per-link resolver via networkd. It declines overlapping trusted, guest, household-policy or link-local subnets. It sends two numeric IPv4 ICMP probes with iputils bound to the WAN device and a direct UDP A query for example.com to the first IPv4 resolver in the lease context. The DNS socket is bound to the WAN device and DHCP source before connect. Both operations can fail when the current main table lacks a usable route on that device. The sampler never retries through another interface or the host DNS stub. Filtered ICMP, truncation or suppressed DNS will lead to an unhealthy decision even when other traffic is possible. ICMP plus DNS cannot prove access through a captive portal, so this advisory never authorizes forwarding.

Two consecutive successful samples mark a link online and three consecutive failures mark it offline. A changed lease resets hysteresis and invalidates in-flight samples. Missing links are immediately absent. Samples older than 45 seconds reset hysteresis. The service runs with only the raw network capability in its bounding set and rotates an atomic JSON snapshot in tmpfs. It has no routes to reconcile on rollback.

## Offline operation

Run from the repository on a test host. Set `HEARTH_WAN_PROBE_IPV4` to an operator-selected public unicast IPv4 address whose operator permits the probe traffic.

```sh
python3 -B -m wan.health --target "$HEARTH_WAN_PROBE_IPV4"
python3 -B -m qos.preflight wan-wifi --upload-bps 10000000 --download-bps 50000000
python3 -m unittest discover -s tests -p 'test_wan_health.py'
systemd-analyze verify config/systemd/hearth-wan-health.service config/systemd/hearth-wan-health.timer
```

The example shaping rates demonstrate the input format. Determine production rates from measurements. The candidate units expect the repository module at `/opt/hearth/wan/health.py` and the target in `/etc/hearth/wan-health.env`. They are opt-in artifacts. To stop a trial, run `systemctl disable --now hearth-wan-health.timer`, then `systemctl stop hearth-wan-health.service`; remove its owned runtime snapshot and any staged candidate unit, module and environment files if retiring the trial. Capture and preserve any earlier unit contents before installing a changed version. Use the existing deployment lock on the Pi.

Snapshot contract at `/run/hearth-wan/status.json` has `version: 1`, Unix seconds in `sampled_at`, advisory `active` WAN or null, and `wans` keyed by the four fixed interface names. Each record has `state` (absent, unconfigured, unknown, online or offline), `rtt_seconds` and `packet_loss_ratio` as nullable numbers. Lease fingerprint and streak support local hysteresis and are internal fields. Telemetry must treat stale snapshots as unavailable and use sysfs for interface byte counters.

## Static shaping proposal

The proposal checks loaded modules, built-in metadata and module availability using sysfs, modules.builtin and kmod. Module availability indicates discoverability for the running kernel. Loading the modules, creating an IFB, attaching CAKE to the Pi interfaces and inspecting preexisting qdisc ownership are field tests. Each proposed IFB uses a fixed WAN-specific name. Egress proposes NAT-aware source-host fairness and ingress proposes destination-host fairness on the IFB. Both use best effort and clear DSCP. NAT lookup behavior on the IFB and hardware offload interactions require measurement. A CAKE rate alone provides no hard bandwidth reservation.

Before activation, record the actual `tc -j qdisc show` and `tc -j filter show` outputs, interface MTUs, idle/loaded RTT, throughput, CPU and throttling. Measure each direction independently and then concurrently. Future apply must own and remove only its qdisc/filter/IFB objects, refuse replacement of a foreign qdisc and restore the pre-change state on failure. The proposal has no apply action.

## Results and remaining gates

The offline development host reported no managed WANs and published no network changes. Debian-style systemd unit verification and five unit tests passed, covering hysteresis, unplug, lease changes, DNS socket binding and transaction rejection, priority, expiry of observations and plan-only shaping. The development host detected CAKE and IFB as available via module metadata. The kernel denied network namespace creation in this execution, so cross-interface negative tests and actual traffic failover were unavailable. The Pi's kernel capabilities and hardware remain unverified by these commands.

Milestone 5 remains open for adapter identity and simultaneous operation, explicit per-WAN route tables with terminal unreachable routes, forwarding/NAT integration, trusted-client failover, and authenticated expiring per-WAN SOCKS fallback. Field-test DHCP resolver isolation under missing routes and overlap, unplug/replug, recovery, IP renewal and captive interoperability. Reverify SSH and dashboard reachability from the trusted LAN with each WAN unplugged. Milestone 8 remains open for on-Pi capability checks, baseline and candidate measurement, transactional apply and rollback.
