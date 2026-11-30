# Optional browser provisioning

This implements captive-portal milestones 1–2 only. It installs a pinned browser capability and validates it using synthetic local HTML. It does not visit or submit provider portals, enable a worker service, configure WAN isolation, or add dashboard approval controls. Those are now implemented separately by the [optional portal engine](CAPTIVE_IMPLEMENTATION.md); this browser module remains dependency provisioning only. See the [captive-portal milestones](CAPTIVE_PORTALS.md#implementation-milestones).

## Commands

Run from the workstation against an existing trusted SSH host, using its administrative account and passwordless sudo:

```sh
./install.sh --browser --plan --identity ~/.ssh/id_ed25519_hearth admin@rpiiv.local
./install.sh --browser --apply --identity ~/.ssh/id_ed25519_hearth admin@rpiiv.local
./install.sh --browser --check --identity ~/.ssh/id_ed25519_hearth admin@rpiiv.local
./install.sh --browser --rollback --identity ~/.ssh/id_ed25519_hearth admin@rpiiv.local
```

`check` and `plan` do not write, download, refresh APT indexes, launch browsers, or restart services. They verify the installed tree against its manifest, the requested lock/fixture/requirements identity, required native packages, compatibility links and worker account/state. Check exits 1 for drift. Plan reports uncached download bytes and simulates missing APT packages using existing indexes. These modes use sudo to read protected metadata consistently.

`apply` verifies Debian 13 ARM64 and CPython 3.13. A healthy repeat returns `changed: false` before opening a lock or writing anything. Otherwise it locks provisioning, checks free space, installs only missing reviewed native packages without recommendations, verifies artifacts, builds a new release and runs an offline sandbox smoke test before atomically switching `browser-current`. It does not run apt update or general upgrades. An interrupted or failed candidate stays inactive; retry creates another candidate. Existing profiles, sessions and approvals are preserved.

`rollback` validates and smoke-tests the previous intact release against its own lock before switching the pointer. It needs no downloads. A second rollback swaps back when both releases remain intact. Check may report a requested-version mismatch after rolling back; use that release's matching repository revision to retain it, or apply the current revision to upgrade again. A corrupt previous release is refused. Fresh installs have no previous release.

## Pins and dependency review

[The reviewed lock](../provision/browser-lock.json) records exact binary wheel URLs, sizes and SHA-256 hashes; Chromium Headless Shell version/revision; auxiliary FFmpeg revision; and native package names. [Requirements](../provision/browser-requirements.lock) are fully pinned and hash checked. The installed inventory records all resolved Python distributions and native package versions. Playwright and its browser must be reviewed and updated together; there are no runtime downloads or automatic browser updates.

Playwright 1.65.2's actual ARM64 wheel manifest specifies Chromium Headless Shell 159.0.8154.6, revision 1255. Its CLI supports `install --no-remove --only-shell chromium` and also installs FFmpeg 1013. No full Chromium, Firefox, WebKit, standalone Node/npm, desktop or display server is installed. The Python wheel includes its internal Node driver.

The pinned `install-deps --dry-run chromium` list includes Xvfb, display-server dependencies and broad language font bundles. We deliberately use the driver's Debian 13 Chromium native-library list plus basic font libraries/Liberation fonts, Python venv and libatomic instead. This subset passed the real headless sandbox test; all required APT packages were already installed on this Pi, so provisioning added zero APT packages. The installer never blindly calls `install-deps`.

Wheel hashes come from PyPI release metadata. Browser archive hashes were calculated from the initial official HTTPS downloads and frozen in the reviewed lock; they are not upstream signed digests. Subsequent builds verify those exact bytes. Verified wheels and archives remain under `/var/cache/hearth/browser-wheels` and `browser-archives` for offline repair. The official Playwright installer extracts archives from a temporary loopback-only mirror serving those verified files. No browser re-download is needed when the cache is valid.

## Ownership, validation and recovery

Root owns immutable code/browser releases under `/opt/hearth/browser-releases/<identity>-<unique>/`. `/opt/hearth/browser-current` selects the active release, with `/opt/hearth/venv` and `/opt/hearth/browsers` compatibility links. An intact replaced release is retained as `browser-previous`. Each release contains its lock, requirements, install log, inventory and a content/mode/owner manifest. Check detects corruption, missing components and unexpected additions; apply repairs owned releases by replacement. Unmanaged compatibility paths and pointers outside the release directory are refused. Concurrent mutation is refused by an advisory lock.

The dedicated system account `hearth-portal` has no login shell and private mode-0700 state at `/var/lib/hearth/portals`. The existing `hearth-portal.service` dashboard keeps its separate `hearth-web` account. Provisioning enables no services. No credentials or provider profiles belong in the repository.

The synthetic smoke runs as `hearth-portal` in a temporary systemd unit with an offline private network (loopback only), read-only system/home protection, private temp/devices, no capabilities, no-new-privileges, a 1 GiB memory limit, 256 tasks, 200% CPU quota and a 90-second deadline. It launches with `chromium_sandbox=True`, checks the exact browser version, exercises a local checkbox/button fixture without submission, verifies absence of `--no-sandbox` and checks renderer seccomp/no-new-privileges through `/proc`. The unit kills its entire process group when finished. This proves offline provisioning constraints; WAN-bound production networking is implemented separately by the optional captive engine; it is not exercised by this provisioning smoke.

Failed staging releases can be inspected through `install.log` when available and systemd's journal. They are retained for diagnosis, never automatically selected. Once recovery is verified, administrators may remove specific inactive failed releases; never remove the current or previous target. Retained releases and caches intentionally consume disk space.

Local contract tests:

```sh
python3 -m unittest discover -s tests -v
bash -n install.sh
```

They cover fresh/repeat installs, no-write/no-network checks, interrupted builds, drift repair, rollback, artifact rejection, unsafe paths, platform refusal and SSH dispatch. See the committed [Pi validation inventory](../provision/observed-pi.json) for actual measurements.

On 2026-11-30, the official artifact payloads totaled 186,085,041 bytes (about 177.5 MiB). Both verified builds reused that cache and needed zero additional artifact downloads or APT packages. The active release occupied 473,136 KiB (about 462 MiB); its previous verified release occupied 473,140 KiB. Retained wheel/archive caches occupied 181,744 KiB combined. Two verified releases plus caches therefore use about 1.08 GiB. Failed inspection/staging artifacts from the initial command-line audit failure were removed after recovery. Rollback in both directions passed; the final requested release is active. Repeat apply preserved all observed owned-tree/state modification times and sizes, and synthetic install-log drift was detected and restored. All 23 workstation tests passed. Existing SSH, trusted bridge and authenticated dashboard were rechecked; no browser worker processes remained.
