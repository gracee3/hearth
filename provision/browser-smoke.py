"""Offline, unprivileged sandbox smoke test. Run only in the bounded smoke unit."""
import importlib.metadata
import json
import os
from pathlib import Path
import sys

from playwright.sync_api import sync_playwright

expected_version, expected_package = sys.argv[1:]
assert os.geteuid() != 0, "Browser must not run as root"
assert importlib.metadata.version("playwright") == expected_package
assert set(os.listdir('/sys/class/net')) == {'lo'}, "Smoke test must have a private offline network"

# The CDP command-line audit requires --enable-automation in Headless Shell.
with sync_playwright() as playwright:
    browser = playwright.chromium.launch(headless=True, chromium_sandbox=True, args=["--enable-automation"], timeout=30000)
    try:
        assert browser.version == expected_version, browser.version
        page = browser.new_page()
        page.route('**/*', lambda route: route.abort())
        page.set_content('<html><title>Hearth offline</title><label><input type="checkbox" id="accept" onchange="document.getElementById(\'continue\').disabled=!this.checked">Accept synthetic test terms</label><button id="continue" disabled>Continue</button></html>')
        assert page.title() == 'Hearth offline'
        assert page.get_by_role('button', name='Continue').is_disabled()
        page.get_by_label('Accept synthetic test terms').check()
        assert page.get_by_role('button', name='Continue').is_enabled()
        session = browser.new_browser_cdp_session()
        arguments = session.send('Browser.getBrowserCommandLine')['arguments']
        assert '--no-sandbox' not in arguments
        renderers = [item for item in session.send('SystemInfo.getProcessInfo')['processInfo'] if item['type'] == 'renderer']
        assert renderers, "No renderer process observed"
        for renderer in renderers:
            status = Path('/proc', str(renderer['id']), 'status').read_text()
            values = dict(line.split(':', 1) for line in status.splitlines() if ':' in line)
            assert values['Seccomp'].strip() == '2', 'Renderer seccomp sandbox is not active'
            assert values['NoNewPrivs'].strip() == '1'
        print(json.dumps({'browser_version': browser.version, 'playwright': expected_package,
                          'uid': os.geteuid(), 'offline_network': True, 'sandbox_requested': True,
                          'renderer_seccomp': 2, 'renderer_count': len(renderers), 'fixture': 'passed'}))
    finally:
        browser.close()
