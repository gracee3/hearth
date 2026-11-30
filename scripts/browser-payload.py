#!/usr/bin/env python3
"""Serialize the reviewed optional provisioner for in-memory SSH execution."""
import json
from pathlib import Path
import sys

mode = sys.argv[1]
if mode not in ('check', 'plan', 'apply', 'rollback'):
    raise SystemExit('Unsupported browser mode')
root = Path(__file__).resolve().parents[1]
json.dump({'mode': mode, 'source': (root / 'scripts/provision-browser.py').read_text(),
           'lock': json.loads((root / 'provision/browser-lock.json').read_text()),
           'requirements': (root / 'provision/browser-requirements.lock').read_text(),
           'smoke': (root / 'provision/browser-smoke.py').read_text()}, sys.stdout)
