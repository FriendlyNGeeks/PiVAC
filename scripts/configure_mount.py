"""Prompted CIFS automount setup. Secrets are never accepted as command arguments."""
import argparse
import getpass
import json
import os
import platform
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time


def escape_fstab(value):
    return value.replace("\\", "\\134").replace(" ", "\\040").replace("\t", "\\011")


def validate_paths(source=None, mountpoint=None):
    for value in (source, mountpoint):
        if value is not None and any(character in value for character in ("\r", "\n", "\x00")):
            raise ValueError("Line breaks and NUL characters are not allowed")
    if source is not None:
        source = source.strip().replace("\\", "/").rstrip("/")
        if not re.fullmatch(r"//[^/\s]+/[^/]+(?:/.*)?", source):
            raise ValueError("--share must be the remote //server/share[/folder]; put the local directory in --mountpoint")
    if mountpoint is not None:
        mountpoint = str(Path(mountpoint).expanduser())
        if mountpoint.startswith(("//", "\\")):
            raise ValueError("--mountpoint must be a local directory such as /mnt/pivac-config; put the remote //server/share in --share")
        if not Path(mountpoint).is_absolute() or mountpoint == "/":
            raise ValueError("--mountpoint must be an absolute local directory other than /")
    return source, mountpoint


def validate(source, mountpoint, username, password, domain, filename):
    source, mountpoint = validate_paths(source, mountpoint)
    for value in (username, password, domain, filename):
        if any(character in value for character in ("\r", "\n", "\x00")):
            raise ValueError("Line breaks and NUL characters are not allowed")
    if not username:
        raise ValueError("SMB username is required")
    if Path(filename).name != filename or filename in ("", ".", ".."):
        raise ValueError("--config-file must be a single filename")
    return source, mountpoint


def replace_managed_block(existing, entry):
    begin = "# BEGIN PiVAC remote configuration"
    end = "# END PiVAC remote configuration"
    if (begin in existing) != (end in existing):
        raise ValueError("Incomplete PiVAC fstab block; repair it before continuing")
    if begin in existing:
        start = existing.index(begin)
        stop = existing.index(end, start) + len(end)
        existing = existing[:start] + existing[stop:].lstrip("\n")
    return existing.rstrip() + "\n\n" + begin + "\n" + entry + "\n" + end + "\n"


def private_write(path, text, mode):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=".pivac-", dir=str(path.parent))
    try:
        os.fchmod(fd, mode)
        with os.fdopen(fd, "w") as stream:
            stream.write(text)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def save_configuration(source, mountpoint, username, password, domain="", filename="remote_config.json",
                       config_dir=Path("/etc/pivac"), fstab=Path("/etc/fstab")):
    source, mountpoint = validate(source, mountpoint, username, password, domain, filename)
    config_dir, fstab = Path(config_dir), Path(fstab)
    secret_dir = config_dir / "private"
    secret_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    secret_dir.chmod(0o700)
    credentials = secret_dir / "smb.credentials"
    credential_text = "username=" + username + "\npassword=" + password + "\n"
    if domain:
        credential_text += "domain=" + domain + "\n"
    options = ("credentials=" + escape_fstab(str(credentials)) +
               ",ro,nosuid,nodev,_netdev,nofail,x-systemd.automount,"
               "x-systemd.idle-timeout=300,x-systemd.mount-timeout=15")
    entry = escape_fstab(source) + " " + escape_fstab(mountpoint) + " cifs " + options + " 0 0"
    existing = fstab.read_text()
    # Refuse duplicate unmanaged entries instead of silently mounting twice.
    outside = replace_managed_block(existing, "").split("# BEGIN PiVAC remote configuration")[0]
    for line in outside.splitlines():
        fields = line.split()
        if line.lstrip().startswith("#") or len(fields) < 2:
            continue
        if fields[1] == escape_fstab(mountpoint):
            raise ValueError("This mount directory already has an unmanaged fstab entry; migrate it first")
    updated = replace_managed_block(existing, entry)
    backup = fstab.with_name(fstab.name + ".before-pivac-" + str(time.time_ns()))
    shutil.copy2(fstab, backup)
    backup.chmod(0o600)
    private_write(credentials, credential_text, 0o600)
    private_write(fstab, updated, 0o644)
    # Keep a previously configured environment variable file intact.
    env = config_dir / "runtime.env"
    lines = env.read_text().splitlines() if env.exists() else []
    lines = [line for line in lines if not line.startswith("PIVAC_REMOTE_CONFIG=")]
    remote_config = str(Path(mountpoint) / filename)
    quoted = '"' + remote_config.replace("\\", "\\\\").replace('"', '\\"') + '"'
    lines.append("PIVAC_REMOTE_CONFIG=" + quoted)
    private_write(env, "\n".join(lines) + "\n", 0o640)
    return mountpoint


def arguments(argv=None):
    parser = argparse.ArgumentParser(description="Configure a prompted SMB automount; the password is never a flag.")
    parser.add_argument("--share", help="SMB share or subfolder, //server/share[/folder]; omit to prompt.")
    parser.add_argument("--mountpoint", help="Absolute local directory; omit to prompt (default: /mnt/pivac-config).")
    parser.add_argument("--username", help="SMB username; omit to prompt.")
    parser.add_argument("--domain", help="Optional domain/workgroup; omit to prompt or pass an empty string for none.")
    parser.add_argument("--config-file", help="JSON filename; omit to prompt (default: remote_config.json).")
    return parser.parse_args(argv)


def require_cifs_support(filesystems=Path("/proc/filesystems")):
    def registered():
        return any(line.split() and line.split()[-1] == "cifs"
                   for line in filesystems.read_text().splitlines())
    if registered():
        return
    try:
        subprocess.run(["modprobe", "cifs"], capture_output=True, text=True, check=False)
    except FileNotFoundError:
        pass
    if not registered():
        raise RuntimeError(
            "Running kernel " + platform.release() + " has no available CIFS filesystem. "
            "Install a module matching this vendor kernel, or rebuild it with CONFIG_CIFS=m/y. "
            "Changing the package mirror or installing cifs-utils cannot add kernel support. "
            "No credentials or mount settings were changed.")


def configure(argv=None):
    args = arguments(argv)
    if os.geteuid() != 0:
        raise PermissionError("Mount configuration needs root; run pivac mount")
    validate_paths(args.share, args.mountpoint)
    require_cifs_support()
    # A terminal is non-seekable: buffered r+ uses BufferedRandom and fails.
    # Separate read/write streams also support stdin redirected by a bootstrap.
    with open("/dev/tty", "r") as tty_in, open("/dev/tty", "w") as tty_out:
        def prompt(message, default=None):
            tty_out.write(message + (f" [{default}]" if default else "") + ": ")
            tty_out.flush()
            value = tty_in.readline()
            if not value:
                raise ValueError("Input closed; no mount settings were saved")
            return value.rstrip("\r\n") or default or ""
        source = args.share if args.share is not None else prompt("SMB share path (//server/share or //server/share/folder)")
        mountpoint = args.mountpoint if args.mountpoint is not None else prompt("Local mount directory", "/mnt/pivac-config")
        source, mountpoint = validate_paths(source, mountpoint)
        username = args.username if args.username is not None else prompt("SMB username")
        domain = args.domain if args.domain is not None else prompt("SMB domain/workgroup (optional)")
        filename = args.config_file if args.config_file is not None else prompt("Remote configuration filename", "remote_config.json")
        validate(source, mountpoint, username, "", domain, filename)
        password = getpass.getpass("SMB password: ", stream=tty_out)
    validate(source, mountpoint, username, password, domain, filename)
    subprocess.run(["apt-get", "install", "-y", "--no-install-recommends", "cifs-utils"], check=True)
    mountpoint = save_configuration(source, mountpoint, username, password, domain, filename)
    Path(mountpoint).mkdir(parents=True, exist_ok=True)
    subprocess.run(["systemctl", "daemon-reload"], check=True)
    if os.path.ismount(mountpoint):
        subprocess.run(["umount", mountpoint], check=True)
    try:
        subprocess.run(["mount", mountpoint], check=True)
    except subprocess.CalledProcessError:
        print("Mount settings were saved, but the connection failed. Check the server and credentials before retrying.")
        raise
    print("Automount configured. Credentials are stored locally with root-only access.")
    print("Restart PiVAC to load the updated remote configuration environment.")


if __name__ == "__main__":
    import sys
    try:
        configure()
    except (OSError, ValueError, RuntimeError, EOFError, subprocess.CalledProcessError) as error:
        print("Mount setup failed: " + str(error), file=sys.stderr)
        raise SystemExit(1)
    except KeyboardInterrupt:
        print("\nMount setup cancelled.", file=sys.stderr)
        raise SystemExit(130)
