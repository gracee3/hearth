# Installing Hearth

## Prepare target

Download [Raspberry Pi Imager](https://www.raspberrypi.com/software/) or [Raspberry Pi OS](https://www.raspberrypi.com/software/operating-systems/). Flash Raspberry Pi OS Lite (64-bit). Configure hostname `hearth`, an administrative user, locale and SSH public-key authentication. Boot the target. Existing compatible installations can be reused.

## Connect

Connect workstation and Pi via Ethernet. Provide DHCP and internet access from the workstation, or use an existing trusted network. Linux NetworkManager example (substitute the actual interface):

```sh
sudo nmcli connection add type ethernet ifname enp3s0 con-name hearth-provision ipv4.method shared ipv6.method disabled
sudo nmcli connection up hearth-provision
ssh admin@hearth.local
```

Substitute your username and, if mDNS is unavailable, the target IP. Verify the SSH host key. Target needs sudo and access to package repositories. macOS/Windows internet sharing are alternative approaches, not yet tested.

## Provisioning (planned CLI, not implemented)

```sh
git clone https://github.com/gracee3/hearth.git
cd hearth
./install.sh --check admin@hearth.local
./install.sh --discover admin@hearth.local
./install.sh --apply admin@hearth.local
```

The installer runs on the workstation, using SSH and Bash to transfer and apply version-controlled files. No preinstalled agent, Ansible, containers or desktop required. Default invocation should check and display the proposed changes before applying. Never disable SSH host-key verification or store credentials in the repository.

## Stages

- 00-preflight: SSH, sudo, architecture, OS and package connectivity.
- 10-discover: hardware and network interfaces; sanitize reports.
- 20-packages: install required packages without unnecessary recommendations.
- 30-system: baseline settings.
- 40-network: stage interface and routing configuration.
- 50-lan: AP, DHCP and DNS.
- 60-firewall: validate and stage nftables.
- 70-services: activate services in safe order.
- 90-verify: health, connectivity and configuration checks.

Require repeatable/idempotent operation, clear errors, configuration backups and rollback. Preserve the current SSH path until a replacement management connection is verified. Use a timed rollback for disruptive networking changes; do not turn the provisioning Ethernet into a restricted WAN until the administrator has confirmed access over the private LAN. Remove temporary provisioning access at completion. Reboots must be explicit and recoverable. Do not assume interface names or overwrite unrelated configuration silently.

Initial implementation should be read-only preflight/discovery, then package setup, followed by staged networking. The commands above are an interface specification, not a working installer yet.
