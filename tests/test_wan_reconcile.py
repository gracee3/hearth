import unittest
from unittest.mock import patch

from wan import reconcile
from wan.reconcile import compile_plan


class ReconcileTests(unittest.TestCase):
    def setUp(self):
        self.decision = {"version": 1, "evaluated_at": 100, "selected": "wan-sat",
                         "selected_lease": "sat", "wans": {"wan-sat": {"eligible": True}}}
        self.leases = {"wan-sat": {"address": "192.0.2.2/24", "gateway": "192.0.2.1", "lease": "sat"}}

    def test_missing_changed_and_stale_leases_keep_forwarding_closed(self):
        for leases, now in (({}, 100), (self.leases, 146),
                            ({"wan-sat": {**self.leases["wan-sat"], "lease": "replacement"}}, 100)):
            with self.subTest(leases=leases, now=now):
                plan = compile_plan(self.decision, leases, now)
                self.assertIsNone(plan["selected"])
                self.assertEqual(plan["guard_release"], "")
                self.assertIn("unreachable default", plan["route_install"][0])

    def test_tables_and_marks_are_scoped_and_rollback_preserves_main(self):
        plan = compile_plan(self.decision, self.leases, 100)
        self.assertFalse(plan["apply"])
        self.assertEqual(plan["selected"], "wan-sat")
        self.assertIn('0x4840 . "eth0"', plan["guard_release"])
        self.assertIn("fib daddr type local return", plan["guard_install"])
        self.assertNotIn("flush ruleset", plan["guard_install"] + plan["guard_remove"])
        self.assertNotIn("table main", " ".join(plan["route_remove"]))

    def test_live_lease_rejects_race_and_uses_existing_health_identity(self):
        lease = (3, "192.0.2.3", "192.0.2.1", "192.0.2.1", 24)
        bssid = "00:00:00:00:00:01"
        with patch.object(reconcile, "lease", return_value=("unknown", lease)), \
             patch.object(reconcile, "association", return_value=bssid):
            self.assertEqual(
                reconcile.live_lease("wan-wifi"),
                {"address": "192.0.2.3/24", "gateway": "192.0.2.1",
                 "lease": reconcile.lease_identity(lease, bssid)},
            )
        with patch.object(reconcile, "lease", side_effect=[("unknown", lease), ("absent", None)]), \
             patch.object(reconcile, "association", return_value=bssid):
            self.assertIsNone(reconcile.live_lease("wan-wifi"))

    def test_forwarding_release_has_a_kernel_expiration(self):
        plan = compile_plan(self.decision, self.leases, 144)
        self.assertIn("timeout 1000ms", plan["guard_release"])
        self.assertFalse(compile_plan(self.decision, self.leases, 145)["guard_release"])

    def test_rejects_local_subnet_overlap_and_non_peer_gateway(self):
        for address, gateway in (("10.42.0.5/24", "10.42.0.1"),
                                 ("192.0.2.2/24", "198.51.100.1"),
                                 ("192.0.2.2/24", "192.0.2.255")):
            with self.subTest(address=address, gateway=gateway), self.assertRaises(ValueError):
                compile_plan(self.decision, {"wan-sat": {"address": address, "gateway": gateway,
                                                        "lease": "sat"}}, 100)
