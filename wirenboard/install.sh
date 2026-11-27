#!/bin/sh
# Install a trusted, locally built RF-disabled package; never auto-start.
set -eu
APP=/opt/tractor-wb7-demo
UNIT=/etc/systemd/system/tractor-wb7-demo.service
die() { printf '%s\n' "$*" >&2; exit 1; }
[ "$#" -eq 2 ] && [ "$1" = "--install-demo" ] || die "usage: sh install.sh --install-demo PACKAGE_DIR"
[ "$(id -u)" -eq 0 ] || die "Run as root after reviewing the package"
PKG=$(realpath "$2")
[ -d "$PKG" ] && [ -f "$PKG/.wb7-demo-package" ] || die "Missing demo package"
[ "$(cat "$PKG/.wb7-demo-package")" = tractor-wb7-demo-v1 ] || die "Invalid marker"
[ ! -e "$APP" ] && [ ! -L "$APP" ] || die "Existing installation; uninstall first"
[ ! -e "$UNIT" ] && [ ! -L "$UNIT" ] || die "Existing unit; refusing overwrite"
[ -z "$(find "$PKG" ! -type f ! -type d -print -quit)" ] || die "Package contains links or special files"
for file in tractor-wb7-demo.service demo.env bin/simulate_daemon web_control/controller.py web_control/server.py web_control/static/index.html wirenboard/simulated_mqtt.py; do
    [ -f "$PKG/$file" ] || die "Missing $file"
done
/usr/bin/python3 -c 'import sys; assert sys.version_info >= (3, 9); import paho.mqtt.client' ||
    die "Need Python 3.9+ and python3-paho-mqtt (install separately)"
command -v systemctl >/dev/null || die "systemd required"
systemctl show -p Version --value >/dev/null || die "systemd manager unavailable"
# The caller must trust and control PKG; no root execution of its Python/C++ code.
stage=$(mktemp -d /opt/.tractor-wb7-demo.XXXXXX)
app_created=0
unit_created=0
rollback() {
    rc=$?
    trap - EXIT
    if [ "$rc" -ne 0 ]; then
        [ "$unit_created" -eq 0 ] || rm -f -- "$UNIT"
        [ "$app_created" -eq 0 ] || rm -rf -- "$APP"
        systemctl daemon-reload >/dev/null 2>&1 || :
    fi
    [ ! -d "$stage" ] || rm -rf -- "$stage"
    exit "$rc"
}
trap rollback EXIT
trap 'exit 1' HUP INT TERM
cp -R -- "$PKG/." "$stage/"
chown -R root:root "$stage"
find "$stage" -type d -exec chmod 0755 {} +
find "$stage" -type f -exec chmod 0644 {} +
chmod 0755 "$stage/bin/simulate_daemon"
# Install only the declared fixed unit, no arbitrary system files.
mv -T --no-clobber "$stage" "$APP"
[ ! -d "$stage" ] || die "Installation path appeared during install"
app_created=1
(set -C; cat "$APP/tractor-wb7-demo.service" > "$UNIT") || die "Unit installation failed"
unit_created=1
chmod 0644 "$UNIT"
systemctl daemon-reload
printf '%s\n' 'Installed simulation only. Start explicitly: systemctl start tractor-wb7-demo.service'
printf '%s\n' 'Autostart not enabled. No broker, GPIO, SPI or USB settings changed.'
