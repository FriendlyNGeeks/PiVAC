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
COMMANDS = ("start", "stop", "restart", "status", "logs", "wizard", "install",
            "mount", "doctor", "watchdog", "rotate", "temperature")
MOUNT_FIELDS = ("share", "mountpoint", "username", "domain", "config_file")

EXAMPLES = """Quick examples:
  pivac start                         Start the installed service
  pivac stop                          Stop the service
  pivac restart                       Reload settings by restarting
  pivac status                        Show current state and recent messages
  pivac logs --follow --lines 100      Follow logs; Ctrl+C stops following
  pivac wizard                        Open the numbered setup menu
  pivac install --yes                 Install/update without menu prompts
  pivac mount                         Prompt for share, directory and login
  pivac mount --share "//server/share" --mountpoint /mnt/pivac-config --username smb-user
  pivac rotate 0                      Set TFT orientation to 0 degrees
  pivac watchdog                      Enable boot startup and restart recovery
  pivac doctor                        Show config, run checks and show service state

Command help:
  pivac mount --help                  Mount parameters, prompts and defaults
  pivac install --help                Board, rotation and installation flags
  pivac COMMAND --help                Detailed help for any command

Leading command flags are aliases: pivac --mount is the same as pivac mount.
Mount passwords are always prompted with echo disabled; there is no password flag.
Administration commands request sudo. Application: /opt/pivac; settings: /etc/pivac.
"""


def nonnegative(value):
    number = int(value)
    if number < 0:
        raise argparse.ArgumentTypeError("Use zero or a positive line count")
    return number


def mount_options(command):
    command.add_argument("--share", metavar="//SERVER/SHARE[/FOLDER]",
                         help="SMB share or subfolder; omit to enter it at the prompt. Quote paths with spaces.")
    command.add_argument("--mountpoint", metavar="/ABSOLUTE/DIRECTORY",
                         help="Local mount directory; omit to prompt (suggested default: /mnt/pivac-config).")
    command.add_argument("--username", metavar="USER",
                         help="SMB account name; omit to prompt. The password is always entered separately and hidden.")
    command.add_argument("--domain", metavar="DOMAIN",
                         help='Optional SMB domain/workgroup; omit to prompt, or use --domain "" for none.')
    command.add_argument("--config-file", metavar="FILENAME",
                         help="JSON filename inside the share, not a path; omit to prompt (default: remote_config.json).")


def temperature_options(command):
    command.add_argument("--temperature-provider", choices=("prometheus", "pivac"), help="Temperature source; old configs default to prometheus.")
    command.add_argument("--temperature-port", type=int, help="Provider port: Prometheus 9090, PiVAC client 9510.")
    command.add_argument("--temperature-max-age", type=float, help="Maximum measurement age in seconds (default: 30).")


def parser():
    result = argparse.ArgumentParser(
        prog="pivac", description="Manage PiVAC fans, TFT, service and configuration.",
        epilog=EXAMPLES, formatter_class=argparse.RawDescriptionHelpFormatter)
    result.add_argument("--version", action="version", version="PiVAC CLI 1.1")
    commands = result.add_subparsers(dest="command", required=True, metavar="COMMAND")

    def add(name, summary, description, examples):
        return commands.add_parser(name, help=summary, description=description,
                                   epilog=examples, formatter_class=argparse.RawDescriptionHelpFormatter)

    add("start", "Start the PiVAC service",
        "Start the already installed pivac.service. No parameters are required.\n"
        "Requests sudo if needed. Use watchdog to also enable startup at boot.",
        "Example: pivac start")
    add("stop", "Stop the PiVAC service",
        "Stop pivac.service. No parameters are required. This does not power off\n"
        "the computer; the PCA9685 can retain its last programmed fan outputs.",
        "Example: pivac stop\nStart again with: pivac start")
    add("restart", "Restart and reload configuration",
        "Restart pivac.service and reload its hardware, fan and remote-config\n"
        "settings. No parameters are required. Requests sudo if needed.",
        "Example: pivac restart")
    add("status", "Show service state and recent messages",
        "Show whether pivac.service is running, its PID and recent messages.\n"
        "No parameters are required. Returns a nonzero status when inactive.",
        "Example: pivac status\nFor more messages: pivac logs --lines 100")
    logs = add("logs", "Read or follow service logs",
        "Read the systemd journal for pivac.service. Defaults to the last 50 lines.\n"
        "With --follow, keep streaming until Ctrl+C; this does not stop PiVAC.",
        "Examples:\n  pivac logs\n  pivac logs --lines 200\n  pivac logs --follow --lines 100\n"
        "If journal access is denied: sudo pivac logs")
    logs.add_argument("-f", "--follow", action="store_true", help="Stream new messages after the initial lines.")
    logs.add_argument("-n", "--lines", type=nonnegative, default=50, metavar="COUNT",
                      help="Initial number of messages, zero or greater (default: 50).")
    add("wizard", "Open the install/configuration menu",
        "Open the interactive numbered menu. No parameters are required.\n"
        "Includes install/update, prerequisites, SMB automount, SPI/I2C, source,\n"
        "watchdog, diagnostics, optional Realtek switching and TFT rotation.",
        "Example: pivac wizard\nRequires an interactive terminal and requests sudo.")
    install = add("install", "Install or update application and CLI",
        "Download public PiVAC source, install dependencies, preserve existing\n"
        "settings, update the command and service, then start PiVAC by default.\n"
        "Without --yes, asks whether to configure an optional SMB share.",
        "Examples:\n  pivac install --yes\n"
        "  pivac install --yes --board geniatech-xpi3566-zero --rotation 0\n"
        "  pivac install --yes --board raspberry-pi --rotation 180\n"
        "  pivac install --configure-mount\n"
        "--configure-mount still prompts for connection details and a hidden password,\n"
        "even with --yes. Separate share parameters are available under pivac mount.")
    install.add_argument("--yes", action="store_true", help="Skip the optional-mount question; use --configure-mount to request it.")
    install.add_argument("--board", choices=("auto", "raspberry-pi", "geniatech-xpi3566-zero"), default="auto",
                         help="Hardware profile (default: auto, detected from the device tree). RK3588 needs its own verified profile.")
    install.add_argument("--rotation", choices=("0", "180"), help="Persist portrait TFT orientation; omit to retain existing settings or board default.")
    install.add_argument("--configure-mount", action="store_true", help="Run prompted SMB automount setup during installation.")
    install.add_argument("--modeswitch", action="store_true", help="Opt into Realtek USB mode switching and disable Wi-Fi; leave off for adapters already detected as Ethernet.")
    install.add_argument("--no-start", action="store_true", help="Install without starting PiVAC; start later with pivac start.")
    temperature_options(install)
    temperature = add("temperature", "Configure temperature provider and port",
        "Save controller defaults in /etc/pivac/temperature.json and restart an active service.\n"
        "Choose exactly one of prometheus or pivac; nodes may override Provider and Port.",
        "Examples:\n  pivac temperature\n  pivac temperature --yes --temperature-provider pivac --temperature-port 9510")
    temperature.add_argument("--yes", action="store_true", help="Use defaults for omitted options without prompting.")
    temperature_options(temperature)
    mount = add("mount", "Configure SMB automount and remote JSON",
        "Configure the remote JSON share. All flags are optional: omitted fields\n"
        "are prompted. The password is ALWAYS requested with terminal echo off.\n"
        "Prompts: share path, local directory, username, optional domain, hidden\n"
        "password, and JSON filename. Requires sudo and an interactive terminal.",
        'Examples:\n  pivac mount\n  pivac --mount\n'
        '  pivac mount --share "//server/share/folder" --mountpoint /mnt/pivac-config --username smb-user\n'
        '  pivac --mount --share "//server/shared folder" --username smb-user --domain WORKGROUP --config-file remote_config.json\n\n'
        "Default local directory: /mnt/pivac-config; filename: remote_config.json.\n"
        "Use a bare filename, not a full JSON path. The password stays locally in\n"
        "/etc/pivac/private/smb.credentials (0600), not in command arguments or fstab.\n"
        "The mount is read-only, backed by systemd automount. Setup backs up fstab,\n"
        "tests the selected mount and restarts an active PiVAC to load the new path.")
    mount_options(mount)
    add("doctor", "Inspect config and run installed checks",
        "Show the effective hardware profile, run installed software checks,\n"
        "and display the service status. No parameters are required. Tests do\n"
        "not exercise real fan speeds or prove physical display/button operation.",
        "Example: pivac doctor")
    add("watchdog", "Enable boot startup and restart recovery",
        "Enable pivac.service at boot and restart it now. No parameters are\n"
        "required. Uses systemd Restart=always for process recovery, not a\n"
        "hardware/kernel watchdog. Requires an existing installation and sudo.",
        "Example: pivac watchdog\nInspect afterward with: pivac status")
    rotate = add("rotate", "Set persistent TFT orientation",
        "Save rotation in /etc/pivac/hardware.json and restart PiVAC if active.\n"
        "One positional parameter is required: 0 or 180 degrees. Other hardware\n"
        "settings are preserved. Board defaults are Geniatech=0, Pi Zero=180.",
        "Examples:\n  pivac rotate 0\n  pivac --rotate 180")
    rotate.add_argument("degrees", choices=("0", "180"), metavar="{0,180}", help="Portrait orientation in degrees.")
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
             "temperature": ["--action", "temperature"],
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
        extra = list(flags[args.command])
        if args.command == "mount":
            for field in MOUNT_FIELDS:
                value = getattr(args, field)
                if value is not None:
                    extra += ["--" + field.replace("_", "-"), value]
    if args.command in ("install", "temperature"):
        if args.command == "temperature" and args.yes:
            extra.append("--yes")
        for field in ("temperature_provider", "temperature_port", "temperature_max_age"):
            value = getattr(args, field)
            if value is not None:
                extra += ["--" + field.replace("_", "-"), str(value)]
    return elevated(["bash", str(INSTALLER), *extra])


def normalize_command(argv):
    argv = list(argv)
    if argv and argv[0].startswith("--") and argv[0][2:] in COMMANDS:
        argv[0] = argv[0][2:]
    return argv


def main(argv=None):
    args = parser().parse_args(normalize_command(sys.argv[1:] if argv is None else argv))
    try:
        return subprocess.run(command_for(args)).returncode
    except FileNotFoundError as error:
        print("Required command is missing: " + str(error.filename), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
