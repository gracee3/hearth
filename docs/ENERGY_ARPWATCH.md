# Energy telemetry and trusted ARP observation

## Energy

The existing collector publishes `energy` in its version 1 JSON snapshot and emits energy series through the existing Node Exporter textfile. It continues to publish top-level temperature and current throttling for existing consumers. An unavailable sensor or stale sample omits the relevant numerical series. No battery estimate is derived from voltage. The existing sysfs thermal reading remains in use. Firmware `get_throttled` yields current and since-boot throttling and undervoltage flags when readable. Otherwise the Pi's `rpi_volt` hardware monitor can provide a current low-voltage alarm.

To select a manual mode, set one line in the root-owned, readable `/etc/hearth/energy-mode`. Supported values are `full`, `normal`, `conservation`, `critical`, `offline` and `recovery`. Missing config defaults to normal. Invalid config is reported and also defaults to normal. The collector sees mode changes on its next sample without a restart. These modes currently describe operator intent and do not change routes, switch off devices, or stop services.

A future battery adapter can atomically publish a root-managed, collector-readable `/run/hearth-energy/battery.json`. The fixture schema is:

```json
{"version":1,"sampled_at":1760000000,"source":"fixture","soc_percent":27.5,"charging":false}
```

Use Unix seconds for the sample time. Readings expire after 120 seconds. A battery adapter still needs verification against physical sensors. Current recommendations are instantaneous and informational. At or below 15 percent the recommendation is critical, at or below 30 it is conservation, and a charging battery at or above 40 indicates recovery. Before any automatic transition, add noise and recovery dwell tests and an explicit opt-in. No voltage/current/watts or power control is inferred from those readings.

Continue using `telemetry/provision.py` for plan, apply, check and rollback. Its managed-file manifest now includes `energy.py`. The mode and optional runtime adapter input are operator files outside that manifest.

## Device observation

Run `python3 monitoring/arpwatch/preflight.py` on the deployment host. This is read-only and checks the trusted bridge, binary, local APT candidate and service state. Debian trixie provides ARM64 arpwatch 2.1a15-9 with both a stock service and an instance template. Preview the package transaction and verify the stock units are blocked from starting before any package installation. [Debian package](https://packages.debian.org/trixie/arpwatch) · [ARM64 contents](https://packages.debian.org/trixie/arm64/arpwatch/filelist)

The opt-in `monitoring/arpwatch/hearth-arpwatch.service` assumes the distro binary and `br-lan`. It captures only on that bridge without promiscuous mode and suppresses mail. The foreground process reports to the local journal, with service rate limiting. The observation database has private runtime permissions and a bounded file size. The unit uses a dynamic account and only the raw-network capability. No WAN or guest bridge is selected. On a test host with the package installed and the stock service disabled, stage and verify the unit with `systemd-analyze verify`. Then start the Hearth unit for a bounded trial, inspect its journal as an authorized administrator, and stop it to retire the trial. Before leaving it enabled, verify restart behavior, journal retention and representative new, changed and duplicate pairs. The runtime database does not survive a reboot.

ARP pairs are observations. They do not establish an identity or imply an attack, and IPv6 neighbor discovery is separate. Private addresses stay in the local journal and database. Authorized operators can run `sudo python3 monitoring/arpwatch/events.py` for a bounded, address-free aggregate of the most recent 256 journal lines within 15 minutes. Counts are subject to journal truncation and rate limits. An authenticated history and Prometheus integration remain follow-up work.

Automated fixtures exercise hysteresis-free recommendations, stale and future-dated batteries, invalid override, missing hardware, firmware and sysfs alarm readings, and the installed Starlink's logical alias. The arpwatch trusted bridge unit remains opt-in and needs hardware or a namespace with network-administration permissions for packet tests.

An extracted Debian 2.1a15-9 amd64 binary replayed three synthetic ARP frames in file mode. It reported a new station, changed ethernet address and flip flop. The bounded aggregate parser test covers those report subjects and confirms no raw address survives in the result. This verifies file replay only. The Hearth bridge unit was not started.
