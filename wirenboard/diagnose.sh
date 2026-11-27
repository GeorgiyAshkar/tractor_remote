#!/bin/sh
# Passive inventory only. Does not open SPI or request GPIO lines.
set -u
section() { printf '\n=== %s ===\n' "$1"; }
show() { if [ -r "$1" ]; then cat "$1"; else printf 'unavailable: %s\n' "$1"; fi; }
section "Model"
if [ -r /proc/device-tree/model ]; then tr -d '\000' < /proc/device-tree/model; printf '\n'; fi
show /etc/wb-release
section "OS"
show /etc/os-release
uname -m
uname -r
command -v python3 >/dev/null && python3 --version
section "SPI nodes and buses"
ls -ld /dev/spidev* /sys/class/spi_master/* /sys/bus/spi/devices/* 2>/dev/null || :
section "SPI identity (sysfs only)"
for entry in /sys/class/spidev/spidev*; do
    [ -e "$entry" ] || continue
    printf '%s -> ' "/dev/${entry##*/}"
    readlink -f "$entry/device" || :
    show "$entry/dev"
done
section "GPIO chip metadata"
ls -ld /dev/gpiochip* 2>/dev/null || :
if command -v gpioinfo >/dev/null; then gpioinfo; else printf 'gpioinfo unavailable\n'; fi
section "Module configuration"
show /etc/wb-hardware.conf
section "Module UART nodes"
ls -l /dev/ttyMOD* 2>/dev/null || :
section "Installed packages"
if command -v dpkg-query >/dev/null; then dpkg-query -W 'wb-*' 'libgpiod*' 'gpiod' 2>/dev/null || :; fi
printf '\nReview output before sharing: module configuration may contain local details.\n'
