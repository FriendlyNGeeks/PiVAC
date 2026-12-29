#!/usr/bin/env python3
"""Shared installer implementation for the bootstrap and pivac wizard."""
import argparse
import contextlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile

APP = Path("/opt/pivac")
VENV = Path("/opt/pivac-venv")
LEGACY = Path("/usr/local/bin/pivac")
CONFIG = Path("/etc/pivac")
SYSTEMD = Path("/etc/systemd/system")
SOURCE_URL = "https://codeload.github.com/FriendlyNGeeks/PiVAC/zip/refs/heads/main"
ACTIONS = ("install", "dependencies", "mount", "interfaces", "source", "watchdog", "check", "modeswitch", "rotation", "temperature")


def arguments(argv=None):
    parser = argparse.ArgumentParser(description="PiVAC install and configuration wizard")
    parser.add_argument("--menu", action="store_true")
    parser.add_argument("--yes", action="store_true")
    parser.add_argument("--action", choices=ACTIONS)
    parser.add_argument("--board", choices=("auto", "raspberry-pi", "geniatech-xpi3566-zero"), default="auto")
    parser.add_argument("--rotation", type=int, choices=(0, 180))
    parser.add_argument("--configure-mount", action="store_true")
    parser.add_argument("--modeswitch", action="store_true")
    parser.add_argument("--no-start", action="store_true")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--share", help="SMB share for mount setup; omit to prompt.")
    parser.add_argument("--mountpoint", help="Absolute local mount directory; omit to prompt.")
    parser.add_argument("--username", help="SMB username; omit to prompt. Password is always hidden and prompted.")
    parser.add_argument("--domain", help="Optional SMB domain; use an empty string for none.")
    parser.add_argument("--config-file", help="JSON filename within the share; omit to prompt.")
    parser.add_argument("--temperature-provider", choices=("prometheus", "pivac"))
    parser.add_argument("--temperature-port", type=int, help="Provider port (Prometheus: 9090, PiVAC: 9510)")
    parser.add_argument("--temperature-max-age", type=float, help="Maximum sample age in seconds (default: 30)")
    args = parser.parse_args(argv)
    if args.temperature_port is not None and not 1 <= args.temperature_port <= 65535:
        parser.error("Temperature port must be in 1..65535")
    if args.temperature_max_age is not None and not 0 < args.temperature_max_age < float("inf"):
        parser.error("Temperature maximum age must be finite and positive")
    return args


def detect_board(board):
    if board != "auto":
        return board
    compatible = Path("/proc/device-tree/compatible").read_bytes().decode()
    if "raspberrypi," in compatible:
        return "raspberry-pi"
    if "rockchip,rk3566" in compatible:
        return "geniatech-xpi3566-zero"
    raise ValueError("Unsupported board; RK3588 requires a verified hardware profile")


def run(command, **kwargs):
    environment = dict(os.environ, DEBIAN_FRONTEND="noninteractive",
                       PIP_DISABLE_PIP_VERSION_CHECK="1")
    return subprocess.run([str(arg) for arg in command], check=True, env=environment, **kwargs)


def prompt(message):
    if sys.stdin.isatty():
        return input(message)
    with open("/dev/tty", "r") as tty_in, open("/dev/tty", "w") as tty_out:
        tty_out.write(message)
        tty_out.flush()
        answer = tty_in.readline()
        if not answer:
            raise ValueError("Interactive input closed")
        return answer.rstrip("\r\n")


def service_active():
    return subprocess.run(["systemctl", "is-active", "--quiet", "pivac.service"]).returncode == 0


class Installer:
    def __init__(self, args, temporary):
        self.args, self.temporary, self.source = args, Path(temporary), None

    def get_source(self):
        if self.source is None:
            print("Downloading public PiVAC source...")
            with urllib.request.urlopen(SOURCE_URL, timeout=60) as response:
                archive = zipfile.ZipFile(io.BytesIO(response.read(32 * 1024 * 1024)))
            for name in archive.namelist():
                if not (self.temporary / name).resolve().is_relative_to(self.temporary.resolve()):
                    raise ValueError("Unsafe source archive path")
            archive.extractall(self.temporary)
            self.source = self.temporary / "PiVAC-main"
            if not (self.source / "main.py").is_file():
                raise ValueError("PiVAC source archive is incomplete")
        return self.source

    def dependencies(self):
        run(["apt-get", "update"])
        run(["apt-get", "install", "-y", "--no-install-recommends",
             "python3-venv", "python3-pip", "gcc", "python3-dev",
             "python3-libgpiod", "python3-pil", "python3-numpy",
             "python3-requests", "i2c-tools", "fonts-dejavu-core", "psmisc"])
        self.environment(self.get_source())
        print("Prerequisites installed.")

    def environment(self, source):
        if not (VENV / "bin/python").exists():
            run(["python3", "-m", "venv", "--system-site-packages", VENV])
        run([VENV / "bin/python", "-m", "pip", "install", "--no-cache-dir",
             "-r", source / "requirements.txt"])

    def interfaces(self):
        board = detect_board(self.args.board)
        print("Board profile:", board)
        if board == "raspberry-pi":
            if shutil.which("raspi-config"):
                run(["raspi-config", "nonint", "do_i2c", "0"])
                run(["raspi-config", "nonint", "do_spi", "0"])
                print("SPI/I2C enabled; a reboot may be required.")
            else:
                print("raspi-config is unavailable; enable SPI/I2C using your OS tools.")
        else:
            print("Using the Geniatech image's I2C1 and SPI3 interfaces; no Raspberry Pi tools are run.")

    def install_source(self, restart_if_active=True):
        if APP.exists() and (APP.is_symlink() or not (APP / "main.py").is_file()):
            raise ValueError("/opt/pivac is not a recognized PiVAC installation")
        if LEGACY.is_dir():
            if LEGACY.is_symlink() or not (LEGACY / "main.py").is_file():
                raise ValueError("Cannot replace an unrelated directory at the pivac command path")
        elif LEGACY.exists() and "# PiVAC command launcher" not in LEGACY.read_text():
            raise ValueError("Cannot replace an unrelated command at the pivac command path")
        source = self.get_source()
        if not (source / "dashboard/dist/index.html").is_file():
            raise ValueError("Dashboard assets missing from source; build dashboard/ before packaging PiVAC")
        self.environment(source)
        was_active = service_active()
        if was_active:
            run(["systemctl", "stop", "pivac.service"])
        previous = APP if APP.is_dir() else LEGACY if LEGACY.is_dir() else None
        data = (previous / "default_config.json").read_bytes() if previous and (previous / "default_config.json").exists() else None
        if APP.exists():
            if APP.is_symlink() or not (APP / "main.py").is_file():
                raise ValueError("/opt/pivac exists but is not a recognized PiVAC installation")
            backup = APP.with_name(APP.name + ".backup." + str(time.time_ns()))
            APP.rename(backup)
            print("Previous application preserved at", backup)
        shutil.copytree(source, APP, ignore=shutil.ignore_patterns(".git", "__pycache__", "*.pyc", "node_modules", ".vite"))
        if data is not None:
            (APP / "default_config.json").write_bytes(data)
        CONFIG.mkdir(parents=True, exist_ok=True)
        settings = CONFIG / "hardware.json"
        if not settings.exists():
            settings.write_text(json.dumps({"board": detect_board(self.args.board)}) + "\n")
        if self.args.rotation is not None:
            self.rotation(restart=False)
        # The old application directory occupied the new command's pathname.
        if LEGACY.is_dir():
            if LEGACY.is_symlink() or not (LEGACY / "main.py").is_file():
                raise ValueError("Cannot replace an unrelated directory at /usr/local/bin/pivac")
            backup = LEGACY.with_name("pivac.legacy." + str(time.time_ns()))
            LEGACY.rename(backup)
            print("Legacy application preserved at", backup)
        elif LEGACY.exists() and "# PiVAC command launcher" not in LEGACY.read_text():
            raise ValueError("Cannot replace an unrelated command at /usr/local/bin/pivac")
        shutil.copy2(APP / "pivac_cli.py", LEGACY)
        LEGACY.chmod(0o755)
        shutil.copy2(APP / "services/pivac.service", SYSTEMD / "pivac.service")
        # Keep an existing optional Realtek helper pointing at the migrated app.
        if (SYSTEMD / "rtl8152_modeswitch.service").exists():
            shutil.copy2(APP / "services/rtl8152_modeswitch.service",
                         SYSTEMD / "rtl8152_modeswitch.service")
        (APP / "scripts/rtl8152_modeswitch.sh").chmod(0o755)
        run(["systemctl", "daemon-reload"])
        print("Installed command: pivac --help")
        print("Configuration and credentials under /etc/pivac were preserved.")
        if restart_if_active and was_active and not self.args.no_start:
            run(["systemctl", "restart", "pivac.service"])

    def temperature(self, restart=True):
        path = CONFIG / "temperature.json"
        current = json.loads(path.read_text()) if path.exists() else {}
        provider = self.args.temperature_provider
        if provider is None:
            if self.args.yes:
                provider = current.get("provider", "prometheus")
            else:
                default = current.get("provider", "prometheus")
                provider = prompt("Temperature provider (prometheus/pivac) [" + default + "]: ").strip() or default
        if provider not in ("prometheus", "pivac"):
            raise ValueError("Choose prometheus or pivac")
        default_port = current.get("port") if provider == current.get("provider") else None
        default_port = default_port or (9090 if provider == "prometheus" else 9510)
        port = self.args.temperature_port
        if port is None:
            port = default_port if self.args.yes else int(prompt("Temperature port [" + str(default_port) + "]: ").strip() or default_port)
        age = self.args.temperature_max_age
        if age is None:
            age = current.get("max_age_seconds", 30)
        if not 1 <= port <= 65535 or not 0 < age < float("inf"):
            raise ValueError("Invalid temperature port or maximum sample age")
        CONFIG.mkdir(parents=True, exist_ok=True)
        if path.exists():
            shutil.copy2(path, path.with_name(path.name + ".backup." + str(time.time_ns())))
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(dict(provider=provider, port=port, max_age_seconds=age), indent=2) + "\n")
        temporary.replace(path)
        print("Temperature defaults:", provider, "port", port, "maximum age", age, "seconds")
        print("Per-node Provider/Port/MaxAgeSeconds override these defaults, including remote JSON nodes.")
        if restart and service_active() and not self.args.no_start:
            run(["systemctl", "restart", "pivac.service"])

    def mount(self):
        source = self.get_source()
        command = ["python3", source / "scripts/configure_mount.py"]
        for field in ("share", "mountpoint", "username", "domain", "config_file"):
            value = getattr(self.args, field)
            if value is not None:
                command += ["--" + field.replace("_", "-"), value]
        run(command)
        if service_active():
            run(["systemctl", "restart", "pivac.service"])

    def watchdog(self):
        if not (APP / "main.py").exists():
            raise ValueError("Install/update source first (menu option 1 or 5)")
        run(["systemctl", "enable", "pivac.service"])
        run(["systemctl", "restart", "pivac.service"])
        time.sleep(3)
        run(["systemctl", "is-active", "--quiet", "pivac.service"])
        print("PiVAC enabled at boot with systemd restart recovery.")
        print("Use pivac status or pivac logs --follow.")

    def modeswitch(self):
        print("Realtek mode switching is optional and disables Wi-Fi after switching.")
        run(["apt-get", "install", "-y", "--no-install-recommends", "usb-modeswitch", "network-manager"])
        source = APP if APP.exists() else self.get_source()
        if source != APP:
            raise ValueError("Install PiVAC source before enabling the Realtek helper")
        shutil.copy2(source / "services/rtl8152_modeswitch.service",
                     SYSTEMD / "rtl8152_modeswitch.service")
        run(["systemctl", "daemon-reload"])
        run(["systemctl", "enable", "rtl8152_modeswitch.service"])
        run(["systemctl", "restart", "rtl8152_modeswitch.service"])

    def rotation(self, restart=True):
        degrees = self.args.rotation
        if degrees is None:
            degrees = int(prompt("TFT rotation (0 or 180): "))
        if degrees not in (0, 180):
            raise ValueError("Rotation must be 0 or 180")
        path = CONFIG / "hardware.json"
        settings = json.loads(path.read_text()) if path.exists() else {"board": detect_board(self.args.board)}
        settings["rotation"] = degrees
        CONFIG.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(settings, indent=2) + "\n")
        if restart and service_active():
            run(["systemctl", "restart", "pivac.service"])
        print("Persistent TFT rotation:", degrees)

    def check(self):
        if APP.exists() and (VENV / "bin/python").exists():
            run([VENV / "bin/python", APP / "hardware.py"])
            run([VENV / "bin/python", "-m", "unittest", "discover", "-s", "tests", "-v"], cwd=APP)
            subprocess.run(["systemctl", "--no-pager", "status", "pivac.service"])
        else:
            print("Detected board:", detect_board(self.args.board))
            print("PiVAC is not installed yet.")

    def install(self):
        self.dependencies()
        self.interfaces()
        self.install_source(restart_if_active=False)
        # Keep existing configurations on unattended updates unless requested.
        if not self.args.yes or any(value is not None for value in
                (self.args.temperature_provider, self.args.temperature_port, self.args.temperature_max_age)):
            self.temperature(restart=False)
        if self.args.configure_mount or (not self.args.yes and self.ask_mount()):
            self.mount()
        if self.args.modeswitch:
            self.modeswitch()
        else:
            print("Realtek mode switching remains off; network state is unchanged.")
        if not self.args.no_start:
            self.watchdog()
        else:
            print("Installed without starting. Use pivac start when ready.")

    @staticmethod
    def ask_mount():
        return prompt("Configure a remote SMB share now? [y/N]: ").strip().lower() in ("y", "yes")

    def perform(self, action):
        methods = {"source": self.install_source}
        methods.get(action, getattr(self, action, None))()

    def menu(self):
        entries = {"1": "install", "2": "dependencies", "3": "mount", "4": "interfaces",
                   "5": "source", "6": "watchdog", "7": "check", "8": "modeswitch", "9": "rotation", "10": "temperature"}
        while True:
            print("\nPiVAC setup wizard")
            print("1) Full install/update")
            print("2) Install prerequisites")
            print("3) Configure remote-config automount")
            print("4) Enable/check SPI and I2C")
            print("5) Install/update source and pivac command")
            print("6) Enable/start watchdog service")
            print("7) Check installation and service")
            print("8) Enable optional Realtek USB mode switching")
            print("9) Set TFT orientation")
            print("10) Configure temperature provider and port")
            print("0) Exit")
            selection = prompt("Select an option: ").strip()
            if selection == "0":
                return
            if selection not in entries:
                print("Choose a listed option.")
                continue
            try:
                self.perform(entries[selection])
            except (OSError, ValueError, subprocess.CalledProcessError) as error:
                print("Operation failed:", error, file=sys.stderr)


def main(argv=None):
    args = arguments(argv)
    if args.check:
        print("Detected board:", detect_board(args.board))
        print("Realtek mode switching:", args.modeswitch)
        print("Application: /opt/pivac; command: /usr/local/bin/pivac")
        return 0
    if os.geteuid() != 0:
        print("Run the saved installer with sudo, or use pivac wizard.", file=sys.stderr)
        return 1
    with tempfile.TemporaryDirectory(prefix="pivac-setup-") as directory:
        installer = Installer(args, directory)
        if args.menu or (args.action is None and not args.yes):
            installer.menu()
        else:
            installer.perform(args.action or "install")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        print("PiVAC setup failed:", error, file=sys.stderr)
        raise SystemExit(1)
