# Change Hearth credentials over SSH

Keep a wired SSH session through the trusted USB Ethernet adapter while you work. Change one credential at a time and verify it before closing SSH. The dashboard password, trusted access point passphrase, and upstream Alfa profiles are separate.

## Dashboard admin password

1. Back up the current file with `sudo cp -a -i /etc/hearth/portal/admin-password /etc/hearth/portal/admin-password.previous`. Keep the backup private.
2. Run `sudoedit /etc/hearth/portal/admin-password` and replace the single line. Keep the existing ownership and permissions.
3. Run `sudo systemctl restart hearth-portal`. Open the dashboard in a private browser window and sign in as `admin` with the new password. This restart does not disconnect Wi-Fi clients.
4. If login fails, run `sudo cp -a /etc/hearth/portal/admin-password.previous /etc/hearth/portal/admin-password` and restart `hearth-portal` again. Update any separately stored credential copy used by your scripts after successful rotation. Remove the backup when you no longer need it.

## Trusted Wi-Fi name or passphrase

The live AP config is `/etc/hostapd/hearth.conf`. The passphrase source used by the baseline installer is `/etc/hearth/trusted-wifi-password`. A new SSID needs a new derived WPA2 key even when the passphrase stays the same.

1. Back up both files with `sudo cp -a -i /etc/hostapd/hearth.conf /etc/hostapd/hearth.conf.previous` and `sudo cp -a -i /etc/hearth/trusted-wifi-password /etc/hearth/trusted-wifi-password.previous`.
2. Use `sudoedit /etc/hearth/trusted-wifi-password` if changing the passphrase. Use a single line of 8–63 printable ASCII characters without leading or trailing spaces. Use `sudoedit /etc/hostapd/hearth.conf` if changing the name. Edit only the existing `ssid=` line and use a 1–32 byte name without control characters.
3. Regenerate the key from those two files before restarting the AP. The following command updates the existing root-only config without printing the passphrase or derived key.

```sh
sudo python3 - <<'PY'
from hashlib import pbkdf2_hmac
from pathlib import Path
from tempfile import NamedTemporaryFile

config = Path("/etc/hostapd/hearth.conf")
lines = config.read_bytes().splitlines()
names = [line.removeprefix(b"ssid=") for line in lines if line.startswith(b"ssid=")]
keys = [i for i, line in enumerate(lines) if line.startswith(b"wpa_psk=")]
password = Path("/etc/hearth/trusted-wifi-password").read_bytes().removesuffix(b"\n")
if (len(names) != 1 or not 1 <= len(names[0]) <= 32 or
        any(byte < 32 or byte == 127 for byte in names[0]) or len(keys) != 1):
    raise SystemExit("Expected one valid ssid= and one wpa_psk= line.")
if (not 8 <= len(password) <= 63 or password != password.strip() or
        any(not 32 <= byte < 127 for byte in password)):
    raise SystemExit("Expected an 8–63 character printable ASCII passphrase.")
lines[keys[0]] = b"wpa_psk=" + pbkdf2_hmac("sha1", password, names[0], 4096, 32).hex().encode()
with NamedTemporaryFile(dir=config.parent, delete=False) as output:
    staged = Path(output.name)
    try:
        output.write(b"\n".join(lines) + b"\n")
        output.close()
        staged.replace(config)
    finally:
        staged.unlink(missing_ok=True)
PY
```

4. Run `sudo systemctl restart hearth-ap`. This disconnects Wi-Fi clients. Join the updated network from a test device, verify DHCP and the dashboard, and test internet access if an uplink is available.
5. If that fails, restore both files with `sudo cp -a /etc/hostapd/hearth.conf.previous /etc/hostapd/hearth.conf` and `sudo cp -a /etc/hearth/trusted-wifi-password.previous /etc/hearth/trusted-wifi-password`, then restart `hearth-ap` again.

The baseline AP installer regenerates its fixed `Hearth` SSID. A manual rename survives ordinary service restarts and reboots, but rerunning that installer can reset it. Keep the backup files out of Git and remove them after validation.

## Upstream Alfa networks

Use **Scan networks** and **Connect through Alfa** in the dashboard. The helper saves a profile after association and DHCP succeed. The root-only file is `/etc/wpa_supplicant/wpa_supplicant-wan-wifi.conf`. The Settings view lists profile names and state. Manage provider consent separately using **Remembered portal approvals**. The trusted AP instructions above apply to the Main network. Kids and Guest APs are not deployed.
