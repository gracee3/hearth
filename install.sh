#!/usr/bin/env bash
set -euo pipefail
usage() { echo "Usage: bash install.sh [--check|--discover|--wifi-discover|--apply] [--identity KEY] user@host"; }
mode=check
identity=
while [[ $# -gt 0 ]]; do
  case "$1" in
    --help|-h) usage; exit 0 ;;
    --check|--discover|--wifi-discover|--apply) mode=${1#--}; shift ;;
    --identity)
      [[ $# -ge 2 && -r "$2" && -f "$2" ]] || { echo "--identity requires a readable key file" >&2; exit 2; }
      identity=$2; shift 2 ;;
    --*) usage >&2; exit 2 ;;
    *) break ;;
  esac
done
[[ $# == 1 && "$1" =~ ^[a-zA-Z0-9_.@:%-]+$ && "$1" != -* ]] || { usage >&2; exit 2; }
[[ "$mode" != apply ]] || { echo "Apply is not implemented." >&2; exit 2; }
root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
command -v ssh >/dev/null || { echo "OpenSSH client required" >&2; exit 1; }
script=preflight
[[ "$mode" != discover ]] || script=discover
[[ "$mode" != wifi-discover ]] || script=discover-wifi
ssh_options=(-T -a -x -o BatchMode=yes -o StrictHostKeyChecking=yes -o ConnectTimeout=10 -o ServerAliveInterval=10 -o ServerAliveCountMax=3)
[[ -z "$identity" ]] || ssh_options+=(-i "$identity" -o IdentitiesOnly=yes)
ssh "${ssh_options[@]}" -- "$1" 'bash -s' < "$root/scripts/$script.sh"
