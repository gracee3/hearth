#!/usr/bin/env python3
"""Narrow local Wi-Fi helper. Secrets travel over Unix sockets, never argv."""
import hashlib
import json
import os
from pathlib import Path
import pwd
import re
import socket
import socketserver
import struct
import subprocess
import threading
import time
import uuid

INTERFACE = "wan-wifi"
CONTROL = "/run/hearth-wpa/wan-wifi"
RUNTIME = Path("/run/hearth-wifi")
HELPER = str(RUNTIME / "control.sock")


class WifiError(Exception):
    pass


def ssid_bytes(value):
    if not isinstance(value, str) or not re.fullmatch(r"(?:[0-9a-fA-F]{2}){1,32}", value):
        raise WifiError("SSID must contain 1–32 bytes.")
    return bytes.fromhex(value)


def decode_ssid(value):
    """Decode wpa_supplicant's printf-escaped SSID bytes, preserving identity."""
    result = bytearray()
    index = 0
    escapes = {"\\": 92, "n": 10, "r": 13, "t": 9, '"': 34, "e": 27}
    while index < len(value):
        if value[index:index + 2] == "\\x" and re.fullmatch(r"[0-9a-fA-F]{2}", value[index + 2:index + 4]):
            result.append(int(value[index + 2:index + 4], 16))
            index += 4
        elif value[index] == "\\" and index + 1 < len(value) and value[index + 1] in escapes:
            result.append(escapes[value[index + 1]])
            index += 2
        else:
            result.extend(value[index].encode("utf-8"))
            index += 1
    return bytes(result)


def local_ap_address():
    if not Path("/sys/class/net/br-lan/brif/wlan0").exists():
        return ""
    try:
        return Path("/sys/class/net/wlan0/address").read_text().strip().lower()
    except OSError:
        return ""


def parse_scan(text, excluded_bssids=()):
    networks = {}
    for line in text.splitlines():
        fields = line.split("\t", 4)
        if len(fields) != 5:
            continue
        bssid, frequency, signal, flags, escaped = fields
        if bssid.lower() in excluded_bssids:
            continue
        try:
            raw = decode_ssid(escaped)
            if not 1 <= len(raw) <= 32:
                continue
            frequency, signal = int(frequency), int(signal)
        except (ValueError, UnicodeError):
            continue
        modes = []
        if "SAE" in flags:
            modes.append("wpa3")
        if "PSK" in flags and ("WPA2" in flags or "RSN" in flags):
            modes.append("wpa2")
        if not any(marker in flags for marker in ("WPA", "RSN", "WEP", "OWE", "EAP")):
            modes.append("open")
        key = (raw.hex(), tuple(modes))
        network = {"ssid": raw.decode("utf-8", "replace"), "ssid_hex": raw.hex(),
                   "signal": signal, "frequency": frequency, "modes": modes}
        if key not in networks or signal > networks[key]["signal"]:
            networks[key] = network
    return sorted(networks.values(), key=lambda item: item["signal"], reverse=True)[:100]


class Control:
    def __init__(self):
        self.path = RUNTIME / ("wpa-" + uuid.uuid4().hex)
        self.socket = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
        self.socket.settimeout(3)
        try:
            self.socket.bind(str(self.path))
            os.chmod(self.path, 0o600)
            self.socket.connect(CONTROL)
        except OSError:
            self.close()
            raise WifiError("Alfa control is unavailable. Check the adapter connection.") from None

    def close(self):
        self.socket.close()
        self.path.unlink(missing_ok=True)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()

    def request(self, command):
        self.socket.send(command.encode("utf-8"))
        response = self.socket.recv(65535).decode("utf-8", "replace").strip()
        if response.startswith("FAIL") or response.startswith("UNKNOWN COMMAND"):
            raise WifiError("The Wi-Fi adapter rejected this operation.")
        return response


def values(text):
    return dict(line.split("=", 1) for line in text.splitlines() if "=" in line)


def addresses():
    try:
        result = subprocess.run(["/usr/sbin/ip", "-j", "-4", "address", "show", "dev", INTERFACE],
                                capture_output=True, timeout=3, check=False)
        data = json.loads(result.stdout or b"[]")
        return [entry["local"] for link in data for entry in link.get("addr_info", [])
                if entry.get("family") == "inet"]
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return []


class Manager:
    def __init__(self):
        self.lock = threading.RLock()
        self.pending = False
        self.message = ""

    def status(self):
        present = Path("/sys/class/net", INTERFACE).exists()
        state, sae = {}, False
        if present:
            try:
                with Control() as control:
                    state = values(control.request("STATUS"))
                    sae = "SAE" in control.request("GET_CAPABILITY key_mgmt").split()
            except (WifiError, OSError):
                pass
        with self.lock:
            pending, message = self.pending, self.message
        return {"adapter_present": present, "interface": INTERFACE,
                "state": state.get("wpa_state", "UNAVAILABLE"),
                "ssid": decode_ssid(state.get("ssid", "")).decode("utf-8", "replace"),
                "addresses": addresses() if present else [], "wpa3_supported": sae,
                "connecting": pending, "message": message,
                "internet": "unverified", "lan_address": "10.42.0.1"}

    def profiles(self):
        with self.lock:
            if self.pending:
                raise WifiError("Wait for the connection attempt to finish.")
            with Control() as control:
                lines = control.request("LIST_NETWORKS").splitlines()[1:]
        profiles = []
        for line in lines[:32]:
            fields = line.split("\t")
            if len(fields) != 4 or not fields[0].isascii() or not fields[0].isdigit():
                continue
            _, ssid, _, flags = fields
            profiles.append({
                "ssid": decode_ssid(ssid).decode("utf-8", "replace"),
                "current": "[CURRENT]" in flags,
                "disabled": "[DISABLED]" in flags,
                "temporarily_disabled": "[TEMP-DISABLED]" in flags,
            })
        return {"profiles": profiles}

    def scan(self):
        with self.lock:
            if self.pending:
                raise WifiError("A connection attempt is in progress; wait before scanning.")
            with Control() as control:
                control.request("ATTACH")
                control.request("SCAN")
                deadline = time.monotonic() + 20
                while time.monotonic() < deadline:
                    control.socket.settimeout(max(0.1, deadline - time.monotonic()))
                    event = control.socket.recv(65535)
                    if b"CTRL-EVENT-SCAN-RESULTS" in event:
                        break
                    if b"CTRL-EVENT-SCAN-FAILED" in event:
                        raise WifiError("Scan failed. Wait a moment and try again.")
                else:
                    raise WifiError("Scan timed out. Try again.")
            with Control() as control:
                return {"networks": parse_scan(control.request("SCAN_RESULTS"), {local_ap_address()})}

    def connect(self, data):
        raw = ssid_bytes(data.get("ssid_hex"))
        if raw == b"Hearth" and local_ap_address():
            raise WifiError("Hearth is your private LAN. Choose an external Wi-Fi network.")
        mode, password = data.get("mode"), data.get("password", "")
        if mode not in ("wpa2", "wpa3", "open"):
            raise WifiError("Choose WPA2 Personal, WPA3 Personal, or open Wi-Fi.")
        if not isinstance(password, str):
            raise WifiError("Invalid password.")
        if mode != "open" and (not 8 <= len(password.encode("utf-8")) <= 63 or
                               any(ord(char) < 32 or ord(char) == 127 for char in password)):
            raise WifiError("Use a password of 8–63 UTF-8 bytes, without control characters.")
        with self.lock:
            if self.pending:
                raise WifiError("A connection attempt is already in progress.")
            with Control() as control:
                if mode == "wpa3" and "SAE" not in control.request("GET_CAPABILITY key_mgmt").split():
                    raise WifiError("WPA3 Personal is not supported by this supplicant.")
                previous = values(control.request("STATUS")).get("id")
                identifier = control.request("ADD_NETWORK")
                if not identifier.isdigit():
                    raise WifiError("Could not create a Wi-Fi profile.")
                try:
                    control.request(f"SET_NETWORK {identifier} ssid {raw.hex()}")
                    control.request(f"SET_NETWORK {identifier} scan_ssid 1")
                    if mode == "open":
                        control.request(f"SET_NETWORK {identifier} key_mgmt NONE")
                    else:
                        control.request(f"SET_NETWORK {identifier} proto RSN")
                        control.request(f"SET_NETWORK {identifier} key_mgmt {'SAE' if mode == 'wpa3' else 'WPA-PSK'}")
                        control.request(f"SET_NETWORK {identifier} ieee80211w {2 if mode == 'wpa3' else 1}")
                        if mode == "wpa2":
                            psk = hashlib.pbkdf2_hmac("sha1", password.encode("utf-8"), raw, 4096, 32).hex()
                            control.request(f"SET_NETWORK {identifier} psk {psk}")
                        else:
                            quoted = password.replace("\\", "\\\\").replace('"', '\\"')
                            control.request(f'SET_NETWORK {identifier} sae_password "{quoted}"')
                    control.request(f"SELECT_NETWORK {identifier}")
                except Exception:
                    control.request(f"REMOVE_NETWORK {identifier}")
                    if previous and previous.isdigit():
                        control.request(f"SELECT_NETWORK {previous}")
                    raise
            self.pending = True
            self.message = "Connecting; waiting for Wi-Fi association and an IPv4 address."
            threading.Thread(target=self.finish_connect, args=(identifier, previous), daemon=True).start()
        return {"accepted": True}

    def finish_connect(self, identifier, previous):
        success = False
        message = "Connection failed; the previously saved profile remains on disk."
        try:
            deadline = time.monotonic() + 50
            while time.monotonic() < deadline:
                with Control() as control:
                    status = values(control.request("STATUS"))
                if status.get("id") == identifier and status.get("wpa_state") == "COMPLETED" and addresses():
                    success = True
                    break
                time.sleep(1)
            with Control() as control:
                if success:
                    # Keep the selected profile and the previous profile for recovery.
                    entries = control.request("LIST_NETWORKS").splitlines()[1:]
                    for entry in entries:
                        old = entry.split("\t", 1)[0]
                        if old.isdigit() and old not in (identifier, previous):
                            control.request(f"REMOVE_NETWORK {old}")
                    control.request("SAVE_CONFIG")
                    message = "Wi-Fi connected and IPv4 acquired. Internet access is unverified; a provider login may be required."
                else:
                    control.request(f"REMOVE_NETWORK {identifier}")
                    if previous and previous.isdigit():
                        control.request(f"SELECT_NETWORK {previous}")
                    message = "Connection did not complete. The previous Wi-Fi profile was restored if available. Check the password and security mode."
        except (WifiError, OSError):
            message = "Wi-Fi control was lost. Reconnect the Alfa; the previously saved profile remains on disk."
        finally:
            with self.lock:
                self.pending = False
                self.message = message

    def disconnect(self):
        with self.lock:
            if self.pending:
                raise WifiError("Wait for the current connection attempt to finish.")
            with Control() as control:
                control.request("DISABLE_NETWORK all")
                control.request("SAVE_CONFIG")
            self.message = "Disconnected. The private LAN remains available."
        return {"disconnected": True}


def serve():
    manager = Manager()
    allowed_uid = pwd.getpwnam("hearth-web").pw_uid

    class Handler(socketserver.StreamRequestHandler):
        def handle(self):
            self.request.settimeout(30)
            _, uid, _ = struct.unpack("3i", self.request.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
            if uid not in (0, allowed_uid):
                return
            try:
                line = self.rfile.readline(8193)
                if len(line) > 8192 or not line.endswith(b"\n"):
                    raise WifiError("Request too large.")
                data = json.loads(line)
                if not isinstance(data, dict):
                    raise WifiError("Invalid request.")
                action = data.get("action")
                if action == "status":
                    response = manager.status()
                elif action == "profiles":
                    response = manager.profiles()
                elif action == "scan":
                    response = manager.scan()
                elif action == "connect":
                    response = manager.connect(data)
                elif action == "disconnect":
                    response = manager.disconnect()
                else:
                    raise WifiError("Unsupported Wi-Fi operation.")
                result = {"ok": True, "data": response}
            except WifiError as error:
                result = {"ok": False, "error": str(error)}
            except (OSError, ValueError, TypeError):
                result = {"ok": False, "error": "Wi-Fi operation unavailable. Check the Alfa and try again."}
            self.wfile.write(json.dumps(result).encode() + b"\n")

    class Server(socketserver.ThreadingUnixStreamServer):
        daemon_threads = True

    Path(HELPER).unlink(missing_ok=True)
    with Server(HELPER, Handler) as server:
        os.chmod(HELPER, 0o660)
        server.serve_forever()


if __name__ == "__main__":
    serve()
