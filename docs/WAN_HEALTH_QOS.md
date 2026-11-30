# WAN health sampling and static CAKE groundwork

The health sampler provides IPv4 observations and an advisory priority decision. It leaves the main routing table, trusted LAN, firewall, DHCP, dashboard and Alfa captive namespace under their existing owners. No guest forwarding is enabled. There are no new relay listeners or port allocations.

| Interface | Adapter | Advisory priority | Reserved future table and rule priority |
| --- | --- | --- | --- |
| wan-sat | Starlink Mini, onboard Ethernet after hardware matching | 1 | 10430 |
| wan-wifi | Alfa, current station | 2 | 10431 |
| wan-cell | Nighthawk MR6500 USB | 3 | 10432 |
| wan-phone | Android USB | 4 | 10433 |

The reservation doesn't install any rules or tables. Existing captive plumbing retains table and priority 10423; the [Alfa manual proxy](MANUAL_PROXY.md) reserves 10424 with its own namespace, source subnet and guard. WAN names are explicit identities. No generic USB driver or Ethernet match is made because it could claim the trusted USB LAN. Assign and test matches on the actual adapters before activating DHCP on any of the three new WAN names.

The sampler reads carrier, DHCPv4 address, main-table IPv4 default and per-link resolver via networkd. It declines overlapping trusted, guest, household-policy or link-local subnets. It sends two numeric IPv4 ICMP probes with iputils bound to the WAN device and a direct UDP A query for example.com to the first IPv4 resolver in the lease context. The DNS socket is bound to the WAN device and DHCP source before connect. Both operations can fail when the current main table lacks a usable route on that device. The sampler never retries through another interface or the host DNS stub. Filtered ICMP, truncation or suppressed DNS will lead to an unhealthy decision even when other traffic is possible. ICMP plus DNS cannot prove access through a captive portal, so this advisory never authorizes forwarding.

Two consecutive successful samples mark a link online and three consecutive failures mark it offline. A changed lease resets hysteresis and invalidates in-flight samples. Missing links are immediately absent. Samples older than 45 seconds reset hysteresis. The service runs with only the raw network capability in its bounding set and rotates an atomic JSON snapshot in tmpfs. It has no routes to reconcile on rollback.

## Offline operation

Run from the repository on a test host. Set `HEARTH_WAN_PROBE_IPV4` to an operator-selected public unicast IPv4 address whose operator permits the probe traffic.

```sh
python3 -B -m wan.health --plan
python3 -B -m wan.health --target "$HEARTH_WAN_PROBE_IPV4"
python3 -B -m qos.preflight wan-wifi --upload-bps 10000000 --download-bps 50000000
python3 -m unittest discover -s tests -p 'test_wan_health.py'
systemd-analyze verify config/systemd/hearth-wan-health.service config/systemd/hearth-wan-health.timer
```

The example shaping rates demonstrate the input format. Determine production rates from measurements.

## Optional Pi provisioning

Run from a trusted checkout copied to the Pi. Choose a public IPv4 probe target whose operator permits the traffic.

```sh
python3 -B scripts/provision-wan-health.py plan --target "$HEARTH_WAN_PROBE_IPV4"
sudo python3 -B scripts/provision-wan-health.py apply --target "$HEARTH_WAN_PROBE_IPV4"
python3 -B scripts/provision-wan-health.py check
sudo python3 -B scripts/provision-wan-health.py rollback
```

Plan and check read deployment state. Apply checks that native tools already exist, refuses unmanaged unit paths, verifies staged systemd units, runs an initial sample and enables the timer after successful snapshot validation. A valid all-absent snapshot passes. Identical healthy apply performs no file changes or service restarts. The feature lock serializes apply and rollback at `/opt/hearth/.wan-health-deploy.lock`. Schedule Pi changes serially with other agents.

The sampler code, target and ownership manifest live in `/opt/hearth/wan-health`; units live in `/etc/systemd/system`. The manifest records SHA-256 digests. Failed activation removes newly installed owned files after stopping the sampler. Explicit rollback stops both units, clears sampler runtime state and removes its owned files. Roll back and reapply to change the target or update the installed package. Resolve ownership conflicts or drift manually before retrying. The installer has no route, firewall, DNS, interface or package operations.

Snapshot contract at `/run/hearth-wan/status.json` has `version: 1`, Unix seconds in `sampled_at`, advisory `active` WAN or null, and `wans` keyed by the four fixed interface names. Each record has `state` (absent, unconfigured, unknown, online or offline), `rtt_seconds` and `packet_loss_ratio` as nullable numbers. Lease fingerprint and streak support local hysteresis and are internal fields. Telemetry must treat stale snapshots as unavailable and use sysfs for interface byte counters.

## Static shaping proposal

The proposal checks loaded modules, built-in metadata and module availability using sysfs, modules.builtin and kmod. Module availability indicates discoverability for the running kernel. Loading the modules, creating an IFB, attaching CAKE to the Pi interfaces and inspecting preexisting qdisc ownership are field tests. Each proposed IFB uses a fixed WAN-specific name. Egress proposes NAT-aware source-host fairness and ingress proposes destination-host fairness on the IFB. Both use best effort and clear DSCP. NAT lookup behavior on the IFB and hardware offload interactions require measurement. A CAKE rate alone provides no hard bandwidth reservation.

Before activation, record the actual `tc -j qdisc show` and `tc -j filter show` outputs, interface MTUs, idle/loaded RTT, throughput, CPU and throttling. Measure each direction independently and then concurrently. Future apply must own and remove only its qdisc/filter/IFB objects, refuse replacement of a foreign qdisc and restore the pre-change state on failure. The proposal has no apply action.

## Results and remaining gates

The offline development host reported no managed WANs and published no network changes. Debian-style systemd unit verification and five unit tests passed, covering hysteresis, unplug, lease changes, DNS socket binding and transaction rejection, priority, expiry of observations and plan-only shaping. The development host detected CAKE and IFB as available via module metadata. The kernel denied network namespace creation in this execution, so cross-interface negative tests and actual traffic failover were unavailable. The Pi's kernel capabilities and hardware remain unverified by these commands.

The authenticated, expiring Alfa manual proxy is now implemented and Pi-tested separately; see [its record](MANUAL_PROXY.md). Milestone 5 remains open for the other adapters and their identity and simultaneous operation, explicit per-WAN route tables with terminal unreachable routes, forwarding/NAT integration, trusted-client failover, and authenticated expiring SOCKS fallback on the other WANs. Field-test DHCP resolver isolation under missing routes and overlap, unplug/replug, recovery, IP renewal and captive interoperability. Reverify SSH and dashboard reachability from the trusted LAN with each WAN unplugged. Milestone 8 remains open for on-Pi capability checks, baseline and candidate measurement, transactional apply and rollback.

## Proposed route, NAT and proxy ownership

The following transition requires integrated namespace tests before an installer can activate it. Keep the first on-Pi trial on Alfa only and retain the existing provisioning fallback and all local routes in table 255.

- Have networkd manage each adapter's IPv4 lease and install that lease's on-link/default routes into the assigned WAN table. Give each WAN table a permanent lower-precedence unreachable default so an absent DHCP default cannot fall through to another policy table or main. Reject overlapping WAN leases until their L3 domains can be separated. Keep operator access and local DHCP, DNS and SSH separate from the trusted-client forwarding selector.
- Route bound probe and proxy namespace veth traffic by dedicated ingress-interface rules to the appropriate WAN table. Give each probe/proxy link its own name, source prefix, egress guard, permitted DNS endpoints and source validation. Keep captive table 10423 and its namespace untouched. Existing host-bound probes can be retired once these namespace checks are available. Do not publish a proxy when its WAN table or guard is missing.
- A trusted-client selector should match IPv4 ingress from `br-lan` and the trusted source subnet, with local routes checked first and a terminal unreachable rule after the selector. Reserve its priority separately after checking the live rule inventory. Keep management and unrelated host traffic outside this selector. Existing `inet hearth` and `ip hearth_nat` remain the installer-owned LAN filtering and NAT tables. Their explicit allows and masquerade rules need coordinated changes before any new egress is reachable. An early generation-specific guard can reject a missing selection, wrong egress or wrong source before forwarding reaches the shared chains. Do not add a second permissive forwarding path that bypasses the existing default-drop chain.
- Stage and validate owned rules and tables under the deployment lock. During a switch, clear the guard's selected WAN first, update and read back the selector, verify selected route and matching NAT, then publish the new egress to the guard. Cross-subsystem operations are sequential, so an interrupted transition should leave forwarding blocked while the trusted LAN stays reachable. Expire selection when health goes stale or supervision stops. Validate old NAT mappings cannot escape through the new uplink. A previous-WAN flow must remain pinned to its old isolated WAN or fail and reconnect. Merely changing the default route would retain conntrack/NAT state and is insufficient. Use bounded, owned objects and verify an A→B→A switch with established flows before field activation.
- Bind fallback SOCKS sessions to one explicit WAN, with destination selection and DNS performed in the same isolated data path. Authenticate access (the Alfa implementation uses SSH plus Unix peer-UID checks), with expiration enforced for new requests and established sockets, peer limits, restricted listener access and no fallback to host routing. Default unavailable on hot-unplug and restart. Run the service without network administration privileges. Test denied LAN, loopback, link-local and management access, credential mismatch, expiry and missing route before enabling any listener.

Every applied rule, table, lease configuration and service must have a known prior owner or predecessor before activation. On failure, restore the previous known-good selector and rules while the new guard is closed. Remove only objects created by the feature after readback and verify the operator's wired SSH and dashboard access.
