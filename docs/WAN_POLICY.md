# Advisory WAN policy

The WAN selector consumes the local version 1 health snapshot and computes a deterministic plan for household forwarding. It can run with zero to four connected WANs and has no dependency on Prometheus. Guest forwarding is disabled. The selector never runs a routing, firewall or network command.

## Configuration

Use the example in `provision/wan-policy.example.json`. Store operator configuration outside Git at `/etc/hearth/wan-policy.json` with root ownership. With no file the selector uses Auto and balanced scoring. Optional per-WAN booleans are `enabled`, `permitted`, `quota_exhausted`, and `power_allowed`. Leave metered interfaces disabled until their use is approved. Optional cost, estimated capacity and energy scores range from 0 to 100 and use higher values for more desirable links.

- Auto chooses the highest eligible score while retaining the current choice on ties.
- Prefer ranks the target first when eligible, falling back to other eligible links and applying recovery hysteresis.
- Pin selects only the target. An ineligible pin produces no forwarding intent.
- Disable uses `links.<wan>.enabled: false`, independent of selection mode.

Health, freshness, lease context, verified HTTPS and eligibility gates apply in every mode. The 45-second freshness window uses the per-WAN timestamp when present. Quality uses RTT and loss when both are known. Other scores use configured values. Confidence is the sum of available weights divided by the profile's available total, and unknown inputs remain unknown. Supported profiles are balanced, lowest_latency, lowest_cost, highest_capacity, and conservation. The score excludes observed transfer rate as a capacity estimate.

A healthy current WAN stays selected for at least 60 seconds when a better alternative arrives, and a challenger needs a 15-point advantage for 30 seconds. Preferred-mode recovery uses the same timing without a score threshold. Loss of eligibility selects a replacement immediately, and changed challenger lease context or stale decision history resets hysteresis. Explicit policy changes are evaluated immediately.

## Preview and advisory timer

From a repository checkout:

```sh
python3 -B -m wan.policy --snapshot /run/hearth-wan/status.json \
  --config provision/wan-policy.example.json
```

Optional `--previous` takes a prior decision JSON for hysteresis. `--publish` atomically updates `/run/hearth-wan/selection.json`, uses prior published state by default and sends no probes. The opt-in unit artifacts expect `wan/policy.py` and `wan/health.py` under `/opt/hearth/wan-policy`. Keep both staged unit files and code read-only to unprivileged users. After reviewing the policy and validating the unit definitions, an operator can enable `hearth-wan-policy.timer`. Disable and stop the timer plus service to retire it. The publication is an advisory recommendation. On malformed input the run fails, and consumers should expire the previous decision after 45 seconds.

The policy contract contains `version`, `evaluated_at`, `mode`, `selected`, `reason`, `pending`, `pending_since`, `changed_at`, and `wans` with eligibility, exclusion reasons, normalized components, score and confidence. The local lease fingerprints and raw operator policy in the state document are used for hysteresis; dashboard and exporter should select only the public health summary fields. The selected WAN and routing intent represent a recommendation, not an observation of the installed default route.

## Routing ownership and field gates

The advisory plan reserves tables 10430–10433 in logical order Starlink, Alfa, MR6500 and Android. The Starlink plan maps to current onboard `eth0`. Existing captive 10423 and manual proxy 10424 stay independent. A future reconciler needs to stage per-WAN connected/default and terminal unreachable routes, keep a fail-closed forwarding guard active during each direction change, preserve flow WAN binding with connection marks, and test resolver and reverse path behavior on overlapping upstream addressing. Its application and rollback must use the shared deployment lock. The advisory service installs no rules and cannot enforce a manual pin on live forwarding.

The policy fixtures simulate zero through four healthy inputs, loss of an active WAN, changed lease/roaming identity, stale input, score ties, hard exclusions and strict or soft override. This host denied network namespace creation at user mapping, so kernel-level isolation, same-gateway routing and packet leakage remain field gates.
