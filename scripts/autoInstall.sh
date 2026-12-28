#!/bin/bash
# Install PiVAC on Raspberry Pi Zero/Zero 2 or Geniatech XPI-3566-ZERO.
set -euo pipefail
export PATH="${PATH:+$PATH:}/usr/local/sbin:/usr/sbin:/sbin"

board=auto
rotation=
assume_yes=false
start_service=true
mode_switch=false
check_only=false
repo_url=https://github.com/FriendlyNGeeks/PiVAC.git
install_dir=/usr/local/bin/pivac
venv_dir=/opt/pivac-venv

usage() {
    echo "Usage: sudo bash autoInstall.sh [--yes] [--board auto|raspberry-pi|geniatech-xpi3566-zero] [--rotation 0|180] [--modeswitch] [--no-start] [--check]"
}
while [ "$#" -gt 0 ]; do
    case "$1" in
        --yes) assume_yes=true ;;
        --board) [ "$#" -ge 2 ] || { usage; exit 2; }; board=$2; shift ;;
        --rotation) [ "$#" -ge 2 ] || { usage; exit 2; }; rotation=$2; case "$rotation" in 0|180) ;; *) echo "Rotation must be 0 or 180" >&2; exit 2 ;; esac; shift ;;
        --modeswitch) mode_switch=true ;;
        --no-start) start_service=false ;;
        --check) check_only=true ;;
        --help|-h) usage; exit 0 ;;
        *) usage; exit 2 ;;
    esac
    shift
done
if [ "$board" = auto ]; then
    compatible=$(tr '\0' '\n' </proc/device-tree/compatible)
    case "$compatible" in
        *raspberrypi,*) board=raspberry-pi ;;
        *rockchip,rk3566*) board=geniatech-xpi3566-zero ;;
        *) echo "Unsupported board. RK3588 requires a verified pinout/profile." >&2; exit 1 ;;
    esac
fi
case "$board" in
    raspberry-pi|geniatech-xpi3566-zero) ;;
    *) echo "Unknown board profile: $board" >&2; exit 2 ;;
esac
echo "Board profile: $board"
echo "TFT rotation: ${rotation:-board default}"
echo "Realtek USB mode switching: $mode_switch (off by default)"
echo "Install directory: $install_dir; Python environment: $venv_dir"
if "$check_only"; then exit 0; fi
if [ "$EUID" -ne 0 ]; then
    echo "Run this saved script with sudo bash autoInstall.sh (see --help)." >&2
    exit 1
fi
if ! "$assume_yes"; then
    read -r -p "Install and configure PiVAC for $board? [y/N] " response </dev/tty
    case "$response" in y|Y|yes|YES) ;; *) exit 0 ;; esac
fi

# Stop an existing controller before replacing its Python files/dependencies.
was_active=false
if systemctl is-active --quiet pivac.service; then
    was_active=true
    systemctl stop pivac.service
fi
work_dir=$(mktemp -d)
cleanup() {
    result=$?
    rm -rf -- "$work_dir"
    if [ "$result" -ne 0 ]; then
        echo "Installation failed; PiVAC was previously active: $was_active. See the errors above." >&2
    fi
}
trap cleanup EXIT

apt-get update
apt-get install -y --no-install-recommends git python3-venv python3-pip \
    gcc python3-dev python3-libgpiod python3-pil python3-numpy python3-requests \
    i2c-tools fonts-dejavu-core psmisc

git clone --depth 1 --branch main "$repo_url" "$work_dir/source"
if [ "$board" = raspberry-pi ]; then
    if command -v raspi-config >/dev/null 2>&1; then
        raspi-config nonint do_i2c 0
        raspi-config nonint do_spi 0
    fi
fi
if [ -d "$install_dir" ]; then
    backup_dir="${install_dir}.backup.$(date +%Y%m%d%H%M%S)"
    cp -a -- "$install_dir" "$backup_dir"
    echo "Previous installation backed up to $backup_dir"
fi
install -d "$install_dir" /etc/pivac
# Preserve the local fallback data file across upgrades.
if [ -f "$install_dir/default_config.json" ]; then
    cp "$install_dir/default_config.json" "$work_dir/default_config.json"
fi
tar -C "$work_dir/source" --exclude=.git -cf - . | tar -C "$install_dir" -xf -
if [ -f "$work_dir/default_config.json" ]; then
    cp "$work_dir/default_config.json" "$install_dir/default_config.json"
fi
if [ ! -f /etc/pivac/hardware.json ]; then
    printf '{"board":"%s"}\n' "$board" >/etc/pivac/hardware.json
fi
if [ -n "$rotation" ]; then
    python3 - "$rotation" <<'PY'
import json
import sys
from pathlib import Path
path = Path("/etc/pivac/hardware.json")
settings = json.loads(path.read_text())
settings["rotation"] = int(sys.argv[1])
path.write_text(json.dumps(settings, indent=2) + "\n")
PY
fi
python3 -m venv --system-site-packages "$venv_dir"
"$venv_dir/bin/python" -m pip install --no-cache-dir -r "$install_dir/requirements.txt"
"$venv_dir/bin/python" "$install_dir/hardware.py"
install -m 644 "$install_dir/services/pivac.service" /etc/systemd/system/pivac.service
chmod 755 "$install_dir/scripts/rtl8152_modeswitch.sh"
systemctl daemon-reload
if "$mode_switch"; then
    apt-get install -y --no-install-recommends usb-modeswitch network-manager
    install -m 644 "$install_dir/services/rtl8152_modeswitch.service" /etc/systemd/system/
    systemctl daemon-reload
    systemctl enable rtl8152_modeswitch.service
    systemctl restart rtl8152_modeswitch.service
else
    # Disable any old boot-time mode-switch helper; do not change network state.
    if systemctl cat rtl8152_modeswitch.service >/dev/null 2>&1; then
        systemctl disable rtl8152_modeswitch.service
    fi
fi
# Check buses before starting. Raspberry Pi bus enablement may require a reboot.
effective_board=$(cd "$install_dir" && "$venv_dir/bin/python" -c 'from hardware import load_config; print(load_config()["board"])')
read -r i2c_bus spi_bus spi_device < <(cd "$install_dir" && "$venv_dir/bin/python" -c 'from hardware import load_config; c=load_config(); print(c["i2c_bus"], c["spi_bus"], c["spi_device"])')
systemctl enable pivac.service
if [ ! -e "/dev/i2c-$i2c_bus" ] || [ ! -e "/dev/spidev$spi_bus.$spi_device" ]; then
    echo "I2C/SPI device missing for $effective_board. Reboot if buses were just enabled, then check: systemctl status pivac"
    exit 1
fi
if "$start_service"; then
    systemctl restart pivac.service
    sleep 3
    systemctl is-active --quiet pivac.service
    systemctl --no-pager --full status pivac.service
    echo "PiVAC started. Check the TFT and configured fan channels; logs: journalctl -u pivac -f"
else
    echo "Installed. Start when ready: sudo systemctl start pivac"
fi
