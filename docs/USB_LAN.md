# Trusted USB Ethernet LAN

Configured and verified on the existing Pi on 2026-11-30. This is a local management LAN; upstream Wi-Fi and internet forwarding are separate milestones.

This records the management-only handoff. The later [dashboard deployment](DASHBOARD.md) keeps the same LAN address but enables LAN DNS, gateway advertisement and restricted IPv4 forwarding/NAT through the Alfa. It also changes the laptop profile to accept that gateway at a lower priority than existing Wi-Fi. Use the dashboard document for current behavior.

The subsequent [shared trusted LAN](TRUSTED_LAN.md) bridges this adapter with the onboard Hearth Wi-Fi hotspot. The LAN address now belongs to `br-lan`; the physical USB port has no separate address. This historical handoff record remains for recovery context.

## Hardware and addressing

| Role | Observed hardware | Interface | Configuration |
| --- | --- | --- | --- |
| Trusted wired LAN | ASIX AX88179, USB `0b95:1790`, stock `ax88179_178a` driver | `lan-usb` | Static `10.42.0.1/24` |
| Onboard Ethernet | Pi onboard Ethernet, `bcmgenet` | `eth0` | Existing DHCP client; laptop provisioning retired after LAN verification |
| Future Wi-Fi WAN | MediaTek device, USB `0e8d:7961`, stock `mt7921u` driver | Currently `wlan1` | Detected; no upstream profile/association configured |
| Future private Wi-Fi LAN | Onboard radio, `brcmfmac` | Currently `wlan0` | AP not yet configured |

The adapter's permanent MAC is matched in a device-specific `.link` file on the Pi, so USB port changes do not depend on the enumerated `eth1` name. The actual MAC is kept out of the generic repository template. The Alfa's marketed model is still unconfirmed; identification above is the observed USB ID and loaded driver.

## Applied configuration

- `/etc/systemd/network/10-hearth-usb-lan.link`: [template](../config/networkd/10-hearth-usb-lan.link.example), with the actual permanent MAC substituted.
- `/etc/systemd/network/10-hearth-usb-lan.network`: [static LAN address](../config/networkd/10-hearth-usb-lan.network), configured even without carrier. IPv6 addressing/RA are disabled on this LAN for now.
- `/etc/hearth/dnsmasq-lan.conf`: [DHCP configuration](../config/dnsmasq/hearth-lan.conf), included by `/etc/dnsmasq.conf`.
- `/etc/nftables.conf`: [management firewall](../config/nftables/hearth-management.nft), enabled at boot.

dnsmasq is enabled and binds DHCP exclusively to `lan-usb`. Its lease range is `10.42.0.50–10.42.0.199/24`, with 12-hour leases. DNS service is disabled (`port=0`). DHCP advertises neither a default router nor DNS servers while no working upstream is configured. In `/etc/default/dnsmasq`, `IGNORE_RESOLVCONF=yes` and `DNSMASQ_EXCEPT=lo` prevent this DHCP-only service from changing the Pi's resolved configuration.

The firewall trusts ingress on `lan-usb`, allows loopback, established traffic, required Ethernet DHCP replies and ICMP, and drops other unsolicited input and forwarding. The temporary onboard-Ethernet SSH/mDNS allowance is retired after successful trusted-LAN handoff. IPv4/IPv6 forwarding remains off; no NAT or WAN routing has been enabled. hostapd remains masked.

## Laptop handoff

The provisioning laptop has two separate NetworkManager profiles:

- `hearth-provision`: the earlier DHCP/NAT server for the Pi's onboard Ethernet, retained but inactive.
- `hearth-lan`: DHCP client for the trusted USB LAN, with `ipv4.never-default=yes`, `ipv4.ignore-auto-dns=yes`, and IPv6 disabled. It has autoconnect priority 200, above the existing static Supermicro profile, so a Pi reboot reconnects to the LAN rather than that unrelated subnet.

After moving the Pi end of the cable to the USB Ethernet adapter, activate the client profile if it has not activated automatically:

```sh
nmcli connection up hearth-lan
ip -4 address
ip -4 route
```

The laptop should receive a `10.42.0.x` lease and keep its Wi-Fi internet default route. The Pi is always `10.42.0.1` on this LAN. Avahi continues to advertise `rpiiv.local`; the appliance hostname has not yet been changed. A DHCP lease does not establish Pi internet access: moving this cable removes the earlier laptop-to-Pi upstream until the Alfa or another WAN is configured.

Until an upstream is configured, `install.sh --check` reports the Debian repository DNS check as failed. This is the expected loss of Pi upstream connectivity, not a failure of the trusted LAN. Hardware discovery and SSH still work without internet.

When the onboard AP is added, bridge its trusted LAN and `lan-usb` under a single LAN bridge, move `10.42.0.1` and DHCP/firewall bindings to that bridge, and verify Ethernet access with rollback. Do not assign the same subnet independently to two unbridged LAN interfaces.

## Verification and recovery

The physical handoff was tested: the laptop received a LAN lease, fresh SSH authentication succeeded at `10.42.0.1`, and the USB Ethernet link negotiated 1 Gbps/full duplex. The laptop's Wi-Fi default route was preserved. A reboot verified stable naming and DHCP persistence. The laptop initially preferred its older static Supermicro profile after link loss; the Hearth profile's autoconnect priority was raised, and a second reboot verified automatic laptop reconnection and SSH access without manual profile activation. No services reported failure.

Before applying the firewall, syntax checks passed for nftables and dnsmasq; a timed rollback protected the existing SSH path until fresh access was verified. Root-only originals and the rollback script are saved under `/root/hearth-usb-lan-backup-*` on the Pi. The completed staging timer is stopped. Backups may contain private configuration and must not be committed.

The checked-in files are templates and the recorded configuration, not a universal installer. Do not apply the `.link.example` without substituting a verified permanent MAC, and do not flush an unrelated host's firewall without reviewing/backing up its rules. The workstation `--apply` workflow is still unimplemented.
