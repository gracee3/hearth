import base64
import http.client
from http.server import ThreadingHTTPServer
import importlib.util
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "portal"))
import wifi
import server


class WifiTests(unittest.TestCase):
    def test_private_ap_is_not_offered_as_an_upstream(self):
        scan = "aa:bb:cc:dd:ee:ff\t2437\t-10\t[WPA2-PSK-CCMP][ESS]\tHearth\n"
        self.assertEqual(wifi.parse_scan(scan, {"aa:bb:cc:dd:ee:ff"}), [])
        with patch.object(wifi, "local_ap_address", return_value="aa:bb:cc:dd:ee:ff"), \
             patch.object(wifi, "Control") as control, self.assertRaises(wifi.WifiError):
            wifi.Manager().connect({"ssid_hex": b"Hearth".hex(), "mode": "wpa2", "password": "testpassword"})
        control.assert_not_called()

    def test_profiles_show_state_without_bssid_or_credentials(self):
        with patch.object(wifi, "Control") as control:
            request = control.return_value.__enter__.return_value.request
            request.return_value = (
                "network id / ssid / bssid / flags\n"
                "0\tSPL Public wifi\taa:bb:cc:dd:ee:ff\t[CURRENT]\n"
                "1\tDormant\tany\t[DISABLED]\n"
            )
            profiles = wifi.Manager().profiles()["profiles"]
        request.assert_called_once_with("LIST_NETWORKS")
        self.assertEqual(profiles, [
            {"ssid": "SPL Public wifi", "current": True, "disabled": False,
             "temporarily_disabled": False},
            {"ssid": "Dormant", "current": False, "disabled": True,
             "temporarily_disabled": False},
        ])

    def test_scan_decodes_ssid_bytes_and_deduplicates_by_security(self):
        rows = "bssid / frequency / signal level / flags / ssid\n"
        rows += "aa\t2412\t-70\t[WPA2-PSK-CCMP][ESS]\tCafe\\x20WiFi\n"
        rows += "bb\t5180\t-35\t[WPA2-PSK-CCMP][ESS]\tCafe WiFi\n"
        rows += "cc\t5975\t-55\t[WPA2-SAE-CCMP][ESS]\tSecure\n"
        rows += "dd\t2412\t-65\t[WPA2-EAP-CCMP][ESS]\tEnterprise\n"
        rows += "ee\t2412\t-60\t[ESS]\t<img src=x>\n"
        rows += "ff\t2412\t-80\t[WEP][ESS]\tLegacy\n"
        rows += "gg\t2412\t-50\t[ESS]\t\\xff\n"
        data = wifi.parse_scan(rows)
        self.assertEqual(len(data), 6)
        self.assertEqual(data[0]["signal"], -35)
        self.assertEqual(data[0]["ssid_hex"], b"Cafe WiFi".hex())
        self.assertEqual(next(x for x in data if x["ssid"] == "Secure")["modes"], ["wpa3"])
        self.assertEqual(next(x for x in data if x["ssid"] == "Enterprise")["modes"], [])
        self.assertEqual(next(x for x in data if x["ssid"] == "Legacy")["modes"], [])
        self.assertEqual(next(x for x in data if x["ssid"] == "<img src=x>")["modes"], ["open"])
        self.assertIn("ff", [x["ssid_hex"] for x in data])

    def test_invalid_requests_never_touch_supplicant(self):
        manager = wifi.Manager()
        with patch.object(wifi, "Control") as control:
            for data in (
                {"ssid_hex": "", "mode": "open"},
                {"ssid_hex": "00" * 33, "mode": "open"},
                {"ssid_hex": "0g", "mode": "open"},
                {"ssid_hex": "41", "mode": "enterprise", "password": "password"},
                {"ssid_hex": "41", "mode": "wpa2", "password": "short"},
                {"ssid_hex": "41", "mode": "wpa3", "password": "password\nINJECT"},
            ):
                with self.subTest(data=data), self.assertRaises(wifi.WifiError):
                    manager.connect(data)
            control.assert_not_called()

    def test_wpa2_password_is_derived_and_failure_restores_previous(self):
        calls = []

        class FakeControl:
            def __enter__(self): return self
            def __exit__(self, *args): pass
            def request(self, command):
                calls.append(command)
                if command == "STATUS": return "id=4\nwpa_state=COMPLETED"
                if command == "ADD_NETWORK": return "5"
                if command.startswith("SELECT_NETWORK 5"):
                    raise wifi.WifiError("Rejected")
                return "OK"

        with patch.object(wifi, "Control", FakeControl):
            with self.assertRaises(wifi.WifiError):
                wifi.Manager().connect({"ssid_hex": b"Example".hex(), "mode": "wpa2", "password": "testpassword"})
        self.assertFalse(any("testpassword" in command for command in calls))
        self.assertTrue(any(command.startswith("SET_NETWORK 5 psk ") for command in calls))
        self.assertEqual(calls[-2:], ["REMOVE_NETWORK 5", "SELECT_NETWORK 4"])
        self.assertNotIn("SAVE_CONFIG", calls)

    def test_wpa3_requires_capability_before_creating_profile(self):
        class FakeControl:
            def __enter__(self): return self
            def __exit__(self, *args): pass
            def request(self, command):
                if command == "GET_CAPABILITY key_mgmt": return "WPA-PSK"
                raise AssertionError(command)
        with patch.object(wifi, "Control", FakeControl), self.assertRaises(wifi.WifiError):
            wifi.Manager().connect({"ssid_hex": "41", "mode": "wpa3", "password": "testpassword"})


class HttpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.http = ThreadingHTTPServer(("127.0.0.1", 0), server.make_handler("test-only-password"))
        cls.thread = threading.Thread(target=cls.http.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.http.shutdown()
        cls.http.server_close()

    def request(self, method, path, body=None, headers=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.http.server_port)
        supplied = {"Host": "10.42.0.1:8443", **(headers or {})}
        connection.request(method, path, body=body, headers=supplied)
        response = connection.getresponse()
        result = response.status, response.read(), dict(response.getheaders())
        connection.close()
        return result

    def auth(self):
        return {"Authorization": "Basic " + base64.b64encode(b"admin:test-only-password").decode()}

    def test_login_required_and_host_rebinding_rejected(self):
        self.assertEqual(self.request("GET", "/api/status")[0], 401)
        self.assertEqual(self.request("GET", "/api/status", headers={**self.auth(), "Host": "evil.invalid"})[0], 403)

    def test_settings_and_alfa_profiles_require_authentication(self):
        for path in ("/api/settings", "/api/wifi/profiles"):
            self.assertEqual(self.request("GET", path)[0], 401)
        with patch.object(server, "helper", return_value={"ok": True, "data": {"profiles": []}}) as helper:
            self.assertEqual(self.request("GET", "/api/settings", headers=self.auth())[0], 200)
            helper.assert_not_called()
            self.assertEqual(self.request("GET", "/api/wifi/profiles", headers=self.auth())[0], 200)
            helper.assert_called_once_with({"action": "profiles"})

    def test_network_summary_is_optional_and_requires_login(self):
        with TemporaryDirectory() as directory:
            snapshot = Path(directory) / "status.json"
            with patch.object(server, "TELEMETRY", snapshot):
                self.assertEqual(self.request("GET", "/api/network/status")[0], 401)
                code, body, _ = self.request("GET", "/api/network/status", headers=self.auth())
                self.assertEqual(code, 200)
                self.assertIsNone(json.loads(body)["sampled_at"])
                snapshot.write_text(json.dumps({
                    "version": 1, "sampled_at": 100, "active": "wan-wifi",
                    "wans": {"wan-wifi": {"state": "online", "private": "omitted"}},
                }))
                code, body, _ = self.request("GET", "/api/network/status", headers=self.auth())
                self.assertEqual(code, 200)
                self.assertEqual(json.loads(body)["wans"]["wan-wifi"], "online")
                self.assertNotIn(b"private", body)

    def test_cross_origin_and_unmarked_posts_do_not_reach_helper(self):
        with patch.object(server, "helper") as helper:
            headers = {**self.auth(), "Content-Type": "application/json", "Origin": "https://evil.invalid", "X-Hearth-Request": "1"}
            self.assertEqual(self.request("POST", "/api/wifi/scan", "{}", headers)[0], 403)
            headers["Origin"] = "https://10.42.0.1:8443"
            del headers["X-Hearth-Request"]
            self.assertEqual(self.request("POST", "/api/wifi/scan", "{}", headers)[0], 403)
            helper.assert_not_called()

    def test_route_controls_operation_and_ignores_caller_action(self):
        headers = {**self.auth(), "Content-Type": "application/json", "Origin": "https://10.42.0.1:8443", "X-Hearth-Request": "1"}
        with patch.object(server, "helper", return_value={"ok": True, "data": {"networks": []}}) as helper:
            status, body, response_headers = self.request("POST", "/api/wifi/scan", json.dumps({"action": "connect"}), headers)
            self.assertEqual(status, 200)
            self.assertEqual(helper.call_args.args[0]["action"], "scan")
            self.assertEqual(response_headers["Cache-Control"], "no-store")
            self.assertIn("frame-ancestors 'none'", response_headers["Content-Security-Policy"])

    def test_portal_routes_preserve_authentication_csrf_and_helper_boundary(self):
        self.assertEqual(self.request('GET','/api/portal/status')[0],401)
        headers = {**self.auth(), 'Content-Type':'application/json','Origin':'https://10.42.0.1:8443','X-Hearth-Request':'1'}
        with patch.object(server,'helper',return_value={'ok':True,'data':{'state':'awaiting_approval'}}) as helper:
            status,body,_ = self.request('GET','/api/portal/status',headers=self.auth())
            self.assertEqual(status,200)
            self.assertEqual(helper.call_args.args,({'action':'status'},'/run/hearth-captive/control.sock'))
            status,body,_ = self.request('POST','/api/portal/approve-once',json.dumps({'action':'approve_remember','review_id':'review','fingerprint':'hash'}),headers)
            self.assertEqual(status,200)
            self.assertEqual(helper.call_args.args[0]['action'],'approve_once')
            helper.reset_mock()
            headers['Origin']='https://foreign.invalid'
            self.assertEqual(self.request('POST','/api/portal/approve-remember','{}',headers)[0],403)
            helper.assert_not_called()

    def test_manual_and_saved_approval_endpoints_keep_csrf_and_dispatch(self):
        headers={**self.auth(),'Content-Type':'application/json','Origin':'https://10.42.0.1:8443','X-Hearth-Request':'1'}
        with patch.object(server,'helper',return_value={'ok':True,'data':{}}) as helper:
            for path,action in [('manual/start','manual_start'),('manual/stop','manual_stop'),('manual/verify','manual_verify'),('approvals/view','approval_view'),('approvals/disable','approval_disable'),('approvals/forget','approval_forget')]:
                self.assertEqual(self.request('POST','/api/portal/'+path,'{}',headers)[0],200)
                self.assertEqual(helper.call_args.args[0]['action'],action)
                helper.reset_mock()
                self.assertEqual(self.request('POST','/api/portal/'+path,'{}',self.auth())[0],403)
                helper.assert_not_called()
            for path,action in [('manual','manual_status'),('approvals','approvals')]:
                self.assertEqual(self.request('GET','/api/portal/'+path,headers=self.auth())[0],200)
                self.assertEqual(helper.call_args.args[0]['action'],action)

    def test_body_limit_and_unknown_paths(self):
        headers = {**self.auth(), "Content-Type": "application/json", "Origin": "https://10.42.0.1:8443", "X-Hearth-Request": "1"}
        self.assertEqual(self.request("POST", "/api/wifi/connect", "x" * 4097, headers)[0], 400)
        self.assertEqual(self.request("GET", "/../../etc/shadow", headers=self.auth())[0], 404)


if __name__ == "__main__":
    unittest.main()
