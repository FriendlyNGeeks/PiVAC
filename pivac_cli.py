#!/usr/bin/env python3
# PiVAC command launcher
"""Terminal command installed by the public PiVAC installer."""
import argparse
import os
from pathlib import Path
import subprocess
import sys

APP_DIR = Path("/opt/pivac")
INSTALLER = APP_DIR / "scripts" / "autoInstall.sh"


def parser():
    result = argparse.ArgumentParser(prog="pivac", description="PiVAC fan controller and TFT management")
    result.add_argument("--version", action="version", version="PiVAC CLI 1.0")
    commands = result.add_subparsers(dest="command", required=True)
    for name in ("start", "stop", "restart", "status"):
        commands.add_parser(name, help=name.capitalize() + " the PiVAC service")
    logs = commands.add_parser("logs", help="Show service logs")
    logs.add_argument("-f", "--follow", action="store_true")
    logs.add_argument("-n", "--lines", type=int, default=50)
    commands.add_parser("wizard", help="Open the install/configuration menu")
    install = commands.add_parser("install", help="Install/update PiVAC")
    install.add_argument("--yes", action="store_true")
    install.add_argument("--board", choices=("auto", "raspberry-pi", "geniatech-xpi3566-zero"), default="auto")
    install.add_argument("--rotation", choices=("0", "180"))
    install.add_argument("--configure-mount", action="store_true")
    install.add_argument("--modeswitch", action="store_true")
    install.add_argument("--no-start", action="store_true")
    commands.add_parser("mount", help="Prompt for SMB share, mount directory and credentials")
    commands.add_parser("doctor", help="Check hardware settings and installed software")
    commands.add_parser("watchdog", help="Enable/start the systemd restart watchdog")
    rotate = commands.add_parser("rotate", help="Set persistent TFT orientation")
    rotate.add_argument("degrees", choices=("0", "180"))
    return result


def elevated(command):
    return command if os.geteuid() == 0 else ["sudo", *command]


def command_for(args):
    if args.command in ("start", "stop", "restart"):
        return elevated(["systemctl", args.command, "pivac.service"])
    if args.command == "status":
        return ["systemctl", "--no-pager", "--full", "status", "pivac.service"]
    if args.command == "logs":
        command = ["journalctl", "-u", "pivac.service", "-n", str(args.lines)]
        return command + (["-f"] if args.follow else ["--no-pager"])
    flags = {"wizard": ["--menu"], "mount": ["--action", "mount"],
             "doctor": ["--action", "check"], "watchdog": ["--action", "watchdog"]}
    if args.command == "install":
        extra = ["--action", "install", "--board", args.board]
        for name in ("yes", "configure_mount", "no_start", "modeswitch"):
            if getattr(args, name):
                extra.append("--" + name.replace("_", "-"))
        if args.rotation is not None:
            extra += ["--rotation", args.rotation]
    elif args.command == "rotate":
        extra = ["--action", "rotation", "--rotation", args.degrees]
    else:
        extra = flags[args.command]
    return elevated(["bash", str(INSTALLER), *extra])


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        return subprocess.run(command_for(args)).returncode
    except FileNotFoundError as error:
        print("Required command is missing: " + str(error.filename), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
