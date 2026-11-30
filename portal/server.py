#!/usr/bin/env python3
"""LAN-only HTTPS frontend; this process has no supplicant access."""
import base64
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import math
from pathlib import Path
import socket
import ssl
import threading
import time

HELPER = "/run/hearth-wifi/control.sock"
ASSETS = Path("/usr/local/share/hearth/portal")
WAN_NAMES = ("wan-sat", "wan-cell", "wan-wifi", "wan-phone")
WAN_STATES = ("absent", "unconfigured", "unknown", "online", "offline")
SELECTION = Path("/run/hearth-wan/selection.json")
ENERGY_MODES = ("full", "normal", "conservation", "critical", "offline", "recovery")
TELEMETRY = Path("/run/hearth-telemetry/status.json")
CONFIG = Path("/etc/hearth/portal")
HOSTS = {"10.42.0.1:8443", "rpiiv.local:8443", "hearth.home.arpa:8443"}
FILES = {"/": ("index.html", "text/html; charset=utf-8"),
         "/app.js": ("app.js", "text/javascript; charset=utf-8"),
         "/style.css": ("style.css", "text/css; charset=utf-8")}


def helper(data, path=HELPER):
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
        client.settimeout(28)
        client.connect(path)
        client.sendall(json.dumps(data).encode() + b"\n")
        with client.makefile("rb") as stream:
            result = stream.readline(131073)
        if not result.endswith(b"\n") or len(result) > 131072:
            raise ValueError("Invalid helper response")
        return json.loads(result)


def finite_number(value):
    return type(value) in (int, float) and math.isfinite(value)


def snapshot(path):
    with path.open("rb") as stream:
        payload = stream.read(65537)
    if len(payload) > 65536:
        raise ValueError("Oversized snapshot")
    data = json.loads(payload)
    if not isinstance(data, dict) or data.get("version") != 1:
        raise ValueError("Unsupported snapshot version")
    return data


def selection_preview():
    try:
        data = snapshot(SELECTION)
        timestamp = data["evaluated_at"]
        if not finite_number(timestamp) or not 0 <= time.time() - timestamp <= 45:
            return None
        mode = data["mode"]
        if mode not in ("auto", "prefer", "pin"):
            return None
        return {
            "mode": mode,
            "selected": data.get("selected") if data.get("selected") in WAN_NAMES else None,
            "pending": data.get("pending") if data.get("pending") in WAN_NAMES else None,
        }
    except (OSError, ValueError, KeyError, TypeError, RecursionError, OverflowError):
        return None


def network_summary():
    result = {"sampled_at": None, "wans": {}}
    preview = selection_preview()
    if preview is not None:
        result["selection_preview"] = preview
    try:
        data = snapshot(TELEMETRY)
        sampled_at = data["sampled_at"]
        temperature = data.get("temperature_celsius")
        active = data.get("active")
        wans = {}
        for name in WAN_NAMES:
            state = data["wans"].get(name, {}).get("state")
            wans[name] = state if state in WAN_STATES else "unknown"
        result.update({
            "sampled_at": sampled_at if finite_number(sampled_at) else None,
            "active": active if active in WAN_NAMES else None,
            "temperature_celsius": temperature if finite_number(temperature) else None,
            "wans": wans,
        })
        energy = data.get("energy")
        if isinstance(energy, dict) and energy.get("mode") in ENERGY_MODES:
            result["energy_mode"] = energy["mode"]
        if isinstance(energy, dict) and energy.get("advisory_mode") in ENERGY_MODES:
            result["energy_advisory"] = energy["advisory_mode"]
    except (OSError, ValueError, AttributeError, KeyError, TypeError, RecursionError, OverflowError):
        pass
    return result


def settings_inventory():
    interfaces = Path("/sys/class/net")
    return {
        "management": {"https_port": 8443, "hosts": sorted(HOSTS)},
        "interfaces": [
            {"name": name, "role": role, "present": (interfaces / name).exists()}
            for name, role in (
                ("br-lan", "Trusted LAN"),
                ("wlan0", "Trusted Wi-Fi"),
                ("lan-usb", "Trusted Ethernet"),
                ("eth0", "Wired WAN"),
                ("wan-wifi", "Alfa WAN"),
            )
        ],
    }


def make_handler(password):
    class Handler(BaseHTTPRequestHandler):
        server_version = "Hearth"

        def setup(self):
            super().setup()
            if isinstance(self.connection, ssl.SSLSocket):
                self.connection.settimeout(5)
                self.connection.do_handshake()
            self.connection.settimeout(10)

        def log_message(self, *args):
            pass  # Never log request headers, credentials, or caller-controlled URLs.

        def respond(self, code, body, content_type="application/json", challenge=False):
            if isinstance(body, dict):
                body = json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
            if challenge:
                self.send_header("WWW-Authenticate", 'Basic realm="Hearth LAN", charset="UTF-8"')
            self.end_headers()
            self.wfile.write(body)

        def authorized(self):
            if self.headers.get("Host") not in HOSTS:
                self.respond(403, {"error": "Use the trusted Hearth LAN address."})
                return False
            try:
                scheme, encoded = self.headers.get("Authorization", "").split(" ", 1)
                if scheme != "Basic" or len(encoded) > 512:
                    raise ValueError()
                supplied = base64.b64decode(encoded, validate=True)
                valid = hmac.compare_digest(supplied, ("admin:" + password).encode())
            except (ValueError, UnicodeError):
                valid = False
            if not valid:
                self.respond(401, {"error": "Admin login required."}, challenge=True)
            return valid

        def do_GET(self):
            if not self.authorized():
                return
            if self.path in FILES:
                filename, content_type = FILES[self.path]
                self.respond(200, (ASSETS / filename).read_bytes(), content_type)
            elif self.path in ("/api/portal/manual", "/api/portal/approvals"):
                self.operation({"action": "manual_status" if self.path.endswith("manual") else "approvals"}, captive=True)
            elif self.path == "/api/portal/status":
                self.operation({"action": "status"}, captive=True)
            elif self.path == "/api/settings":
                self.respond(200, settings_inventory())
            elif self.path == "/api/wifi/profiles":
                self.operation({"action": "profiles"})
            elif self.path == "/api/network/status":
                self.respond(200, network_summary())
            elif self.path == "/api/status":
                self.operation({"action": "status"})
            else:
                self.respond(404, {"error": "Not found."})

        def operation(self, data, captive=False):
            try:
                result = helper(data, "/run/hearth-captive/control.sock") if captive else helper(data)
                if result.get("ok"):
                    self.respond(200, result["data"])
                else:
                    self.respond(400, {"error": result.get("error", "Wi-Fi operation failed.")})
            except (OSError, ValueError, KeyError):
                self.respond(503, {"error": "Local control service unavailable. The local LAN remains available."})

        def do_POST(self):
            if not self.authorized():
                return
            origin = "https://" + self.headers["Host"]
            if self.headers.get("Origin") != origin or self.headers.get("X-Hearth-Request") != "1":
                self.respond(403, {"error": "Same-origin request required."})
                return
            if self.headers.get("Content-Type") != "application/json" or self.headers.get("Transfer-Encoding"):
                self.respond(415, {"error": "JSON request required."})
                return
            try:
                length = int(self.headers.get("Content-Length", "-1"))
                if not 0 <= length <= 4096:
                    raise ValueError()
                data = json.loads(self.rfile.read(length))
                if not isinstance(data, dict):
                    raise ValueError()
            except (ValueError, UnicodeError):
                self.respond(400, {"error": "Invalid request."})
                return
            actions = {"/api/wifi/scan": "scan", "/api/wifi/connect": "connect", "/api/wifi/disconnect": "disconnect"}
            portal_actions = {"/api/portal/approve-once": "approve_once", "/api/portal/approve-remember": "approve_remember",
                              "/api/portal/retry": "retry", "/api/portal/cancel": "cancel",
                              "/api/portal/manual/start": "manual_start", "/api/portal/manual/stop": "manual_stop", "/api/portal/manual/verify": "manual_verify",
                              "/api/portal/approvals/view": "approval_view", "/api/portal/approvals/disable": "approval_disable", "/api/portal/approvals/forget": "approval_forget"}
            if self.path in portal_actions:
                data["action"] = portal_actions[self.path]
                self.operation(data, captive=True)
                return
            if self.path not in actions:
                self.respond(404, {"error": "Not found."})
                return
            data["action"] = actions[self.path]
            self.operation(data)

    return Handler


class Server(ThreadingHTTPServer):
    daemon_threads = True
    slots = threading.BoundedSemaphore(16)

    def get_request(self):
        request, address = super().get_request()
        return self.context.wrap_socket(request, server_side=True, do_handshake_on_connect=False), address

    def process_request(self, request, address):
        if not self.slots.acquire(blocking=False):
            request.close()
            return
        try:
            super().process_request(request, address)
        except Exception:
            self.slots.release()
            raise

    def process_request_thread(self, request, address):
        try:
            super().process_request_thread(request, address)
        finally:
            self.slots.release()


if __name__ == "__main__":
    password = (CONFIG / "admin-password").read_text().strip()
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(CONFIG / "server.crt", CONFIG / "server.key")
    with Server(("10.42.0.1", 8443), make_handler(password)) as server:
        server.context = context
        server.serve_forever()
