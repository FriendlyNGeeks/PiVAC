# Temperature providers and standalone client

PiVAC supports exactly two temperature providers: `prometheus` (default port
9090) and `pivac` (the direct client, default port 9510). Existing JSON files
without a `Provider` field continue to use Prometheus unless controller defaults
are explicitly configured. Fan channel/group assignments and remote SMB JSON
loading are unchanged.

## Install on each monitored board

Download the installer from the repository's `main` branch:

```sh
wget -O /tmp/pivac-client-install.sh https://raw.githubusercontent.com/FriendlyNGeeks/PiVAC/main/scripts/install-client.sh
sudo sh /tmp/pivac-client-install.sh --port 9510
```

On Alpine, run the second command as root (`sh /tmp/pivac-client-install.sh
--port 9510`), or use `doas` if configured. Bash is not required. The installer
detects running systemd (Debian/Ubuntu) or OpenRC (Alpine), and installs Python 3
and CA certificates using `apt-get` or `apk` if Python is missing. If Python is
already installed, working HTTPS CA certificates are also required for download.
The client uses Python's standard library. It does not install PiVAC controller
dependencies, Prometheus, node_exporter, or LM Sensors. It needs no fan/GPIO
access on the monitored board.

For manual testing from a checkout, run
`python3 client/pivac_agent.py --port 9510` without installing a service.

Optional settings (supply the complete desired argument set):

```sh
sudo sh /tmp/pivac-client-install.sh --port 9520 --bind 192.168.2.151 --interval 5 --retention 600
```

Ports must be 1024..65535 because the service runs unprivileged. Default bind is
`0.0.0.0` (all IPv4 interfaces). This is an unauthenticated, read-only LAN HTTP
endpoint: allow access to the selected TCP port only from the controller using
your existing firewall/network rules. The installer does not modify firewall
rules. `--bind 127.0.0.1` permits local-only testing.

Files are installed under `/opt/pivac-client`, with arguments in
`/etc/pivac-client/arguments.json`. Re-running without arguments preserves saved
arguments; supplying arguments replaces the full set. Invalid arguments are
rejected before the existing installation/service is changed. Updates restart
the service and clear in-memory history. Boot startup and process restart
recovery are enabled automatically:

```sh
# Debian/Ubuntu systemd
systemctl status pivac-client.service
journalctl -u pivac-client.service
sudo systemctl restart pivac-client.service

# Alpine OpenRC
rc-service pivac-client status
cat /var/log/pivac-client.log
rc-service pivac-client restart
```

The systemd service uses a dynamic unprivileged user; OpenRC uses `nobody` with
`supervise-daemon` restart recovery. Thermal files must be readable by that user.

## What command reads the temperature?

The agent reads `/sys/class/thermal/thermal_zone*/type` and `temp` directly in
Python, converting kernel millidegrees to Celsius. There is no `sensors`
subprocess and no LM Sensors requirement. You can inspect the same files:

```sh
for zone in /sys/class/thermal/thermal_zone*; do
    printf '%s: ' "$zone"
    cat "$zone/type" "$zone/temp"
done
```

It prefers zones whose type contains `cpu`, `soc`, `package`, or `pkg`, and uses
the hottest valid matching zone. It never assumes `thermal_zone0` is the CPU.
When none of the types match, it uses the hottest readable thermal zone; verify
that selection on boards with vendor-specific names. If matching CPU/SoC zones
exist but all fail, it reports an error rather than substituting a GPU reading.
Select explicit zone directories for unusual boards (repeat `--zone` to select
multiple sensors):

```sh
sudo sh /tmp/pivac-client-install.sh --port 9510 --zone /sys/class/thermal/thermal_zone1
```

Sensor availability depends on the board's kernel driver and device tree, not
whether userspace is Alpine, Ubuntu, or Debian. A missing sensor cannot be fixed
by merely installing LM Sensors. This implementation reads thermal sysfs; a
machine exposing temperatures only through `/sys/class/hwmon` needs a suitable
kernel thermal interface or a future hwmon reader. The installer prints a sensor
preflight result. The running service logs sensor failure/recovery and returns
HTTP 503 with `temperature_c: null` while sensors are absent, unreadable, or all
outside the accepted 0..150 C range. Check service logs and permissions as well
as the selected paths. A failed read never reuses the last good temperature as
the current reading.

## Configure the controller

Use setup menu option 10 (`pivac wizard`), `--action temperature` in the saved
auto-installer, or:

```sh
pivac temperature --yes --temperature-provider pivac --temperature-port 9510
# Also available during full install:
pivac install --yes --temperature-provider pivac --temperature-port 9510
# Return to Prometheus:
pivac temperature --yes --temperature-provider prometheus --temperature-port 9090
```

Interactive full installation prompts for provider and port. Unattended
`--yes` installation/update preserves previous settings unless temperature
flags are supplied. Source-only updates preserve settings. Controller defaults
are saved in `/etc/pivac/temperature.json`; replacing them creates a timestamped
backup. An active controller restarts to load changed settings. The local or
remote node JSON is not rewritten by this setup action.

Controller defaults apply to all nodes, including remote JSON. Mixed-provider
or custom-port nodes can override them:

```json
{
  "data": [
    {
      "Name": "RK3566",
      "disName": "Board1",
      "Provider": "pivac",
      "Port": 9510,
      "MaxAgeSeconds": 30,
      "Address": [
        {"URL": "http://board1.local"},
        {"IP": "http://192.168.2.151"}
      ],
      "Fan": [3, 7]
    }
  ]
}
```

Provider precedence: node `Provider`, controller `provider`, then `prometheus`.
Port precedence: node `Port`, controller `port` when the node uses the same
provider, the address's explicit port, then the provider's default. Thus choosing
the direct client and port in setup also overrides legacy `:9090` addresses;
no hostname/IP editing is necessary. In mixed installations, set `Provider` and
`Port` explicitly per node. `MaxAgeSeconds` overrides controller
`max_age_seconds` (default 30); setup accepts `--temperature-max-age SECONDS`.
Restart the controller after editing its node configuration.

## HTTP data, history and fan behavior

```sh
curl --fail http://board1.local:9510/temperature
```

The JSON response includes `timestamp` (Unix seconds of the latest sampling
attempt), `temperature_c`, `average_c`, `maximum_c`, `sample_interval_seconds`,
`retention_seconds`, and `history` (timestamped successful measurements). Latest
readings and statistics are Celsius. The average and maximum cover retained
successful samples; a failed latest read remains null even if history exists.

Sampling defaults to every five seconds. History expires after ten minutes,
using a monotonic clock for retention, and is also capped at 10,000 samples.
There is no disk database. Retention can range from one sample interval to
86,400 seconds; sample interval must be at least 0.1 seconds. If the cap is
reached, the effective history window is shorter than configured retention.
Restarting the agent clears history. `/temperature` is the only HTTP endpoint.

PiVAC polls on a ten-second schedule in its existing background worker and
uses the latest reading for fan decisions, so the historical average cannot
hide a current spike. Hostname failure, stale data, invalid JSON/temperature,
or HTTP errors cause an IP fallback. If both addresses fail, assigned fans
run at 100% with `FAILSAFE` and the display/API report an unknown temperature
(`-1` in the existing aggregate API). Null fan assignments remain monitoring-only.
Readings must be finite, 0..150 C, and no older than 30 seconds by default;
timestamps more than five seconds in the future are rejected. Synchronize
client and controller clocks. Prometheus responses are checked using the
timestamp returned by its query API; this is the query evaluation timestamp,
not proof of the exporter's underlying scrape age.

The normal policy remains 35% at <=40 C, 75% above 40 and below 59 C, and 100%
at >=59 C. Decimal readings are supported. Each address has a three-second
connect/five-second read timeout. Fetching remains sequential, so a cycle with
several unreachable nodes can exceed ten seconds; failure detection includes
those request delays. This is software recovery, not a hardware watchdog: it
cannot guarantee full fan speed if the controller process, network worker, or
power fails.

## Validation scope

Automated tests cover provider compatibility and precedence, stale/invalid/
unreachable readings, fan failsafe, real local HTTP requests, thermal selection,
history bounds, setup persistence, and both installer service-generation paths
with mocked service commands/downloads in a temporary filesystem. Linux shell
syntax and Linux/Windows Python tests are checked. No monitored board is changed
by tests. Real boot/restart behavior, OpenRC/systemd supervision, sensor drivers,
and physical fan operation still require validation on the target distributions
and boards. The controller's RK3588 hardware profile remains unverified; the
standalone client has no GPIO profile requirement and can run there if thermal
sysfs is available.
