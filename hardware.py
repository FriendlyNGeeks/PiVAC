"""Linux hardware access with explicit Raspberry Pi and Geniatech profiles."""
import copy
import json
import math
import os
import struct
import time
from pathlib import Path

PROFILES = {
    "raspberry-pi": dict(i2c_bus=1, address=0x40, pwm_frequency=25,
                         spi_bus=0, spi_device=0, spi_speed=8000000,
                         dc=[0, 25], backlight=[0, 22],
                         button_a=[0, 23], button_b=[0, 24], release_uart4=False, rotation=180, x_offset=53),
    "geniatech-xpi3566-zero": dict(i2c_bus=1, address=0x40, pwm_frequency=25,
                                  spi_bus=3, spi_device=0, spi_speed=8000000,
                                  dc=[4, 20], backlight=[1, 4],
                                  button_a=[4, 17], button_b=[4, 14], release_uart4=True, rotation=0, x_offset=52),
}


def detect_board(compatible=None):
    if compatible is None:
        compatible = Path("/proc/device-tree/compatible").read_bytes().decode()
    if "raspberrypi," in compatible:
        return "raspberry-pi"
    if "rockchip,rk3566" in compatible:
        return "geniatech-xpi3566-zero"
    raise ValueError("Unsupported board; RK3588 pinouts are not assumed. Select a documented profile.")


def load_config(path=None):
    path = Path(path or os.environ.get("PIVAC_HARDWARE_CONFIG", "/etc/pivac/hardware.json"))
    overrides = json.loads(path.read_text()) if path.exists() else {}
    name = overrides.pop("board", "auto")
    name = detect_board() if name == "auto" else name
    if name not in PROFILES:
        raise ValueError("Unknown board profile: " + name)
    config = copy.deepcopy(PROFILES[name])
    config.update(width=135, height=240, y_offset=40,
                  shutdown_button=False)
    if set(overrides) - set(config):
        raise ValueError("Unknown hardware settings: " + str(set(overrides) - set(config)))
    config.update(overrides)
    if config["rotation"] not in (0, 180) or isinstance(config["rotation"], bool):
        raise ValueError("TFT rotation must be 0 or 180 degrees for the portrait display")
    config["board"] = name
    return config


def prepare_hardware(config):
    """Release unused UART4 at each boot; no boot image/DTB edits."""
    if config["board"] != "geniatech-xpi3566-zero" or not config["release_uart4"]:
        return
    import subprocess
    device = Path("/sys/bus/platform/devices/fe680000.serial")
    driver = device / "driver"
    if not driver.exists():
        return
    cmdline = Path("/proc/cmdline").read_text()
    for tty in (device / "tty").glob("tty*"):
        if "console=" + tty.name in cmdline:
            raise RuntimeError("UART4 is a console; cannot use TFT backlight pin 15")
        result = subprocess.run(["fuser", "/dev/" + tty.name], capture_output=True)
        if result.returncode != 1:
            raise RuntimeError("UART4 is busy or could not be checked: " + tty.name)
    (driver / "unbind").write_text(device.name)
    print("Released unused UART4 for TFT backlight (runtime only)", flush=True)


class GPIO:
    """Digital pin wrapper for libgpiod 1.x and 2.x."""
    def __init__(self, pin, output=False, value=False, pull_up=False):
        import gpiod
        chip, self.offset = pin
        self.gpiod, self.output = gpiod, output
        self.v2 = hasattr(gpiod, "request_lines")
        if self.v2:
            from gpiod.line import Direction, Value, Bias
            settings = gpiod.LineSettings(
                direction=Direction.OUTPUT if output else Direction.INPUT,
                output_value=Value.ACTIVE if value else Value.INACTIVE,
                bias=Bias.PULL_UP if pull_up else Bias.AS_IS)
            self.request = gpiod.request_lines("/dev/gpiochip%d" % chip,
                                               consumer="pivac", config={self.offset: settings})
        else:
            self.chip = gpiod.Chip("/dev/gpiochip%d" % chip)
            self.line = self.chip.get_line(self.offset)
            flags = gpiod.LINE_REQ_FLAG_BIAS_PULL_UP if pull_up else 0
            arguments = dict(consumer="pivac",
                             type=gpiod.LINE_REQ_DIR_OUT if output else gpiod.LINE_REQ_DIR_IN,
                             flags=flags)
            if output:
                arguments["default_vals"] = [int(value)]
            self.line.request(**arguments)

    @property
    def value(self):
        if self.v2:
            return self.request.get_value(self.offset) == self.gpiod.line.Value.ACTIVE
        return bool(self.line.get_value())

    @value.setter
    def value(self, value):
        if not self.output:
            raise ValueError("Cannot write an input pin")
        if self.v2:
            self.request.set_value(self.offset, self.gpiod.line.Value.ACTIVE if value else self.gpiod.line.Value.INACTIVE)
        else:
            self.line.set_value(int(bool(value)))

    def close(self):
        if self.v2:
            self.request.release()
        else:
            self.line.release()
            self.chip.close()


class Display:
    """ST7789 Mini PiTFT with kernel CS, mode 0, MSB-first, RGB565."""
    def __init__(self, config):
        import spidev
        self.config = config
        self.width, self.height = config["width"], config["height"]
        self.dc = GPIO(config["dc"], output=True)
        self.spi = spidev.SpiDev()
        self.spi.open(config["spi_bus"], config["spi_device"])
        self.spi.mode = 0
        self.spi.lsbfirst = False
        self.spi.max_speed_hz = config["spi_speed"]
        self.spi.bits_per_word = 8
        self.command(0x01)
        time.sleep(0.15)
        self.command(0x11)
        time.sleep(0.12)
        self.command(0x3A, b"\x55")
        self.command(0x36, b"\x00")
        self.command(0x21)
        self.command(0x13)
        self.command(0x29)
        time.sleep(0.1)
        self.sleeping = False

    def set_sleep(self, sleeping):
        sleeping = bool(sleeping)
        if sleeping == self.sleeping:
            return
        if sleeping:
            self.command(0x28)  # display off, independently of backlight wiring
            self.command(0x10)  # sleep in
        else:
            self.command(0x11)  # sleep out; wait before sending image data
            time.sleep(0.12)
            self.command(0x29)
        self.sleeping = sleeping

    def command(self, command, data=None):
        self.dc.value = False
        self.spi.writebytes([command])
        if data is not None:
            self.dc.value = True
            self.spi.writebytes2(data)

    def image(self, image, rotation=0):
        import numpy as np
        from tft_render import panel_image
        image = panel_image(image, rotation)
        if image.size != (self.width, self.height):
            raise ValueError("Image dimensions do not match TFT")
        x, y = self.config["x_offset"], self.config["y_offset"]
        self.command(0x2A, struct.pack(">HH", x, x + self.width - 1))
        self.command(0x2B, struct.pack(">HH", y, y + self.height - 1))
        rgb = np.asarray(image, dtype=np.uint16)
        pixels = ((rgb[:, :, 0] & 0xF8) << 8) | ((rgb[:, :, 1] & 0xFC) << 3) | (rgb[:, :, 2] >> 3)
        self.command(0x2C, pixels.astype(">u2").tobytes())

    def close(self):
        self.spi.close()
        self.dc.close()


class PWM:
    """PCA9685 over a numbered Linux I2C bus, with bounded fan outputs."""
    def __init__(self, config):
        from smbus2 import SMBus
        self.bus = SMBus(config["i2c_bus"])
        self.address = config["address"]
        prescale = int(25000000 / (4096 * config["pwm_frequency"]) + 0.5) - 1
        if not 3 <= prescale <= 255:
            raise ValueError("PCA9685 frequency out of range")
        old = self.bus.read_byte_data(self.address, 0)
        self.bus.write_byte_data(self.address, 0, (old & 0x7F) | 0x10)
        self.bus.write_byte_data(self.address, 0xFE, prescale)
        self.bus.write_byte_data(self.address, 0, (old & ~0x10) | 0x20)
        time.sleep(0.005)
        self.bus.write_byte_data(self.address, 0, (old & ~0x10) | 0xA0)

    def set_speed(self, channel, percent):
        if isinstance(channel, bool) or not isinstance(channel, int) or not 0 <= channel < 16:
            raise ValueError("Fan channel must be an integer from 0 to 15")
        if not math.isfinite(percent) or not 0 <= percent <= 100:
            raise ValueError("Fan speed must be between 0 and 100")
        on, off = (4096, 0) if percent == 100 else (0, 4096) if percent == 0 else (0, round(percent * 4095 / 100))
        self.bus.write_i2c_block_data(self.address, 0x06 + 4 * channel,
                                     list(struct.pack("<HH", on, off)))

    def close(self):
        self.bus.close()


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--prepare", action="store_true")
    args = parser.parse_args()
    settings = load_config()
    if args.prepare:
        prepare_hardware(settings)
    print(json.dumps(settings, indent=2))
