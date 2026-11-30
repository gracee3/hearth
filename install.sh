#!/usr/bin/env bash
set -euo pipefail
usage() { echo "Usage: bash install.sh [--check|--discover|--apply] user@host"; }
mode=check
case "${1:-}" in
  --help|-h) usage; exit 0 ;;
  --check|--discover|--apply) mode=${1#--}; shift ;;
esac
[[ $# == 1 && "$1" =~ ^[a-zA-Z0-9_.@:%-]+$ && "$1" != -* ]] || { usage >&2; exit 2; }
[[ "$mode" != apply ]] || { echo "Apply is not implemented." >&2; exit 2; }
root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
command -v ssh >/dev/null || { echo "OpenSSH client required" >&2; exit 1; }
script=preflight
[[ "$mode" != discover ]] || script=discover
ssh -T -a -x -o BatchMode=yes -o StrictHostKeyChecking=yes -o ConnectTimeout=10 -o ServerAliveInterval=10 -o ServerAliveCountMax=3 -- "$1" 'bash -s' < "$root/scripts/$script.sh"
