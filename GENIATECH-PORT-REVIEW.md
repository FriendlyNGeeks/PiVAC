# Geniatech and Raspberry Pi hardware support

PiVAC supports Raspberry Pi Zero/Zero 2 (BCM GPIO numbering) and the
Geniatech XPI-3566-ZERO (RK3566) with a 1.14-inch ST7789 Mini PiTFT
(135x240) and PCA9685 PWM board. RK3588 is not automatically assigned
RK3566 pins. Other displays/boards need a verified profile.

## Installation

Save the installer before running it:

```sh
wget -O /tmp/pivac-install.sh https://raw.githubusercontent.com/FriendlyNGeeks/PiVAC/main/scripts/autoInstall.sh
sudo bash /tmp/pivac-install.sh
```

Use `--check` to inspect detection without changing the system.
Use `--board raspberry-pi` or `--board geniatech-xpi3566-zero` to
select a documented profile explicitly. `--no-start` installs without
starting. Raspberry Pi SPI/I2C enablement may require rebooting.

Without flags the installer opens the setup menu. `--yes` selects a full
install without menu prompts, and `--action` selects one operation directly.
Installation automatically sets up `pivac --help`, `pivac start`, `pivac stop`,
`pivac status`, and `pivac wizard`.

The application is installed in `/opt/pivac`, retaining fallback data and
hardware settings. The old `/usr/local/bin/pivac` application directory is
preserved under a timestamped legacy name so that path can become the CLI.
The installer uses an isolated Python environment and does not upgrade the OS.

Remote configuration is optional. `pivac mount` prompts for the share, local
directory, username and a hidden password. Credentials remain in
`/etc/pivac/private/smb.credentials` with mode 0600; fstab contains only a file
reference. The service reads the selected JSON path from
`/etc/pivac/runtime.env`. Installs without that environment file retain the
legacy `/usr/local/share/remote_config.json` fallback path.

Realtek mode switching is OFF by default. The Geniatech board already
exposes the adapter as Ethernet. Only pass `--modeswitch` on adapters
that require it; that option disables Wi-Fi after switching.

## Pin mappings

GPIO pairs below are Linux gpiochip number and line offset, not BCM or
global sysfs numbers. Physical header pin numbers assume directly stacked
HATs. Common ground and appropriate 3.3 V logic are required.

| Signal | Header pin | Pi Zero | XPI-3566-ZERO |
| --- | --- | --- | --- |
| PWM SDA/SCL | 3 / 5 | I2C1 | I2C1 |
| TFT MOSI / SCK / CS | 19 / 23 / 24 | SPI0.0 | SPI3.0 |
| TFT D/C | 22 | [0,25] | [4,20] GPIO4_C4 |
| Backlight | 15 | [0,22] | [1,4] GPIO1_A4 |
| Button A | 16 | [0,23] | [4,17] GPIO4_C1 |
| Button B | 18 | [0,24] | [4,14] GPIO4_B6 |

Sources: Geniatech XPI-3566-ZERO Specification V1.4, section 5.1,
and Debian Development Guide V1.0, section 4.6.2 (UART4).
These PDFs were checked against the connected board's pin consumers.
[Vendor specification](https://file.geniatech.com/download/xpi/XPI-3566-ZERO_Specification_V1.4_EN.pdf)
and [Adafruit Mini PiTFT pinout](https://learn.adafruit.com/adafruit-mini-pitft-135x240-color-tft-add-on-for-raspberry-pi/pinouts).

The Geniatech backlight shares UART4 RX. The service releases that UART
at runtime only if it is not a console and no process has the port open.
No boot image is rewritten. To restore UART4, stop PiVAC and reboot,
or rebind fe680000.serial to its original driver after releasing GPIOs.
This is for the dedicated PiVAC controller; it makes UART4 unavailable
while PiVAC uses its backlight pin.

SPI uses kernel-managed CS, mode 0, MSB-first, and 8 MHz by default.
It overrides the vendor image's LSB-first SPI setting. The PCA9685
default is I2C bus 1, address 64 (0x40), 25 Hz, preserving the old project
frequency. Verify the frequency/electrical interface for your fans.
The RK3566's own PWM channels are not involved.

## Configuration and operation

`/etc/pivac/hardware.json` selects the hardware profile and optional
overrides. For example:

```json
{
  "board": "geniatech-xpi3566-zero",
  "spi_speed": 8000000,
  "rotation": 0,
  "shutdown_button": false
}
```

Use installer switch `--rotation 0` or `--rotation 180` to choose the
orientation. This explicitly updates rotation while preserving other existing
hardware settings. Geniatech defaults to 0 degrees; Pi Zero retains 180.
You can also edit `rotation` in `/etc/pivac/hardware.json` and restart
`pivac.service`. Only 0/180 are supported for the portrait layout.

Defaults are in `hardware.py`. Backlight stays lit for five minutes
after startup; button B wakes it for five seconds. On timeout the controller
receives display-off and sleep-in commands, then sleep-out/display-on when
woken. Rendering pauses during sleep. GPIO backlight control is also requested;
a backlight that stays illuminated requires checking its header connection or
the PiTFT backlight jumper. Set `shutdown_button`
to true after confirming button wiring to enable button A: hold A for
five seconds to shut down, and release early to cancel. A button already
held during startup must be released before shutdown can arm. Buttons are
debounced and polled separately from background temperature requests.
Button transitions appear in the service journal.

The Geniatech profile starts at column 52 to cover the leftmost pixel
column; `x_offset` remains configurable for different panel variants.

Configure fan channel numbers and Prometheus URLs in the existing data
config. A `Fan` value may be a single channel or an array: `"Fan": [3, 7]`
makes both fans follow that machine's temperature, including startup and
full-output fallback. The default PEONS entry uses channels 3 and 7;
WATCHTOWER uses 11 and ZEROSOL uses 15. Configured fans start at full output, then follow temperatures.
Unavailable temperatures select full output (FAILSAFE), not LOW.
Unconfigured channels are left untouched.

```sh
sudo systemctl status pivac
sudo journalctl -u pivac -f
curl http://localhost/
```

Service files use `/opt/pivac-venv/bin/python` and include /usr/sbin
in PATH. GPIO uses distribution libgpiod bindings (1.x or 2.x), SPI uses
spidev from the virtual environment, and PWM uses smbus2; no Blinka board detection is required.
The JSON API retains port 80.

## Verification

```sh
python3 -m unittest discover -s tests -v
bash scripts/autoInstall.sh --check
```

Tests cover both board profiles, rejecting unverified RK3588 auto-detection,
config overrides, SPI mode/CS/RGB565, PWM output bounds, temperature
timeouts and full-output fallback, plus button debounce, wake, cancellation and hold-to-shutdown. Pi Zero hardware still needs physical
regression testing; the connected target is the Geniatech RK3566.
A responding I2C address is not unique chip identification; an SPI node
does not prove that the physical screen is displaying correctly.

Older Geniatech Debian images may contain retired Bullseye backports entries.
If apt reports 404 for backports, back up /etc/apt/sources.list and disable
only the unavailable backports entries before retrying. The installer does
not automatically rewrite distribution repositories.

On this Debian 11 image, security package files were also removed from the
configured mirror. They were available from
https://archive.debian.org/debian-security; source changes were backed up
before switching that source to the archive.
