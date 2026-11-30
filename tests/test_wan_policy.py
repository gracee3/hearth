import unittest

from wan.policy import evaluate, WANS


def sample(now, links):
    return {"version": 1, "sampled_at": now, "wans": {
        wan: dict(state="online", verified_https=True, lease=wan,
                  rtt_seconds=0.01, packet_loss_ratio=loss)
        for wan, loss in links.items()
    }}


class WanPolicyTests(unittest.TestCase):
    def test_zero_to_four_concurrent_and_phone_unplug(self):
        for count in range(5):
            links = dict(zip(WANS[:count], (0.8, 0.6, 0.4, 0.2)))
            result = evaluate(sample(100, links), {}, {}, 100)
            self.assertEqual(result["selected"], WANS[count - 1] if count else None)
            self.assertEqual(sum(row["eligible"] for row in result["wans"].values()), count)
            self.assertFalse(result["routing"]["guest_forwarding"])
            self.assertFalse(result["routing"]["apply"])

    def test_verification_freshness_and_context_are_required(self):
        snapshot = sample(100, dict.fromkeys(WANS, 0))
        snapshot["wans"]["wan-sat"].pop("verified_https")
        snapshot["wans"]["wan-wifi"]["sampled_at"] = 40
        snapshot["wans"]["wan-cell"].pop("lease")
        snapshot["wans"]["wan-phone"]["state"] = "offline"
        result = evaluate(snapshot, {}, {}, 100)
        self.assertIsNone(result["selected"])
        self.assertEqual([result["wans"][wan]["exclusion"] for wan in WANS],
                         ["unverified_https", "stale", "no_lease", "unhealthy"])

    def test_pin_never_falls_back_while_prefer_does(self):
        snapshot = sample(100, {"wan-sat": 0})
        pin = {"mode": "pin", "target": "wan-wifi"}
        prefer = {"mode": "prefer", "target": "wan-wifi"}
        self.assertIsNone(evaluate(snapshot, pin, {}, 100)["selected"])
        self.assertEqual(evaluate(snapshot, prefer, {}, 100)["selected"], "wan-sat")
        snapshot["wans"]["wan-wifi"] = sample(100, {"wan-wifi": 0})["wans"]["wan-wifi"]
        pin["links"] = {"wan-wifi": {"quota_exhausted": True}}
        self.assertIsNone(evaluate(snapshot, pin, {}, 100)["selected"])

    def test_dwell_and_identity_change_reset_challenger(self):
        first = evaluate(sample(100, {"wan-sat": 0.5}), {}, {}, 100)
        two = {"wan-sat": 0.5, "wan-wifi": 0}
        pending = evaluate(sample(130, two), {}, first, 130)
        self.assertEqual(pending["pending"], "wan-wifi")
        changed = sample(161, two)
        changed["wans"]["wan-wifi"]["lease"] = "roamed"
        reset = evaluate(changed, {}, pending, 161)
        self.assertEqual(reset["selected"], "wan-sat")
        self.assertEqual(reset["pending_since"], 161)
        changed["sampled_at"] = 191
        switched = evaluate(changed, {}, reset, 191)
        self.assertEqual(switched["selected"], "wan-wifi")
        self.assertEqual(switched["reason"], "sustained_advantage")
        failed = evaluate(sample(192, {"wan-sat": 0.5}), {}, switched, 192)
        self.assertEqual(failed["selected"], "wan-sat")
        self.assertEqual(failed["routing"]["interface"], "eth0")

    def test_ties_retain_current_and_unknown_score_stays_unknown(self):
        first = evaluate(sample(100, {"wan-wifi": 0}), {}, {}, 100)
        result = evaluate(sample(130, {"wan-wifi": 0, "wan-sat": 0}), {}, first, 130)
        self.assertEqual(result["selected"], "wan-wifi")
        result = evaluate(sample(140, {"wan-wifi": 0}), {"profile": "lowest_cost"}, {}, 140)
        self.assertIsNone(result["wans"]["wan-wifi"]["score"])
        self.assertEqual(result["wans"]["wan-wifi"]["confidence"], 0)

    def test_manual_disable_is_a_hard_gate(self):
        snapshot = sample(100, dict.fromkeys(WANS, 0))
        policy = {"links": {"wan-sat": {"enabled": False}, "wan-wifi": {"power_allowed": False},
                            "wan-cell": {"permitted": False}}}
        self.assertEqual(evaluate(snapshot, policy, {}, 100)["selected"], "wan-phone")
