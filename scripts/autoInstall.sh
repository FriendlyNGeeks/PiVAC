#!/bin/bash
# Public bootstrap: saved scripts and the installed wizard share one implementation.
set -euo pipefail
export PATH="${PATH:+$PATH:}/usr/local/sbin:/usr/sbin:/sbin"
for argument in "$@"; do
    if [ "$argument" = --help ] || [ "$argument" = -h ]; then
        cat <<'HELP'
PiVAC installer and configuration wizard
Usage: sudo bash autoInstall.sh [flags]
  --menu                         Open the interactive menu (default)
  --yes                          Full install without confirmation prompts
  --action ACTION                install, dependencies, mount, interfaces,
                                 source, watchdog, check, modeswitch, rotation, temperature
  --board BOARD                  auto, raspberry-pi, geniatech-xpi3566-zero
  --rotation 0|180                Set persistent TFT orientation
  --configure-mount              Prompt for SMB configuration during install
  --modeswitch                   Opt into Realtek switching (disables Wi-Fi)
  --no-start                    Install without starting the service
  --check                        Inspect board detection without changes
  --temperature-provider SOURCE  prometheus (legacy default) or pivac
  --temperature-port PORT        Provider port: Prometheus 9090, PiVAC 9510
  --temperature-max-age SECONDS  Maximum measurement age (default: 30)
Temperature setup: --action temperature (or menu option 10); --yes skips prompts.
Mount parameters (for --action mount or --configure-mount; omitted fields prompt):
  --share //SERVER/SHARE[/FOLDER]  Remote SMB share; quote paths with spaces
  --mountpoint /ABSOLUTE/PATH     Local directory (prompt default: /mnt/pivac-config)
  --username USER                SMB login name; password is always prompted hidden
  --domain DOMAIN                Optional domain; use --domain "" for none
  --config-file FILENAME         JSON filename (prompt default: remote_config.json)
The installer creates /usr/local/bin/pivac with start/stop/status/wizard commands.
SMB passwords are entered interactively and saved locally in a root-only file.
Examples after installation: pivac --mount --help; pivac install --help
HELP
        exit 0
    fi
done
script_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
if [ "$script_dir" = /opt/pivac/scripts ] && [ -f "$script_dir/installer.py" ]; then
    exec python3 "$script_dir/installer.py" "$@"
fi
if ! command -v python3 >/dev/null 2>&1; then
    echo "Python 3 is required. Install python3 and retry." >&2
    exit 1
fi
work_dir=$(mktemp -d)
trap 'rm -rf -- "$work_dir"' EXIT
# Fetch public source only. Never import local share configuration into this tree.
python3 - "$work_dir" <<'PY'
import io
from pathlib import Path
import sys
import urllib.request
import zipfile
root = Path(sys.argv[1]).resolve()
url = "https://codeload.github.com/FriendlyNGeeks/PiVAC/zip/refs/heads/main"
with urllib.request.urlopen(url, timeout=60) as response:
    archive = zipfile.ZipFile(io.BytesIO(response.read(32 * 1024 * 1024)))
for name in archive.namelist():
    if not (root / name).resolve().is_relative_to(root):
        raise ValueError("Unsafe archive path")
archive.extractall(root)
PY
python3 "$work_dir/PiVAC-main/scripts/installer.py" "$@"
