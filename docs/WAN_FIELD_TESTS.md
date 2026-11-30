# WAN field tests and kids DNS pilot

## Uplink readiness

| Uplink | Current state | Next field test |
| --- | --- | --- |
| SPL public Wi-Fi | Alfa `wan-wifi` is the live WAN. DHCP default route has metric 600. The trusted bridge and upstream captive worker are active. | Keep this as the control path during hotplug tests. Verify SSH, dashboard and captive status after each trial. |
| Android USB | No phone interface in the initial Pi inventory. No Hearth profile matches a tether yet. | Confirm USB enumeration, driver, stable identity and unplug/replug before adding DHCP. Then test a secondary, interface-bound DHCP/DNS path and data use. |
| Starlink Mini | Onboard Pi `eth0` is physically free, but still matches the provisioning DHCP profile. It accepts DNS and routes and its default metric is 100, which could displace the Alfa while the trusted forwarding/NAT rules still cover only the Alfa. | Prepare an explicit interface match and isolated DHCP route/DNS handling before plugging in a live Mini. Validate client forwarding separately. |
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

Before attaching a live Mini, stage the onboard port as a WAN with lease routes and DNS kept out of the shared default path. Keep SSH over the trusted USB adapter. Check for subnet overlap, then verify link, DHCP, per-link DNS, and interface-bound reachability. Test routing and NAT with a trusted client only after an explicit policy is installed. Treat simultaneous WANs, loss/recovery, and existing captive-worker isolation as separate acceptance checks.

## Kids DNS pilot

Start with a reserved address for each pilot device on the existing trusted LAN. Replace the example address in `dns/kids.example.json` with the confirmed reservation. Render the per-client YouTube blocks with `python3 dns/policy.py dns/kids.example.json`. The example covers browser, app, Kids, embed and video delivery domains while avoiding broad blocks on Google or Apple services. Keep the policy in the AdGuard lab until the production resolver cutover and rollback are rehearsed. A future kids SSID needs its own subnet, DNS enforcement and IPv6 policy.

Pilot one conservative ad/tracker list, HaGeZi Multi Normal. If app installs, updates, sign-in, multiplayer and the games the kids use still work, trial Multi Pro **in place of** Normal for stronger coverage. Add narrowly scoped exceptions only after identifying the hostname. Expect rewarded ads to stop and some apps to need an exception. Shared-origin ads and encrypted DNS can escape router-level blocking. Use device controls for YouTube app installs, purchases, and off-network restrictions. [HaGeZi list comparison](https://github.com/hagezi/dns-blocklists) · [AdGuard service registry](https://github.com/AdguardTeam/HostlistsRegistry)

For the pilot, test YouTube and YouTube Kids in both app and browser, embedded video, and a control device without the kids policy. Verify App Store or Google Play installation, updates, and at least one preferred game. Keep query logging off by default. Track changes one list at a time so an overly broad block can be reverted.

## Verification record

On the Pi, `networkctl` reported the onboard port as `bcmgenet`, no carrier, with `20-hearth-provision.network` selected. The trusted USB Ethernet and onboard AP were bridge members, and the Alfa remained the only default route. The initial and follow-up USB inventories showed no phone network interface. No live Pi network settings were changed.

All 83 offline tests passed. On the development host, pinned AdGuard Home accepted the rendered policy. A loopback lab substituted two distinct client source addresses. The pilot source received NXDOMAIN for YouTube, and the control source reached the intentionally unavailable upstream and received SERVFAIL. Tests on real kids devices, alternate DNS, the selected ad list and their games remain outstanding.
