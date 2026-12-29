"""Read current PiVAC host metrics locally; no network or hardware writes."""
import math
from pathlib import Path
from client.pivac_agent import read_temperature


def read_host_metrics(thermal_root=Path("/sys/class/thermal"), uptime_path=Path("/proc/uptime")):
    try:
        temperature = read_temperature(thermal_root)
    except (OSError, ValueError):
        temperature = None
    try:
        uptime = float(uptime_path.read_text().split()[0])
        if not math.isfinite(uptime) or uptime < 0:
            uptime = None
    except (OSError, ValueError, IndexError):
        uptime = None
    return dict(temperature_c=temperature, uptime_seconds=uptime)
