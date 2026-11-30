"""Evaluate WAN routing policy without changing routes."""
import argparse
import json
import math
from pathlib import Path
import time

from wan.health import MAX_AGE, STATUS, WANS, publish

LINKS = dict(zip(WANS, ("eth0", "wan-wifi", "wan-cell", "wan-phone")))
TABLES = {wan: 10430 + index for index, wan in enumerate(WANS)}
WEIGHTS = {
    "balanced": (35, 25, 25, 15),
    "lowest_latency": (100, 0, 0, 0),
    "lowest_cost": (0, 100, 0, 0),
    "highest_capacity": (0, 0, 100, 0),
    "conservation": (20, 15, 0, 65),
}
MODES = {"auto", "prefer", "pin"}
CONFIG = Path("/etc/hearth/wan-policy.json")
SELECTION = Path("/run/hearth-wan/selection.json")


def bounded(value, low, high):
    return (type(value) in (int, float) and low <= value <= high
            and math.isfinite(value))


def parse_config(config):
    if not isinstance(config, dict) or config.keys() - {"mode", "target", "profile", "links"}:
        raise ValueError("Invalid policy fields")
    mode = config.get("mode", "auto")
    target = config.get("target")
    profile = config.get("profile", "balanced")
    links = config.get("links", {})
    if (not isinstance(mode, str) or mode not in MODES
            or (target is not None if mode == "auto" else target not in WANS)):
        raise ValueError("Invalid mode or WAN target")
    if not isinstance(profile, str) or profile not in WEIGHTS:
        raise ValueError("Invalid policy profile")
    if not isinstance(links, dict) or links.keys() - set(WANS):
        raise ValueError("Invalid WAN overrides")
    for row in links.values():
        if not isinstance(row, dict) or row.keys() - {
            "enabled", "permitted", "quota_exhausted", "power_allowed",
            "cost_score", "capacity_score", "energy_score",
        }:
            raise ValueError("Invalid WAN policy fields")
        for key, value in row.items():
            if key in {"enabled", "permitted", "quota_exhausted", "power_allowed"}:
                if type(value) is not bool:
                    raise ValueError(f"{key} must be boolean")
            elif not bounded(value, 0, 100):
                raise ValueError(f"{key} must be between 0 and 100")
    return mode, target, profile, links


def exclusion(row, options, sampled_at, now):
    for key, default, reason in (
        ("enabled", True, "disabled"),
        ("permitted", True, "prohibited"),
        ("quota_exhausted", False, "quota_exhausted"),
        ("power_allowed", True, "power_policy"),
    ):
        if options.get(key, default) == (key == "quota_exhausted"):
            return reason
    seen = row.get("sampled_at", sampled_at)
    if not bounded(seen, now - MAX_AGE, now):
        return "stale"
    if row.get("state") not in ("online", "degraded"):
        return "unhealthy"
    if not isinstance(row.get("lease"), str) or not row["lease"]:
        return "no_lease"
    if row.get("verified_https") is not True:
        return "unverified_https"
    return None


def scores(row, options, weights):
    rtt, loss = row.get("rtt_seconds"), row.get("packet_loss_ratio")
    quality = None
    if bounded(rtt, 0, 60) and bounded(loss, 0, 1):
        quality = 100 * (1 - loss) * (1 - min(rtt, 1))
    components = dict(zip(("quality", "cost", "capacity", "energy"), (
        quality, options.get("cost_score"), options.get("capacity_score"), options.get("energy_score"),
    )))
    known = [(value, weight) for value, weight in zip(components.values(), weights)
             if value is not None and weight]
    total_weight = sum(weight for _, weight in known)
    score = sum(value * weight for value, weight in known) / total_weight if known else None
    return components, score, total_weight / sum(weights)


def evaluate(snapshot, config, previous, now):
    mode, target, profile, links = parse_config(config)
    if snapshot.get("version") != 1 or not isinstance(snapshot.get("wans"), dict):
        raise ValueError("Expected a version 1 WAN snapshot")
    evidence = {}
    for wan in WANS:
        row = snapshot["wans"].get(wan, {})
        if not isinstance(row, dict):
            raise ValueError(f"Invalid evidence for {wan}")
        options = links.get(wan, {})
        reason = exclusion(row, options, snapshot.get("sampled_at"), now)
        components, score, confidence = scores(row, options, WEIGHTS[profile])
        evidence[wan] = {"eligible": reason is None, "exclusion": reason, "score": score,
                         "components": components, "confidence": confidence}
    allowed = [wan for wan in WANS if evidence[wan]["eligible"]]
    leases = {wan: snapshot["wans"][wan]["lease"] for wan in allowed}
    if not bounded(previous.get("evaluated_at"), now - MAX_AGE, now):
        previous = {}
    current = previous.get("selected")
    same_policy = previous.get("policy") == config
    same_lease = current in allowed and previous.get("selected_lease") == leases[current]
    changed_at = previous.get("changed_at")
    if not same_lease or not bounded(changed_at, 0, now):
        changed_at = now
    pending = pending_since = None
    selected, reason = None, "no_eligible_wan"
    if mode == "pin":
        selected = target if target in allowed else None
        reason = "pinned" if selected else "pinned_unavailable"
    elif allowed:
        def rank(wan):
            value = evidence[wan]["score"]
            return (wan == target, value is not None, value if value is not None else 0,
                    wan == current)
        best = max(allowed, key=rank)
        if not same_policy or not same_lease or best == current:
            selected = best
            reason = "preferred" if best == target else "best_eligible"
        else:
            selected, reason = current, "retain_current"
            best_score, current_score = evidence[best]["score"], evidence[current]["score"]
            advantage = (best == target or (best_score is not None and current_score is not None
                                          and best_score - current_score >= 15))
            if advantage:
                pending = best
                pending_since = previous.get("pending_since")
                if (previous.get("pending") != best or previous.get("pending_lease") != leases[best]
                        or not bounded(pending_since, 0, now)):
                    pending_since = now
                if now - pending_since >= 30 and now - changed_at >= 60:
                    selected, reason = best, "preferred" if best == target else "sustained_advantage"
                    pending = pending_since = None
                else:
                    reason = "challenger_pending"
    selected_lease = leases.get(selected)
    if selected != current or selected_lease != previous.get("selected_lease"):
        changed_at = now
    return {"version": 1, "evaluated_at": now, "mode": mode, "selected": selected,
            "reason": reason, "pending": pending, "pending_since": pending_since,
            "pending_lease": leases.get(pending), "changed_at": changed_at,
            "selected_lease": selected_lease, "policy": config, "wans": evidence,
            "routing": {"interface": LINKS.get(selected), "table": TABLES.get(selected),
                        "household_forwarding": bool(selected), "guest_forwarding": False,
                        "apply": False}}


def load(path):
    with path.open("rb") as stream:
        data = stream.read(65537)
    if len(data) > 65536:
        raise ValueError("JSON input is too large")
    result = json.loads(data)
    if not isinstance(result, dict):
        raise ValueError("Expected a JSON object")
    return result


def optional(path, fallback):
    try:
        return load(path)
    except FileNotFoundError:
        return fallback


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", type=Path, default=STATUS)
    parser.add_argument("--config", type=Path)
    parser.add_argument("--previous", type=Path)
    parser.add_argument("--publish", action="store_true", help="atomically write the advisory selection")
    args = parser.parse_args()
    try:
        config = load(args.config) if args.config else optional(CONFIG, {})
        snapshot = optional(args.snapshot, {"version": 1, "wans": {}})
        previous = (load(args.previous) if args.previous
                    else optional(SELECTION, {}) if args.publish else {})
        decision = evaluate(snapshot, config, previous, time.time())
        if args.publish:
            publish(SELECTION, decision)
        else:
            print(json.dumps(decision, indent=2, allow_nan=False))
    except (OSError, ValueError) as error:
        parser.exit(1, f"WAN policy evaluation failed: {error}\n")


if __name__ == "__main__":
    main()
