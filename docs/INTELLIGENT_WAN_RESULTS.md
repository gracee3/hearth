# Intelligent WAN and energy validation

This increment branched both workstreams from `e1f907e` and integrated them on main. The existing routing and captive-worker ownership remains in force on the Pi.

## WAN

- The selection engine computes Auto, Prefer, Pin and per-interface Disable with score confidence, eligibility, freshness, hysteresis and route intent. The advisory timer can publish `/run/hearth-wan/selection.json`. The dashboard distinguishes policy recommendation from actual forwarding. Kernel route application is still open.
- The sampler resolves Starlink's logical identity to the onboard driver, checks link/lease context, samples concurrently, and invalidates Alfa evidence across association changes. Optional certificate-validated HTTPS requires an approved fixed public IPv4 address and hostname whose server returns 204 at `/generate_204`. Pass `--target ADDRESS --https-host NAME` to the existing health installer. TLS and DNS are device/source bound. With HTTPS configured the sampler requires the target route to use the WAN's lease gateway. ICMP loss alone does not defeat successful DNS and HTTPS. Older ping/DNS-only snapshots can be displayed but do not establish policy eligibility.
- The development workstation denied user namespace creation. An isolated network namespace on the actual Pi successfully created four synthetic veth uplinks with overlapping subnets and the same gateway. The route guard accepted all four and, after one default was removed, rejected the missing route while accepting another WAN. An earlier isolated experiment showed Linux can synthesize an on-link lookup even with a device-bound socket. Requiring the lease gateway prevents using that synthetic route for the public probe. This was a route-lookup test, not an end-to-end DNS, TLS or packet-isolation test.
- A read-only Pi inventory found only Alfa connected, the Mini port without a lease, no Android or cellular interface, the SPL default via Alfa, and the trusted AP, captive control, dashboard, collector and exporter running. No public test probes or changes to the Pi's live routes, firewall or services were performed.

## Monitoring, energy and ARP

- Added optional battery fixtures, stale-input handling, a root-managed manual mode and advisory recommendations to the existing textfile collector. Temperature and available power alarms stay local. No actuator, automatic mode transition, fabricated watts or separate exporter was added.
- The Pi's APT indexes offer Debian ARM64 arpwatch 2.1a15-9. The opt-in Hearth unit is preflighted for the trusted bridge only. A Debian amd64 replay verified new-address and change reports, and fixtures verify bounded summaries without raw addresses. Live capture, stock-service suppression and persistence behavior remain gates before installation.
- The integrated suite passed 102 tests. The WAN health and policy units passed workstation systemd verification. Real probe targets, physical concurrent routing, live arpwatch and physical battery sensors were unavailable or unconfigured in this execution.

## Next field pass

Implement and test the fail-closed route reconciler with per-WAN routing tables and flow affinity in isolated namespaces, including strict pin and rollback. Verify actual packet paths, resolver selection, carrier-up outages, lease renewal, IPv6 handling, and reboot before enabling forwarding changes. Approve a probe endpoint and metered budgets, then attach the available WANs concurrently and retest through the trusted LAN. Review and stage arpwatch under the shared deployment lock only after auditing its stock Debian units. Compare energy alarms and any future battery adapter readings against physical sensors before enabling automation.
