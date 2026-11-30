# WAN field tests and kids DNS pilot

## Uplink readiness

| Uplink | Current state | Next field test |
| --- | --- | --- |
| SPL public Wi-Fi | Alfa `wan-wifi` is the live WAN. DHCP default route has metric 600. The trusted bridge and upstream captive worker are active. | Keep this as the control path during hotplug tests. Verify SSH, dashboard and captive status after each trial. |
| Android USB | No phone interface in the initial Pi inventory. No Hearth profile matches a tether yet. | Confirm USB enumeration, driver, stable identity and unplug/replug before adding DHCP. Then test a secondary, interface-bound DHCP/DNS path and data use. |
| Starlink Mini | Onboard Pi `eth0` has the dedicated Starlink profile and trusted IPv4 forwarding/NAT staged. | Connect the Mini and validate DHCP and Wi-Fi-only client forwarding. Keep the trusted USB adapter for development and recovery. |
| Nighthawk MR6500 | Activation unavailable. | Defer cellular connectivity. When activated, verify USB mode, driver, carrier permissions and power before staging a distinct WAN identity. |

Android tether helps validate USB driver loading, interface identity, address renewal, removal and recovery. A second live WAN makes concurrent isolation and failover testing possible after routing policy is implemented. The phone and MR6500 may expose similar USB drivers, so match hardware identity rather than assigning every USB network interface to one WAN role.

For discovery only, plug the phone into a spare Pi port with a data-capable cable and enable **USB tethering**. Keep the trusted USB Ethernet cable and Alfa connected. From the Pi, compare before and after:

```sh
lsusb -t
ip -br link
networkctl list --no-pager
ip -4 route show default
```

Repeat after unplug and reconnect. Capture the driver and stable identifiers privately. Verify the phone did not join `br-lan` and the Alfa default remained in place. Stop at enumeration if the phone has no matched networkd profile. An isolated DHCP and DNS test should precede any use of metered traffic for failover.

### Starlink first connection

Get the Mini powered and online in the Starlink app with a clear sky view first. Its Ethernet port connects to the Pi's onboard port, while the separate USB Ethernet adapter stays connected to the trusted LAN. Starlink documents Bypass mode for third-party router use. Bypass disables the Mini's Wi-Fi and requires a factory reset to exit. Keep Mini Wi-Fi available for commissioning and use Bypass only as a separate, planned step. For an outdoor installation, use Starlink's weather-sealed Mini Ethernet cable. [Starlink Mini third-party router guide](https://starlink.com/support/article/3751744f-cc32-f1ea-e73c-8c1be3008e57) · [Starlink Bypass guidance](https://starlink.com/tv/support/article/a0fe8d51-32f7-d2b9-d74a-801e31ad9f6a)

The dedicated profile matches only onboard `eth0` using the `bcmgenet` driver. Starlink DHCP uses metric 100 and route-only DNS for the root domain. The Alfa retains metric 600 and its dedicated captive namespace. Trusted forwarding and masquerade are limited to `br-lan` and its IPv4 subnet. The metric prefers Starlink whenever its DHCP route is up. An upstream outage with Ethernet carrier still present does not trigger health-based failover, and existing client sessions may need to reconnect when defaults change. Guest forwarding is disabled.

The installer needs the onboard cable unplugged and uses the shared captive deployment lock. It saves the previous network profile and firewall, validates the persistent nftables candidate, and adds or deletes only tagged live rules. Generic portal firewall reinstall should follow Starlink rollback because it replaces the persistent base firewall.

```sh
sudo python3 -B scripts/provision-starlink.py plan
sudo python3 -B scripts/provision-starlink.py apply
sudo python3 -B scripts/provision-starlink.py check
sudo python3 -B scripts/provision-starlink.py rollback
```

For the field test, keep the trusted USB Ethernet connection available. Plug in the Mini and check `networkctl status eth0`, `ip -4 route show default`, and `resolvectl status eth0`. Disconnect the test client's Ethernet and other Wi-Fi, join `Hearth`, open the Pi dashboard, and verify DNS and HTTPS. Unplug Starlink and verify local access and new connections over the Alfa, then reconnect Starlink. Existing established flows, subnet overlap, WAN outage with carrier, reboot, and multi-WAN leak tests remain field gates.


## Kids DNS pilot

Start with a reserved address for each pilot device on the existing trusted LAN. Replace the example address in `dns/kids.example.json` with the confirmed reservation. Render the per-client YouTube blocks with `python3 dns/policy.py dns/kids.example.json`. The example covers browser, app, Kids, embed and video delivery domains while avoiding broad blocks on Google or Apple services. Keep the policy in the AdGuard lab until the production resolver cutover and rollback are rehearsed. A future kids SSID needs its own subnet, DNS enforcement and IPv6 policy.

Pilot one conservative ad/tracker list, HaGeZi Multi Normal. If app installs, updates, sign-in, multiplayer and the games the kids use still work, trial Multi Pro **in place of** Normal for stronger coverage. Add narrowly scoped exceptions only after identifying the hostname. Expect rewarded ads to stop and some apps to need an exception. Shared-origin ads and encrypted DNS can escape router-level blocking. Use device controls for YouTube app installs, purchases, and off-network restrictions. [HaGeZi list comparison](https://github.com/hagezi/dns-blocklists) · [AdGuard service registry](https://github.com/AdguardTeam/HostlistsRegistry)

For the pilot, test YouTube and YouTube Kids in both app and browser, embedded video, and a control device without the kids policy. Verify App Store or Google Play installation, updates, and at least one preferred game. Keep query logging off by default. Track changes one list at a time so an overly broad block can be reverted.

## Verification record

On the Pi, `networkctl` reported the onboard port as `bcmgenet`, no carrier, with `20-hearth-provision.network` selected. The trusted USB Ethernet and onboard AP were bridge members, and the Alfa remained the only default route. The initial and follow-up USB inventories showed no phone network interface. No live Pi network settings were changed.

All 83 offline tests passed. On the development host, pinned AdGuard Home accepted the rendered policy. A loopback lab substituted two distinct client source addresses. The pilot source received NXDOMAIN for YouTube, and the control source reached the intentionally unavailable upstream and received SERVFAIL. Tests on real kids devices, alternate DNS, the selected ad list and their games remain outstanding.

### Starlink provisioning result

With the Mini absent, the Pi passed plan, apply, check, unchanged repeat apply, rollback, and reapply. networkd selected the dedicated `eth0` profile with no carrier. The Alfa remained the sole default route. Wired SSH, the dashboard, Wi-Fi controller, captive coordinator, and dnsmasq stayed available. The final configuration is installed. DHCP, Starlink forwarding and Wi-Fi-only client connectivity remain untested until the Mini is attached.

### SPL DNS recovery

A phone joined the trusted AP and obtained an IPv4 lease, but Android reported no internet. The Alfa's DHCP search suffix was installed as a route-only domain. With the Mini absent, systemd-resolved had no default DNS link for ordinary public lookups. The Alfa is now explicitly eligible for default DNS via `DNSDefaultRoute=yes`. The Starlink profile still has the more specific root route-only domain when it has a resolver, and the captive worker still uses its own lease resolver. After live activation, a trusted wired query to `10.42.0.1` resolved the Android probe hostname, and the Pi received HTTP 204 from that endpoint. Handset confirmation remains pending.

### SPL and trusted services after reboot

The first controlled reboot restored trusted SSH, the onboard AP, the dashboard and metrics. The Alfa was present but had no saved upstream profile. SPL was reconnected through the dashboard and the Wi-Fi helper persisted the profile after association and DHCP. A second reboot verified automatic Alfa association and default route recovery with the saved profile. Trusted LAN DNS resolved the Android probe hostname, the Pi received HTTP 204, and the captive coordinator independently reported verified upstream HTTPS. The textfile scrape reported zero errors after the first fresh associated sample. Local services were accessible while the Alfa was still scanning. No manual provider acceptance was needed during the second reboot.
