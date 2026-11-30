#!/usr/bin/env python3
"""Package reviewed feature files; no shell interpolation or runtime downloads."""
import json
from pathlib import Path
import subprocess
import sys
root = Path(__file__).resolve().parents[1]
mode = sys.argv[1]
if mode not in ('check', 'plan', 'apply', 'rollback'):
    raise SystemExit('Unsupported captive mode')
paths = ['captive/proxy_fixture.py', 'captive/manual.py', 'captive/manual_isolation.py', 'captive/socks.py', 'captive/model.py', 'captive/isolation.py', 'captive/broker.py', 'captive/worker.py',
         'profiles/watchguard-acceptance-v1.json', 'tests/fixtures/samuels-watchguard.html',
         'portal/server.py', 'portal/wifi.py', 'portal/index.html', 'portal/app.js', 'portal/style.css', 'config/systemd/hearth-captive.service']
json.dump({'mode': mode, 'source': (root / 'scripts/provision-captive.py').read_text(),
           'files': {Path(p).name: (root / p).read_text() for p in paths},
           'browser': json.loads(subprocess.check_output([sys.executable, str(root / 'scripts/browser-payload.py'), 'check']))}, sys.stdout)
