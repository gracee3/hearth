#!/usr/bin/env bash
set -euo pipefail
usage() { echo "Usage: bash install.sh [--check|--discover|--wifi-discover|--apply] [--browser] [--plan|--rollback] [--identity KEY] user@host"; }
mode=check
identity=
browser=0
while [[ $# -gt 0 ]]; do
  case "$1" in
    --help|-h) usage; exit 0 ;;
    --check|--discover|--wifi-discover|--apply|--plan|--rollback) mode=${1#--}; shift ;;
    --browser) browser=1; shift ;;
    --identity)
      [[ $# -ge 2 && -r "$2" && -f "$2" ]] || { echo "--identity requires a readable key file" >&2; exit 2; }
      identity=$2; shift 2 ;;
    --*) usage >&2; exit 2 ;;
    *) break ;;
  esac
done
[[ $# == 1 && "$1" =~ ^[a-zA-Z0-9_.@:%-]+$ && "$1" != -* ]] || { usage >&2; exit 2; }
if [[ "$browser" == 0 ]]; then
  [[ "$mode" != apply ]] || { echo "Base apply is not implemented; optional browser provisioning requires --browser." >&2; exit 2; }
  [[ "$mode" != plan && "$mode" != rollback ]] || { echo "This mode requires --browser." >&2; exit 2; }
else
  [[ "$mode" == check || "$mode" == plan || "$mode" == apply || "$mode" == rollback ]] || { echo "Unsupported browser mode." >&2; exit 2; }
fi
root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
command -v ssh >/dev/null || { echo "OpenSSH client required" >&2; exit 1; }
script=preflight
[[ "$mode" != discover ]] || script=discover
[[ "$mode" != wifi-discover ]] || script=discover-wifi
ssh_options=(-T -a -x -o BatchMode=yes -o StrictHostKeyChecking=yes -o ConnectTimeout=10 -o ServerAliveInterval=10 -o ServerAliveCountMax=3)
[[ -z "$identity" ]] || ssh_options+=(-i "$identity" -o IdentitiesOnly=yes)
if [[ "$browser" == 1 ]]; then
  command -v python3 >/dev/null || { echo "Workstation Python 3 required to package browser provisioning." >&2; exit 1; }
  # JSON is read from stdin; no payload or user-controlled value is shell code.
  python3 "$root/scripts/browser-payload.py" "$mode" | ssh "${ssh_options[@]}" -- "$1" \
    'sudo -n python3 -c '\''import json,sys; p=json.load(sys.stdin); exec(compile(p["source"],"<hearth-browser-provision>","exec"),{"__name__":"__main__","PAYLOAD":p})'\'''
  exit $?
fi
ssh "${ssh_options[@]}" -- "$1" 'bash -s' < "$root/scripts/$script.sh"
