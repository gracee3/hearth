# Pi agent handoff: production DNS filtering

## Priority and observed symptom
An iPhone connected to Hearth still displays ads. Repository review found trusted LAN dnsmasq forwarding to 127.0.0.53 and AdGuard Home implemented only as a loopback lab with no external filters. Live Pi state is not yet verified. See TELEMETRY_DNS.md, dns/stage.py, dns/policy.py and config/dnsmasq/hearth-trusted-lan.conf.

## Execute on Pi
1. Inspect current checkout, local changes, active services, listeners, DHCP leases, routes, nftables and resolver configuration. Confirm actual DNS path with UDP/TCP queries from a trusted client. Preserve existing local modifications and management access.
2. Review pinned ARM64 AdGuard archive and verify digest using existing tooling. Review HaGeZi Multi NORMAL list and its resource requirements; cache the last known good list, avoid unnecessary downloads on metered WAN. Verify real ARM64 execution and filtering in loopback before cutover. Do not enable family categories or query logging by default.
3. Implement production provisioning with plan/apply/check/rollback, managed file hashes, deployment locking, persistent systemd service and idempotent no-op repeat apply. Integrate with existing installer conventions. Keep credentials out of Git and restrict administrative UI to trusted access.
4. Stage validated AdGuard DNS on 10.42.0.1:53 (UDP/TCP), upstream 127.0.0.53:53, no resolver loop. Keep dnsmasq authoritative for DHCP with port=0; preserve router/DNS options, local hearth.home.arpa record and any existing local names. Preserve captive worker's separate resolver and WAN switching. Snapshot exact prior state; use timed rollback or equivalent independent recovery if cutover fails. Do not interrupt SSH/dashboard access.
5. Validate normal DNS, blocked fixture and real ad domain, local dashboard record, DHCP renewals, WAN failover, captive authentication, restart/reboot and rollback. Test from actual trusted LAN clients, not just Pi loopback. Verify iPhone automatic DNS; test Private Relay separately with operator consent. DNS cannot reliably block first-party ads or encrypted DNS bypass.
6. After baseline works, implement scoped trusted-LAN plaintext DNS enforcement for TCP/UDP 53, excluding router-originated and captive worker traffic; review IPv6 behavior and avoid blanket HTTPS blocking. Make enforcement configurable and test rollback. Do not silently disable client privacy features.
7. Add dashboard status, filter health/age, aggregate query and blocked counters, and Prometheus metrics without domain or device identifiers by default. Keep per-client exceptions opt-in; document limitations of private MAC/IP changes.

## Acceptance and reporting
- Trusted client receives Hearth DNS and known blocked domains return expected blocked response; ordinary domains and local dashboard resolve.
- Existing SSH, DHCP, dashboard, captive resolver and WAN routing remain healthy.
- Repeated apply is unchanged; failure restores previous working DNS; reboot persists configuration.
- Add automated tests and update installation, maintenance and DNS documentation. Commit implementation and report commit SHA, actual Pi deployment state, commands/results, remaining field tests, and any blockers. Do not claim iPhone validation without a real client test. If WAN is unavailable or unsafe to cut over, leave production DNS intact and report staged progress.
