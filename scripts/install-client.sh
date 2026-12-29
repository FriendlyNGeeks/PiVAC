#!/bin/sh
# Standalone PiVAC temperature client bootstrap. No controller dependencies.
set -eu
export PATH="${PATH:+$PATH:}/usr/local/sbin:/usr/sbin:/sbin"
for argument in "$@"; do
if [ "$argument" = --help ] || [ "$argument" = -h ]; then
    echo 'Usage: sudo sh install-client.sh [--port 9510] [--bind 0.0.0.0] [--interval 5] [--retention 600] [--zone /sys/class/thermal/thermal_zone0]'
    echo 'Supports systemd or OpenRC; installs Python 3 via apt-get or apk when missing.'
    echo 'Settings are saved in /etc/pivac-client/arguments.json.'
    exit 0
fi
done
if [ "$(id -u)" -ne 0 ]; then
    echo 'Run this saved script with sudo.' >&2
    exit 1
fi
if command -v systemctl >/dev/null && [ -d /run/systemd/system ]; then
    init=systemd
elif command -v rc-service >/dev/null && command -v rc-update >/dev/null; then
    init=openrc
else
    echo 'Supported init system not found: requires running systemd or OpenRC.' >&2
    exit 1
fi
if ! command -v python3 >/dev/null; then
    if command -v apk >/dev/null; then
        apk add --no-cache python3 ca-certificates
    elif command -v apt-get >/dev/null; then
        apt-get update
        apt-get install -y --no-install-recommends python3 ca-certificates
    else
        echo 'Install Python 3 and CA certificates using your package manager and retry.' >&2
        exit 1
    fi
fi
work_dir=$(mktemp -d)
trap 'rm -rf -- "$work_dir"' EXIT
python3 - "$work_dir" <<'PY'
from pathlib import Path
import sys
import urllib.request
url = 'https://raw.githubusercontent.com/FriendlyNGeeks/PiVAC/main/client/pivac_agent.py'
with urllib.request.urlopen(url, timeout=60) as response:
    data = response.read(1024 * 1024)
compile(data, 'pivac_agent.py', 'exec')
(Path(sys.argv[1]) / 'pivac_agent.py').write_bytes(data)
PY
# Validate all arguments before replacing files or restarting a running agent.
python3 - "$work_dir" "$@" <<'PY'
import importlib.util
import json
from pathlib import Path
import sys
root = Path(sys.argv[1])
spec = importlib.util.spec_from_file_location('agent', root / 'pivac_agent.py')
agent = importlib.util.module_from_spec(spec)
spec.loader.exec_module(agent)
settings = Path('/etc/pivac-client/arguments.json')
argv = sys.argv[2:] if len(sys.argv) > 2 else json.loads(settings.read_text()) if settings.exists() else []
args = agent.arguments(argv)
try:
    print('Sensor preflight:', agent.read_temperature(zones=args.zone), 'C')
except (OSError, ValueError) as error:
    print('WARNING:', error, '-- check thermal sysfs or specify --zone. Client will return HTTP 503 until a sensor is readable.', file=sys.stderr)
(root / 'arguments.json').write_text(json.dumps(argv) + '\n')
PY
mkdir -p /opt/pivac-client /etc/pivac-client
chmod 755 /opt/pivac-client /etc/pivac-client
cp "$work_dir/pivac_agent.py" /opt/pivac-client/pivac_agent.py
cp "$work_dir/arguments.json" /etc/pivac-client/arguments.json
chmod 644 /opt/pivac-client/pivac_agent.py /etc/pivac-client/arguments.json
cat > /opt/pivac-client/launch.py <<'PY'
import json
from pathlib import Path
from pivac_agent import main
main(json.loads(Path('/etc/pivac-client/arguments.json').read_text()))
PY
chmod 644 /opt/pivac-client/launch.py
if [ "$init" = systemd ]; then
cat > /etc/systemd/system/pivac-client.service <<'UNIT'
[Unit]
Description=PiVAC CPU/SoC temperature client
After=network.target

[Service]
ExecStart=/usr/bin/python3 /opt/pivac-client/launch.py
DynamicUser=yes
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload
systemctl enable pivac-client.service
systemctl restart pivac-client.service
systemctl is-active --quiet pivac-client.service
echo 'PiVAC client installed. View logs: journalctl -u pivac-client.service'
else
cat > /etc/init.d/pivac-client <<'UNIT'
#!/sbin/openrc-run
description="PiVAC CPU/SoC temperature client"
command="/usr/bin/python3"
command_args="/opt/pivac-client/launch.py"
command_user="nobody"
supervisor="supervise-daemon"
respawn_delay=5
output_log="/var/log/pivac-client.log"
error_log="/var/log/pivac-client.log"
depend() {
    need net
}
UNIT
chmod 755 /etc/init.d/pivac-client
rc-update add pivac-client default
if rc-service pivac-client status >/dev/null 2>&1; then
    rc-service pivac-client restart
else
    rc-service pivac-client start
fi
rc-service pivac-client status
echo 'PiVAC client installed. View logs: /var/log/pivac-client.log'
fi
