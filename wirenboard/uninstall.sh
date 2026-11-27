#!/bin/sh
# Remove only this demo service and its private package.
set -eu
APP=/opt/tractor-wb7-demo
UNIT=/etc/systemd/system/tractor-wb7-demo.service
die() { printf '%s\n' "$*" >&2; exit 1; }
[ "$#" -eq 1 ] && [ "$1" = "--remove-demo" ] || die "usage: sh uninstall.sh --remove-demo"
[ "$(id -u)" -eq 0 ] || die "Run as root"
[ -d "$APP" ] && [ ! -L "$APP" ] && [ -f "$APP/.wb7-demo-package" ] || die "No recognized installation"
[ "$(cat "$APP/.wb7-demo-package")" = tractor-wb7-demo-v1 ] || die "Invalid marker"
[ -f "$UNIT" ] && [ ! -L "$UNIT" ] && cmp -s "$UNIT" "$APP/tractor-wb7-demo.service" || die "Unit missing/modified; inspect manually"
systemctl disable --now tractor-wb7-demo.service
rm -f -- "$UNIT"
rm -rf -- "$APP"
systemctl daemon-reload
printf '%s\n' 'Demo removed. Broker configuration and retained MQTT metadata were not changed.'
