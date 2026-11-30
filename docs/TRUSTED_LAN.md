# Shared trusted Ethernet and Wi-Fi LAN

The trusted LAN now uses one bridge, `br-lan`, containing the USB Ethernet adapter (`lan-usb`) and the Pi's onboard access point (`wlan0`). Both provide the same subnet, DHCP/DNS, dashboard, SSH access and Alfa routing policy. This deliberately allows trusted Wi-Fi and Ethernet clients to communicate. The Alfa (`wan-wifi`) is a separate routed WAN and is never bridged into the LAN.

## Connect

| Setting | Value |
| --- | --- |
| Wi-Fi SSID | **Hearth** |
| Security | WPA2 Personal, AES/CCMP; optional protected management frames |
| Password | Generated 16-character password; private locations below |
| Radio | Onboard Pi Wi-Fi, 2.4 GHz, channel 6, US regulatory setting |
| Router/LAN address | `10.42.0.1/24` on `br-lan` |
| DHCP pool | `10.42.0.50–10.42.0.199`, shared by both paths |
| Dashboard | `https://10.42.0.1:8443/` |

The hotspot password is in `/etc/hearth/trusted-wifi-password` on the Pi, root-owned with mode `0600`. A private provisioning-laptop copy is in `~/.local/state/hearth/trusted-lan-wifi.txt`, also mode `0600`. The live hostapd configuration contains a derived PSK and is root-only. Neither password nor live PSK is committed.

The hotspot password and dashboard admin password are different credentials. After joining **Hearth**, use the existing dashboard username `admin` and its existing password from `portal-login.txt` on the provisioning laptop. The dashboard's local TLS certificate is unchanged. No separate Wi-Fi management subnet or second dashboard is needed.

The onboard AP uses WPA2 for client compatibility. WPA3 Personal support in the dashboard applies to the **Alfa upstream**, and does not imply this AP is a WPA3 hotspot.

The dashboard excludes the onboard AP's own BSSID from upstream scan results and rejects selecting the private **Hearth** SSID as an upstream while this AP is active, avoiding a connection back into its own LAN. An unrelated external network also named Hearth is consequently unsupported in this initial setup.

## Interface ownership and configuration

- [Bridge netdev](../config/networkd/05-hearth-lan.netdev) and [bridge network](../config/networkd/05-hearth-lan.network): networkd owns `br-lan`; `10.42.0.1` exists only there. The deployed netdev privately preserves the wired port's MAC to simplify the address handoff and keep the gateway identity stable.
- [USB bridge port](../config/networkd/10-hearth-usb-bridge.network): replaces `/etc/systemd/network/10-hearth-usb-lan.network`, removing its standalone IP and enslaving `lan-usb` to `br-lan`.
- [Onboard radio network](../config/networkd/15-hearth-onboard-ap.network): suppresses separate addressing and preserves the master chosen by hostapd. hostapd changes `wlan0` to AP mode and adds it to `br-lan`.
- [AP template](../config/hostapd/hearth.conf.example) and [service](../config/systemd/hearth-ap.service): `hearth-ap` runs the onboard AP. Stock `hostapd.service` remains masked to avoid a second instance. The service clears a saved soft radio block only on the onboard radio before starting.
- [Shared DHCP/DNS](../config/dnsmasq/hearth-trusted-lan.conf): installed at `/etc/hearth/dnsmasq-lan.conf`, bound to the bridge rather than a physical port.
- [Shared firewall/NAT](../config/nftables/hearth-trusted-router.nft): trusts ingress on `br-lan`, permits communication within the trusted LAN, and permits IPv4 forwarding/NAT through `wan-wifi`. Unsolicited WAN management and forwarding remain blocked. IPv6 forwarding remains off.

There is no IP address on either bridge member, no DHCP server on the Alfa, and no client isolation inside this trusted LAN. Existing Ethernet clients retain the same subnet and management address. The dashboard/provider-login instructions now apply equally to Ethernet and Hearth Wi-Fi; keep the Hearth connection active when disconnecting another internet connection.

## Migration and recovery

`scripts/install-trusted-ap.sh` is a targeted **first migration** for the existing standalone USB-LAN baseline. It checks the current address and onboard driver, generates/preserves credentials, backs up network/DHCP/firewall configuration, and runs the bridge handoff detached from SSH with a five-minute rollback.

The original configurations and rollback script are in `/root/hearth-trusted-ap-backup-*`; the exact directory is recorded in `/root/hearth-trusted-ap-current-backup`. After fresh Ethernet SSH, authenticated dashboard access and AP startup are verified, remove that backup's `pending` marker and stop `hearth-trusted-ap-rollback.timer`. The completed migration's rollback has been disarmed. The script intentionally refuses to rerun the initial standalone-port migration on an existing bridge.

The dashboard's separate `scripts/install-portal.sh` recognizes either LAN arrangement and selects the appropriate DHCP/firewall templates, so updating the portal does not move service bindings back to a physical port.

## Verification and guest networking

The live handoff preserved Ethernet SSH and authenticated dashboard HTTPS. Both bridge members entered forwarding state, hostapd reported `ENABLED` for SSID Hearth on channel 6, and DHCP bound exclusively to `br-lan`. Firewall and dnsmasq syntax checks passed, with no failed services. A reboot verified bridge/AP persistence and Ethernet reconnection. The laptop's independent Wi-Fi scan detected Hearth as WPA2 at full signal, and the Alfa also detected its beacons before the dashboard's own-AP filter was enabled. A real Wi-Fi client association/DHCP check remains pending; the user could not test a client during setup.

Guest access is future work. It should use a separate SSID and separate subnet/bridge or VLAN, with explicit firewall isolation from this trusted LAN and administration. Do not add a guest SSID to `br-lan` or rely on a label alone for isolation.
