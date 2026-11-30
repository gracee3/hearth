# Captive portal automation and provisioning

Decision date: 2026-11-30. Status: milestones 1–4 and the Alfa stage of milestone 5 implemented; offline browser fixtures and live isolated detection/HTTPS verification validated. Live authentication requires appropriate approval. This extends [WIFI_PORTAL.md](WIFI_PORTAL.md) and the existing dashboard, not a replacement for the current network stack.

## Dependency baseline

Target: existing Raspberry Pi 4, 4 GB RAM, Debian 13 (trixie) ARM64, system Python 3.13.x (verify actual patch version before installation). Keep Python for the application; Rust migration is deferred unless justified. No standalone Node.js/npm, frontend build, desktop or display server. Playwright's Python wheel includes an internal Node driver.

| Component | Initial target |
|---|---|
| Python | Debian-managed 3.13.x |
| Playwright | 1.65.2, official ARM64 binary wheel |
| Chromium Headless Shell | 159.0.8154.6, Playwright revision 1255 |
| Other browser engines | None |

Sources: [PyPI release](https://pypi.org/project/playwright/1.65.2/), [upstream release notes](https://github.com/microsoft/playwright-python/releases), [supported platforms](https://playwright.dev/python/docs/intro), [browser installation](https://playwright.dev/python/docs/browsers). Verify the bundled browser manifest and actual launched version; do not silently substitute a different browser. These pins are a starting baseline, not a permanent security freeze.

## Agent handoff: initial installation

Inspect OS, architecture, Python version, free memory/disk, package state, time synchronization and working management connection. Use an explicitly approved unmetered or otherwise suitable internet path for dependency downloads. APT metadata may be stale; preview package operations, refresh only as necessary, record changes, avoid unrelated upgrades or removals. Keep the trusted LAN, SSH, AP, dashboard, routing, firewall and existing service state intact.

Illustrative commands (not yet executed or an idempotent installer):

```sh
uname -m
cat /etc/os-release
python3 --version
free -h
df -h /
sudo apt-get -s install --no-install-recommends python3-venv libatomic1
sudo apt-get install --no-install-recommends python3-venv libatomic1
sudo python3 -m venv /opt/hearth/venv
sudo /opt/hearth/venv/bin/python -m pip install --only-binary=:all: playwright==1.65.2
sudo /opt/hearth/venv/bin/python -m playwright install-deps --dry-run chromium
# Review the package list and approve any additional dependencies before applying.
sudo /opt/hearth/venv/bin/python -m playwright install-deps chromium
sudo env PLAYWRIGHT_BROWSERS_PATH=/opt/hearth/browsers \
  /opt/hearth/venv/bin/python -m playwright install --only-shell chromium
```

Validate command support and dependency list on the actual platform. If install-deps includes desktop-oriented extras, review whether they are necessary rather than blindly expanding the baseline. No full Chromium, Firefox or WebKit. Do not disable the browser sandbox to make installation pass.

Proposed locations: root-owned /opt/hearth/venv, /opt/hearth/browsers, /opt/hearth/portal; /etc/hearth/portals/profiles for configuration; /var/lib/hearth/portals for private approvals, sessions and history. Use a dedicated unprivileged worker account (proposed hearth-portal), restrictive writable state, and read-only installed code/browser. Set PLAYWRIGHT_BROWSERS_PATH explicitly for the worker. Browser must not run as root.

Offline smoke test, run as the worker with the same environment and sandbox constraints as intended production:
```python
from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    browser = p.chromium.launch(headless=True, chromium_sandbox=True)
    try:
        page = browser.new_page()
        page.set_content("<html><title>Hearth</title></html>")
        assert page.title() == "Hearth"
        print(browser.version)
        assert browser.version == "159.0.8154.6"
    finally:
        browser.close()
```

Also run pip check, verify package/browser versions, confirm no lingering processes and recheck SSH/dashboard/LAN. Report failures including sandbox or ARM compatibility; do not weaken security or change architecture silently.

## Permanent installation contract

All manual provisioning decisions must be captured in the repo and migrated into install.sh or its owned provisioning modules. Keep existing check/discovery modes read-only. Design explicit plan/check/apply semantics; optional portal capability may be installed independently of base routing. No downloads or mutations on a converged second apply, no unconditional service restarts, no implicit service enablement during dependency provisioning. Detect missing, mismatched or corrupt installations and repair only owned components. Use a lock and staged/atomic replacement for upgrades, preserve prior working versions until smoke tests pass, and document rollback. Do not overwrite user profiles, secrets or approvals. Record exact resolved Python packages (including transitive dependencies), wheel hashes, browser manifest/revision, installed APT packages/versions, and relevant OS/account/path changes; maintain a reviewed lock/manifest for future repeatable builds. Use binary wheels, trusted sources and hash verification for the final locked installer. Record observed disk/download usage and test results without secrets. Document intentional deviations and update baseline/install docs as changes occur.

Browser security updates are explicit, reviewed and tested; Playwright/browser move together. No runtime downloads or automatic package updates; periodically review security advisories and avoid using known-vulnerable builds. Installer tests should cover fresh install, unchanged repeat, interrupted install, drift, rollback and offline check.

## Portal engine

Implement as Python on-demand worker, initially Playwright rather than reverse-engineered HTTP POSTs. No LLM or cloud dependency. Existing standard-library dashboard and control boundary remain. Use a single bounded browser job initially, fresh context by default; persist sessions only where justified and protect them as credentials. Close browser/driver after completion. Enforce timeout, resource limits, sandbox, unprivileged execution and network isolation from LAN/admin services and other WANs.

Per WAN: association -> DHCP/DNS -> interface-specific probe -> captive/online/degraded. Support RFC 8910/8908 where available and bounded HTTP redirect/unexpected-body detection. Independently verify public HTTPS with certificate checks and expected response through the same WAN before admitting it into the routing pool. Distinguish DNS failure, captive, offline and uncertain results; no assumption that HTTP submission succeeded. Cancel stale work on link/profile changes; use bounded retries and backoff.

Use policy routing or network namespaces so browser, proxy, probes and DNS cannot accidentally use a healthy alternative WAN. Fail closed if isolation cannot be verified. Never expose provider HTML under the dashboard origin, privileged URL-fetch APIs or arbitrary script execution. Portal content is untrusted.

### Declarative profiles and DOM inspection

Use versioned JSON profiles (standard library, no YAML dependency initially). Separate generic provider templates from network-specific approvals. Match SSID/network context, approved portal origin and DOM signatures; SSID alone is insufficient. Store normalized terms hash and explicit operator approval; unknown/changed terms, origin changes, unexpected fields, CAPTCHA, payments or uncertain plans require intervention. Do not bypass provider restrictions. Credentials, cookies and tokens remain outside source control and logs.

Inspect rendered DOM roles, labels, form structure, input types, visible terms and submit controls; propose a bounded list of actions (check/click/fill approved secret reference/wait). Do not execute guessed actions on new portals without approval. Validate each step against expected page and origin. No arbitrary JavaScript in profiles. Avoid automatic filling of secrets on insecure or unexpected origins.

First target: Samuels Public Library, WatchGuard-style page. Observed uploaded HTML title Samuel Public WiFi; form #hsFormId POST /wgcgi.cgi; terms #hsEulaTxtId; checkbox #hsAcceptCkbId; Continue #hsContinueId initially disabled; JavaScript enables it and supplies dynamic redirect/language inputs. No login credential fields in supplied snapshot. Example actions after approval:
```json
[{"check":"#hsAcceptCkbId"},{"click":"#hsContinueId"}]
```
Use a sanitized synthetic fixture reproducing these mechanics, not live URLs, credentials or full third-party policy text. Test initial recognition, checkbox enabling submit, changed terms, wrong origin, unexpected credential/CAPTCHA fields, submission failure and independent connectivity verification. No live submission in offline tests. DCHOPE is a second candidate, informed by gracee3/dchope-wifi's scoped routing, explicit consent and verified connectivity; no code reuse required.

### Manual fallback

The Alfa implementation now provides explicitly started, expiring SOCKS5 TCP web sessions through an SSH-forwarded, peer-UID-checked Unix socket. See [manual proxy operation, isolation and validation](MANUAL_PROXY.md). Other WANs and routing-pool integration remain future work.

Provide temporary authenticated SOCKS5 access per WAN for laptop-assisted authentication and diagnostics. Proposed ports 1081 Wi-Fi, 1082 Starlink, 1083 Nighthawk, 1084 Android tether; final allocation configurable. Restrict to trusted management clients (prefer SSH tunnel or explicit authenticated enablement), never WAN ingress; proxy DNS through selected uplink, prevent fallback and block access to internal management networks. Tear down or expire after use. Dedicated browser profile on laptop; other household traffic unchanged. Verify success independently and account for provider device/session binding or restrictions. Manual auth does not automatically record consent or a replayable profile; operator can approve a proposed profile separately.

Dashboard shows per-WAN state, portal recognition, required actions, review/approve, retry and manual login. No credentials in logs, URLs or status. Preserve dashboard access even if every WAN fails.

## Implementation milestones

Milestones 1–2 are implemented and verified on the Pi; see [the provisioning guide](BROWSER_PROVISIONING.md) and [observed inventory](../provision/observed-pi.json). Milestones 3–4 are implemented as a combined functional milestone; see [the implementation and validation guide](CAPTIVE_IMPLEMENTATION.md). The initial Alfa SOCKS fallback is implemented; broader WAN/routing integration and approved live authentication validation remain pending. See [milestone 5 implementation](MANUAL_PROXY.md). No live portal forms were submitted during implementation.

1. Install and verify pinned browser environment on Pi; commit actual provisioning decisions and inventory summary; no live portal submission yet.
2. Add idempotent provisioning module, lock/manifest and tests; keep base installer lightweight.
3. Implement WAN-bound detection and isolated browser worker; offline fixture tests.
4. Add declarative profiles, DOM inspection, approval and dashboard controls.
5. Add per-WAN SOCKS fallback and routing integration; test isolation with multiple uplinks.
6. Conduct explicit authorized live tests and document results, limitations and rollback.

The linked inventory and implementation records distinguish installed capabilities, offline tests, live read-only diagnostics and the still-pending live authentication test.
