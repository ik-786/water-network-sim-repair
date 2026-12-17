#!/bin/bash
# Reference solution: replaces the simulator package in /app with the corrected one.
set -euo pipefail
APP_DIR="${APP_DIR:-/app}"
rm -rf "$APP_DIR/netsim"
cp -r "$(dirname "$0")/netsim" "$APP_DIR/netsim"
find "$APP_DIR/netsim" -name '__pycache__' -prune -exec rm -rf {} +
