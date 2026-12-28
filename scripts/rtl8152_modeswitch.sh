#!/bin/bash

export PATH="${PATH:+$PATH:}/usr/local/sbin:/usr/sbin:/sbin"

for required_command in usb_modeswitch nmcli; do
    if ! command -v "$required_command" >/dev/null 2>&1; then
        echo "Required command not found: $required_command (checked PATH including /usr/sbin)" >&2
        exit 1
    fi
done

# Run usb_modeswitch command to put the adapter in NIC mode.
# Source: https://forum.manjaro.org/t/sabrent-usb-2-5g-ethernet-adapter-realtek-8152-chipset-drivers-from-aur/55483
# https://forums.raspberrypi.com/viewtopic.php?t=334527
# DEPRECEATED | sh -c "ip link set wlan0 down"

usb_modeswitch -v 0bda -p 8151 -M 555342430860d9a9c0000000800006e0000000000000000000000000000000 || exit 1
nmcli radio wifi off
