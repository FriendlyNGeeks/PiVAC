<h1 align="center">
 <img
  width="180"
  alt="json API"
  src="https://github.com/FriendlyNGeeks/PiVAC/raw/main/public/pivac_logo.png">
    <br/>
    PiVAC
</h1>

<h4 align="center">
 An attempt to make a <strong>Low Cost "3D" printed</strong> cooling solution for raspberry pis in network racks. Powered by Raspberry Pi Zero 2W over POE.
</h4>

<p align="center">
 <strong>
  <a href="#getting-started">Getting started</a>
 </strong>
</p>
<p align="center">
 <a href="https://opensource.org/licenses/Apache-2.0" target="_blank"><img
  alt="License: Apache 2"
  src="https://img.shields.io/badge/License-Apache%202.0-blue.svg"></a>
  <a href="https://discord.gg/eNKquhG" target="_blank"><img
  alt="Discord chat"
  src="https://img.shields.io/discord/324774009847808000?color=%235865f2&label=Discord&style=flat"></a>
  <a href="https://github.com/FriendlyNGeeks/PiVAC/archive/refs/tags/pivac.zip" target="_blank"><img
  alt="Download PIVAC"
  src="https://img.shields.io/badge/Download-pivac.zip-orange"></a>
 <a href="https://github.com/awesome-selfhosted/awesome-selfhosted" target="_blank"><img
  alt="Awesome"
  src="https://cdn.rawgit.com/sindresorhus/awesome/d7305f38d29fed78fa85652e3a63e154dd8e8829/media/badge.svg"></a>
</p>

<p align="center">
 <img src="https://raw.githubusercontent.com//friendlyngeeks/pivac/main/public/dashjson_screenshot.png" width="100%"  alt="json API">
</p>
<p align="center">
 <img src="https://github.com/FriendlyNGeeks/PiVAC/raw/main/public/deploy_screenshot.jpg" width="100%"  alt="json API">
</p>
<p align="center">
 <img src="https://github.com/FriendlyNGeeks/PiVAC/raw/main/public/display_screenshot.jpg" width="100%"  alt="json API">
</p>
<p align="center">
 <img src="https://github.com/FriendlyNGeeks/PiVAC/raw/main/public/assemble_screenshot.jpg" width="100%"  alt="json API">
</p>

## Table of Contents

- [Getting Started](#getting-started)
- [Configuration](#configuration)
- [Auto Mount](#auto-mount)
- [Service Setup](#service)
- [Fan Temps/Colors](#temps-colors)

## Quick Start

Supports Raspberry Pi Zero / Zero 2 and Geniatech XPI-3566-ZERO.
See [hardware profiles, pinout and installation notes](GENIATECH-PORT-REVIEW.md).

```sh
wget -O /tmp/pivac-install.sh https://raw.githubusercontent.com/FriendlyNGeeks/PiVAC/main/scripts/autoInstall.sh
sudo bash /tmp/pivac-install.sh
```

Without flags, the installer opens the setup menu and installs the `pivac`
command. Use `--yes` for a full install without menu prompts, or `--help` for
all flags. For example:

```sh
sudo bash /tmp/pivac-install.sh --yes --board geniatech-xpi3566-zero --rotation 0
```

After installation:

```sh
pivac --help
pivac status
pivac stop
pivac start
pivac restart
pivac logs --follow
pivac wizard
pivac mount
pivac rotate 0
pivac doctor
```

Every command has detailed help, including parameters, defaults and examples:

```sh
pivac mount --help
pivac install --help
pivac logs --help
```

Leading command flags work as aliases: `pivac --mount --help` is equivalent
to `pivac mount --help`, and `pivac --start` is equivalent to `pivac start`.

Service/configuration commands request sudo when needed. The wizard includes
full install/update, prerequisites, automount, SPI/I2C setup, source update,
watchdog service, diagnostics, optional Realtek mode switching, and rotation.

The application lives in `/opt/pivac`, its Python environment in
`/opt/pivac-venv`, and the launcher at `/usr/local/bin/pivac`. An old application
directory occupying the launcher's path is preserved under a timestamped
legacy name. Fan and hardware settings are retained during migration.
GitHub's automatically generated main.zip includes the same installer and CLI.

Realtek switching remains off by default. Other Rockchip boards require a
verified pinout/profile.

## Getting Started
Raspberry Pi Ventilation and Air Conditioning

Inspired from the [Raspberry Pi Server Mark III](https://uplab.pro/2020/12/raspberry-pi-server-mark-iii/) created by [Ivan Kuleshov](https://twitter.com/Merocle) at [UpLab](https://uplab.pro) and [Waveshare POE Hat](https://www.waveshare.com/poe-eth-usb-hub-hat.htm) using an Python sample code from [Adafruit](https://learn.adafruit.com/adafruit-16-channel-pwm-servo-hat-for-raspberry-pi). We have a "Multi-Threaded" python script that runs both; A basic json API status response server on port 80 and a fetch prometheus query for Raspberry Pi temps. Main branch had raw secrets file and no error handling and two seperate services. 2.0 fixes most of all these issues along with allowing for a remote_config or default_config fallback.

## Configuration

The dashboard provides a React + Vite interface at `/`, a latest-only
JSON response at `/api/status`, controller-only WebSocket updates and manual
fan controls, temperature graphs, and an always-visible TFT framebuffer mirror.
See [dashboard preview, safety behavior and packaging](docs/dashboard.md).

PiVAC supports Prometheus (default port 9090) and a standalone direct temperature
client (default port 9510), requiring only Python's standard library on monitored
boards. Configure the provider using `pivac temperature` or setup menu option 10.
See [client installation, Alpine/OpenRC and Debian/Ubuntu/systemd support,
sensor diagnostics, configuration and failsafe behavior](docs/temperature-client.md).
Existing node JSON without a provider remains compatible with Prometheus.

Advise you use both the HOSTNAME and IP address for each setup as sometimes local host are unavailable the script will attempt the IP address. Add or subtract as many units to monitor as you like. The Adafruit Servo hat has more channels or if you just want temps mark fan as "null". Keep a basic fallback config in /home/pi else set "mount" path in `fetechConfig.py` to a `remote_config.py`:
- default_config.json
```default_config.json
# Stored in seperate file

{"data":[
    {
        "Name": "WATCHTOWER",
        "disName":"Watch",
        "Address":[
            {"URL":"http://watchtower.local:9090"},
            {"IP":"http://192.168.2.151:9090"}
            ],
        "Fan":11
    }, 
    {
        "Name": "PEONS",
        "disName":"Peons",
        "Address":[
            {"URL":"http://peons.local:9090"},
            {"IP":"http://192.168.2.158:9090"}
            ],
        "Fan":"null"
    },
    {
        "Name": "ZEROSOL",
        "disName":"0-Sol",
        "Address":[
            {"URL":"http://zerosol.local:9090"},
            {"IP":"http://192.168.2.156:9090"}
            ],
        "Fan":15
    }
]}
```
## Auto Mount

Native SMB mounting requires CIFS support in the running kernel. The wizard
checks this before requesting credentials. If the vendor kernel lacks it,
installing `cifs-utils` or changing a package mirror will not add the driver;
see [native CIFS on the Geniatech kernel](docs/native-cifs.md).

Run `pivac mount`, choose option 3 in `pivac wizard`, or pass
`--configure-mount` during installation. Setup prompts for the SMB share path,
local mount directory, username, optional domain, hidden password, and JSON
filename (default `remote_config.json`). No personal connection details are
included in the installer.

Nonsecret fields may also be supplied as flags; any omitted fields are
prompted. The password is always requested with terminal echo disabled:

```sh
pivac --mount --share "//server/share/folder" --mountpoint /mnt/pivac-config --username smb-user --domain WORKGROUP --config-file remote_config.json
```

Use `--domain ""` for no domain. Quote share paths or directories containing
spaces. `--config-file` takes only a filename, not a full path. There is no
password flag, so the password stays out of shell history and process arguments.

Credentials are saved only on the installing machine in
`/etc/pivac/private/smb.credentials` (mode 0600, in a 0700 directory).
The managed fstab entry references that file and uses a read-only systemd
automount with network timeouts and `nofail`. It never embeds the password.
A backup of fstab is made before changes; unrelated entries are retained.

`/etc/pivac/runtime.env` tells the service where to load the remote JSON file.
The application keeps its local fallback when the share is unavailable.
Setup tests only the selected mount, rather than running `mount -a`.
An active PiVAC service restarts after mount configuration to load the path.

## Service

- pivac.service
```service.sh
  # copy pivac.service file and put it in the /etc/systemd/system
  cd /etc/systemd/system
  sudo systemctl enable pivac.service
  sudo systemctl start pivac.service
```

## Temps-Colors

- fetchTemps.py
```fetchTemps.py
  def get_Color(temp, fan):
    if temp > 59:
        # set fan(x) to HIGH
        fetchFans.set_Fan_Speed(fan, 100, "HIGH")
        # temp red
        return ["#00FF00", "HIGH"]
    elif temp > 40 and temp <= 58:
        # set fan(x) to MED
        fetchFans.set_Fan_Speed(fan, 75, "MED")
        # temp yellow
        return ["#FFFF00", "MED"]
    else:
        # set fan(x) to LOW
        fetchFans.set_Fan_Speed(fan, 35, "LOW")
        # temp green
        return ["#00FF00", "LOW"]
```
