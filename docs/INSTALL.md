# Installing Hearth

Supported provisioning host: Linux laptop, terminal only, Wi-Fi internet uplink and dedicated Ethernet connection to the Pi. Examples assume NetworkManager on the laptop.

The existing Pi has already completed the headless cleanup and networkd migration described in [the verified baseline](BASELINE.md). Do not reflash it or rerun first-boot user setup. The [Wi-Fi portal plan](WIFI_PORTAL.md) defines the next Alfa and private-LAN milestones.

For the existing Pi, use the [trusted USB Ethernet LAN](USB_LAN.md) at `10.42.0.1`. The laptop is now a DHCP client on that connection; do not activate the older shared provisioning profile on the trusted LAN.

The optional [Wi-Fi dashboard](DASHBOARD.md) is installed at `https://10.42.0.1:8443/`. Its targeted installer is `scripts/install-portal.sh`, run as root on the already-prepared Pi; this does not implement a general `--apply` workflow.

## Prepare target (skip flashing for an existing compatible installation)

Download the Raspberry Pi OS Lite (64-bit) .img.xz and matching SHA-256 checksum from the [official OS download page](https://www.raspberrypi.com/software/operating-systems/). Copy the actual image URL and checksum from that page.

```sh
curl -fL 'IMAGE_URL' -o hearth-base.img.xz
sha256sum hearth-base.img.xz
lsblk -p -o NAME,SIZE,MODEL,TRAN,MOUNTPOINTS
```

Compare the checksum with the published value. Identify the removable SD card, unmount its mounted partitions, and substitute its **whole-device** path below. This destroys all data on the selected device.

```sh
set -o pipefail
xz -dc hearth-base.img.xz | sudo dd of=/dev/sdX bs=4M status=progress conv=fsync
sync
lsblk -f
```

Reinsert the card if necessary. Mount the FAT boot partition (substitute its actual path, e.g. /dev/mmcblk0p1 for an internal reader).

```sh
sudo mkdir -p /mnt/hearth-boot
sudo mount /dev/sdX1 /mnt/hearth-boot
sudo touch /mnt/hearth-boot/ssh
printf 'hearthadmin:%s\n' "$(openssl passwd -6)" | sudo tee /mnt/hearth-boot/userconf.txt >/dev/null
sudo umount /mnt/hearth-boot
sync
```

Enter a strong temporary password when prompted by openssl. This uses Raspberry Pi OS first-boot user configuration; see [headless setup documentation](https://www.raspberrypi.com/documentation/computers/getting-started.html). Boot the Pi. Existing installations need only a working administrative user, SSH and Ethernet DHCP.

## Connect

Keep laptop Wi-Fi connected to the internet. Connect the Pi directly to the laptop Ethernet port. Identify the dedicated Ethernet interface:

```sh
nmcli device status
ip -4 route
```

Choose a provisioning subnet that does not overlap existing routes. Example:

```sh
ETH=enp3s0
sudo nmcli connection add type ethernet ifname "$ETH" con-name hearth-provision ipv4.method shared ipv4.addresses 10.77.0.1/24 ipv4.never-default yes ipv6.method disabled
sudo nmcli connection up hearth-provision
ip -4 route
ip neigh show dev "$ETH"
```

NetworkManager shared mode supplies DHCP, DNS forwarding and NAT through the laptop's Wi-Fi default route. If the Pi was already booted, reconnect Ethernet to trigger DHCP. Discover the Pi using its existing hostname via mDNS (if available), the neighbor table, or an optional local scan (`sudo nmap -sn 10.77.0.0/24`). A fresh image may initially use raspberrypi.local.

```sh
PI=raspberrypi.local
ssh hearthadmin@"$PI"
```

Verify the SSH host key on first connection using a trusted local console where possible. Substitute the actual username and hostname/IP. If necessary generate an SSH key with `ssh-keygen -t ed25519`, then install it:

```sh
ssh-copy-id hearthadmin@"$PI"
ssh hearthadmin@"$PI" 'sudo -v; ip -4 route; getent hosts deb.debian.org'
```

The installer will configure the hostname hearth. Verify key authentication before disabling password authentication. Keep the provisioning connection active until private LAN management is verified. After handoff, remove the temporary laptop profile with `sudo nmcli connection delete hearth-provision`.

## Verified access from the current provisioning laptop

On 2026-11-30, the existing Pi accepted the key below for **emmy**, not the generic `admin`/`hearthadmin` example usernames elsewhere in this guide. The numeric trusted-LAN address uses the existing hostname's known-host key:

```sh
ssh -i /home/emmy/.ssh/id_ed25519_hearth \
  -o IdentitiesOnly=yes -o HostKeyAlias=rpiiv.local \
  -o StrictHostKeyChecking=yes emmy@10.42.0.1
```

Two concurrent independent SSH connections with passwordless sudo were verified. Agents on the same laptop/filesystem may use the same identity; concurrent SSH does not require extra keys or changes to sshd. Keep Pi apply/rollback operations serialized with `/opt/hearth/.captive-deploy.lock`, and coordinate the deployment window. Read-only inventories may run concurrently. Agents in another environment need their own authorized access; do not copy private key contents into the repository or messages.

## Read-only base provisioning and optional browser apply

Read-only checks and discovery are implemented. Supply an identity explicitly when its filename is not one OpenSSH selects by default:

```sh
./install.sh --check --identity ~/.ssh/id_ed25519_hearth admin@rpiiv.local
./install.sh --discover --identity ~/.ssh/id_ed25519_hearth admin@rpiiv.local
./install.sh --wifi-discover --identity ~/.ssh/id_ed25519_hearth admin@rpiiv.local
```

Use the existing administrative username and hostname. These commands require an already trusted SSH host key and do not install anything. Wi-Fi hardware discovery exits with status 2 when no USB radio is detected; this can also mean an enumerated USB device lacks a working driver. It does not scan SSIDs or attempt a connection.

Base routing apply remains unimplemented. The commands below describe that future interface:

```sh
git clone git@github.com:gracee3/hearth.git
cd hearth
./install.sh --check admin@hearth.local
./install.sh --discover admin@hearth.local
./install.sh --apply admin@hearth.local
```

The workstation entry point transfers read-only Bash checks for base modes. Optional `--browser` provisioning transfers a reviewed Python payload over verified SSH to passwordless sudo; see [browser provisioning](BROWSER_PROVISIONING.md) for working plan/check/apply/rollback commands. The intended apply workflow will transfer version-controlled configuration, with backups and rollback. No preinstalled agent, Ansible, containers or desktop required. Never disable SSH host-key verification or store credentials in the repository.

## Optional captive portal engine

With the existing LAN/dashboard and healthy pinned browser environment, `--captive --plan`, `--captive --apply`, `--captive --check` and `--captive --rollback` deploy the isolated detection/approval engine independently of base routing apply. Apply runs offline browser/dashboard fixtures before enabling the coordinator. See [deployment and recovery instructions](CAPTIVE_IMPLEMENTATION.md). No new downloads or package dependencies are needed on the verified Pi. The same installer now includes the [manual SOCKS5 proxy](MANUAL_PROXY.md), a restricted `hearth-proxy` account, allowed SSH UIDs, transient unit configuration and offline proxy/UI fixtures.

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

Initial implementation should be read-only preflight/discovery, then package setup, followed by staged networking. The base `--apply` command above is an interface specification. Optional browser provisioning is implemented independently.
