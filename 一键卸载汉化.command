#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
xattr -dr com.apple.quarantine . >/dev/null 2>&1 || true
exec bash ./uninstall.sh "$@"
