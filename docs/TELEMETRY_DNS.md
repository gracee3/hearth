# Wave 1 telemetry and household DNS

## Telemetry

The collector runs as a separate unprivileged service and samples every 15 seconds. It publishes a bounded status document and Prometheus textfile atomically under `/run/hearth-telemetry/`. Both outputs are volatile. The collector reads interface byte counters from sysfs, Wi-Fi association and RSSI from `iw`, and Pi temperature and current throttling from sysfs and `vcgencmd` where readable. It consumes version 1 WAN health snapshots with a maximum age of 45 seconds. Missing devices invalidate a previous good health result immediately. When a measurement is unavailable its time series is omitted. Prometheus `rate()` handles resets of monotonic byte counters. The dashboard authenticates its status endpoint separately from the metrics listener.

Run these commands from a checkout on the Pi.

```sh
python3 telemetry/provision.py plan
sudo python3 telemetry/provision.py apply
python3 telemetry/provision.py check
sudo python3 telemetry/provision.py rollback
```

Apply verifies staged units, serializes with captive deployment using `/opt/hearth/.captive-deploy.lock`, and restores prior managed files and service activity on failure. The manifest records file hashes to detect unmanaged or locally edited files. A converged apply leaves managed bytes and service processes in place. Rollback disables and removes the managed units and collector, including the optional exporter.

Use `--with-exporter` with plan, apply and check to include the optional Hearth Node Exporter unit. Review the actual Debian ARM64 package and its package-manager transaction first. The installer uses the packaged `/usr/bin/prometheus-node-exporter`. It performs no package installation. The package's default service must be disabled or persistently masked and stopped before enabling the Hearth unit. The Hearth service binds IPv4 `10.42.0.1:9100` and uses systemd address filtering for `10.42.0.0/24`. The existing firewall permits new connections on `br-lan` and drops other ingress to that port. Confirm these controls on the Pi, including when the trusted bridge address or interface disappears. Keep external scraping on the trusted LAN. Examples are in `monitoring/`.

Offline checks cover atomic publication, malformed or stale health data, missing versus zero counters, bounded labels and omission of private identifiers. The collector service passes local systemd verification. The available package cache is Ubuntu amd64 and cannot establish Pi Debian package availability. Exporter bind/reboot, upstream reachability to the scraper, Pi thermal command access, captive portal metrics and device resource use remain field checks. Portal state remains visible through the established dashboard endpoint. Sysfs counters reflect interface totals. They do not identify per-device usage.

## Household DNS staging

Existing trusted production DNS and DHCP use dnsmasq, serving the dashboard's `hearth.home.arpa` record and forwarding to the resolved stub. Provider login runs in a separate captive worker namespace with a dedicated resolver. Household staging leaves both paths intact.

```sh
python3 dns/policy.py dns/household.example.json
```

The compiler emits a local dashboard record, optional private `home.arpa` names, explicit blocked domains and domain exceptions for trusted client IPs. Review generated rules before loading them into AdGuard Home's custom DNS rules. Use reserved client IPv4 addresses if applying IP-specific policy and treat those addresses as policy selectors. Start with one reviewed conservative list such as HaGeZi Multi NORMAL, optionally add a reviewed threat list after checking overlap, and keep SafeSearch and family categories opt-in per client. Keep query logging off during staging. DNS policies cover DNS lookups and have limited visibility into client-side encrypted DNS or direct IP connections.

### Loopback lab

`dns/adguard.lock.json` pins the official v1.0.0 Linux ARM64 archive for the Pi and the equivalent amd64 archive for desktop checks. Download the appropriate archive from its release URL to a trusted local path, then verify its size and SHA-256 before extraction. The lab renderer uses config schema 35, local-only DNS and an authenticated loopback UI, an explicitly selected IPv4 loopback upstream, no fallback resolver, DHCP disabled, query logging disabled, and a 4 MiB DNS cache. It uses only the compiled custom rules until a blocklist is reviewed and selected. [AdGuard Home v1.0.0 release](https://github.com/AdguardTeam/AdGuardHome/releases/tag/v1.0.0)

Run as an unprivileged user. Keep the lab directory and operator-supplied bcrypt hash file private. Use an independent DNS fixture for offline checks or the on-device resolved stub for a Pi loopback test. The lab listeners use 1053 and 13000 by default. If either port is occupied, choose other unprivileged lab ports.

```sh
umask 077
lab="$(mktemp -d)"
mkdir "$lab/state"
python3 dns/stage.py verify-archive linux_arm64 "$archive" &&
    tar -xzf "$archive" -C "$lab"
python3 dns/stage.py render dns/household.example.json "$bcrypt_hash_file" \
    --upstream 127.0.0.53:53 > "$lab/state/AdGuardHome.yaml"
"$lab/AdGuardHome/AdGuardHome" --no-check-update --check-config \
    -w "$lab/state" -c "$lab/state/AdGuardHome.yaml"
"$lab/AdGuardHome/AdGuardHome" --no-check-update \
    -w "$lab/state" -c "$lab/state/AdGuardHome.yaml"
```

Proceed after each command succeeds. Run DNS checks in a separate shell using `dig @127.0.0.1 -p 1053 hearth.home.arpa`. Stop the foreground daemon to roll back the lab. Its configuration and cache statistics stay in its private directory, which can be discarded after testing. Never register this foreground profile as the production DNS service.

Offline fixtures cover pin integrity, configuration boundaries and policy compilation. The official v1.0.0 amd64 daemon accepted the rendered configuration and returned NXDOMAIN for a blocked fixture domain, resolved a local name over UDP and TCP, served a repeated allowed query after one upstream request, required authentication on the statistics endpoint, returned SERVFAIL for a new query after the loopback fixture stopped, and continued resolving the local name during that outage. The ARM64 archive matched its official digest and contained an AArch64 executable. The ARM64 daemon was not run during these offline checks.

### Production cutover gate

Verify per-client exemptions and optional SafeSearch with real client source addresses, reviewed list behavior, statistics, and service failure and rollback from the trusted LAN before activation. Keep dnsmasq authoritative for DHCP and stage its DNS-only disable with `port=0` alongside a validated AdGuard Home bind to `10.42.0.1:53`. Verify that the resolved stub and worker resolver remain reachable and that AdGuard's upstream does not point back at itself. Disable the AdGuard listener and restore the exact prior dnsmasq configuration if activation fails. [AdGuard rule syntax](https://adguard-dns.io/kb/general/dns-filtering-syntax/) · [AdGuard Home configuration](https://github.com/AdguardTeam/AdGuardHome/wiki/Configuration)
