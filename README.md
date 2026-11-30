# Hearth

Portable, private household networking on a Raspberry Pi 4. Home is wherever you connect.

The current Pi has a verified headless baseline using systemd-networkd and systemd-resolved. The repository provides read-only SSH preflight and hardware discovery; it does not yet deploy the router or a web portal.

- [Project specification](docs/PROJECT_SPEC.md)
- [Verified Pi baseline](docs/BASELINE.md)
- [Installation and SSH provisioning](docs/INSTALL.md)
- [Alfa Wi-Fi and local admin portal plan](docs/WIFI_PORTAL.md)

```sh
./install.sh --check --identity ~/.ssh/id_ed25519_hearth admin@rpiiv.local
./install.sh --discover --identity ~/.ssh/id_ed25519_hearth admin@rpiiv.local
./install.sh --wifi-discover --identity ~/.ssh/id_ed25519_hearth admin@rpiiv.local
```

Substitute the existing administrative username. Discovery does not scan nearby networks, change interfaces, install packages, or download updates. `--apply` remains unimplemented.
