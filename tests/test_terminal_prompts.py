"""Exercise actual controlling-terminal I/O without mounting or saving secrets."""
import io
import os
from pathlib import Path
import select
import signal
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import configure_mount


@unittest.skipUnless(os.name == "posix", "Controlling-terminal integration runs on Linux")
class TerminalPrompts(unittest.TestCase):
    def run_terminal(self, body, expected_prompt, response):
        import pty
        prefix = "import sys; sys.path.insert(0, " + repr(str(ROOT / "scripts")) + ")\n"
        pid, fd = pty.fork()
        if pid == 0:
            os.execv(sys.executable, [sys.executable, "-u", "-c", prefix + body])
        output = bytearray()
        sent = False
        deadline = time.monotonic() + 15
        try:
            while time.monotonic() < deadline:
                readable, _, _ = select.select([fd], [], [], 0.1)
                if not readable:
                    continue
                try:
                    data = os.read(fd, 4096)
                except OSError:
                    break
                if not data:
                    break
                output.extend(data)
                if expected_prompt in output and not sent:
                    os.write(fd, response)
                    sent = True
            finished = 0
            for _ in range(20):
                finished, status = os.waitpid(pid, os.WNOHANG)
                if finished:
                    break
                time.sleep(0.05)
            if not finished:
                os.kill(pid, signal.SIGKILL)
                os.waitpid(pid, 0)
                self.fail("Terminal test timed out")
            self.assertTrue(sent, output.decode(errors="replace"))
            self.assertEqual(os.waitstatus_to_exitcode(status), 0, output.decode(errors="replace"))
            return output.decode(errors="replace")
        finally:
            os.close(fd)

    def test_hidden_password_prompt_with_real_nonseekable_terminal(self):
        with tempfile.TemporaryDirectory() as directory:
            body = """from unittest.mock import patch
import configure_mount
with patch.object(configure_mount.os, "geteuid", return_value=0), patch.object(configure_mount.subprocess, "run"), patch.object(configure_mount, "require_cifs_support"), patch.object(configure_mount, "save_configuration") as save:
    save.return_value = TARGET
    configure_mount.configure(["--share", "//example.invalid/share", "--mountpoint", TARGET, "--username", "test-user", "--domain", "", "--config-file", "remote_config.json"])
    assert save.call_args.args[3] == "synthetic-pty-password"
print("HIDDEN_PROMPT_OK")
""".replace("TARGET", repr(directory))
            output = self.run_terminal(body, b"SMB password: ", b"synthetic-pty-password\n")
            self.assertIn("HIDDEN_PROMPT_OK", output)
            self.assertNotIn("synthetic-pty-password", output)

    def test_wizard_prompt_with_redirected_stdin_uses_controlling_terminal(self):
        body = """import io
import installer
installer.sys.stdin = io.StringIO("")
answer = installer.prompt("TERMINAL_CHOICE: ")
assert answer == "3"
print("WIZARD_PROMPT_OK")
"""
        output = self.run_terminal(body, b"TERMINAL_CHOICE: ", b"3\n")
        self.assertIn("WIZARD_PROMPT_OK", output)


class EarlyMountValidation(unittest.TestCase):
    def test_reversed_paths_fail_before_terminal_or_password_prompt(self):
        with patch.object(configure_mount.os, "geteuid", return_value=0, create=True), \
             patch("builtins.open") as opened, patch.object(configure_mount.getpass, "getpass") as password:
            with self.assertRaisesRegex(ValueError, "--share.*--mountpoint"):
                configure_mount.configure(["--share", "/mnt/local", "--mountpoint", "//example.invalid/share"])
        opened.assert_not_called()
        password.assert_not_called()


class KernelMountPreflight(unittest.TestCase):
    def test_registered_cifs_needs_no_module_load(self):
        with tempfile.TemporaryDirectory() as directory:
            filesystems = Path(directory) / "filesystems"
            filesystems.write_text("nodev\tcifs\n")
            with patch.object(configure_mount.subprocess, "run") as run:
                configure_mount.require_cifs_support(filesystems)
            run.assert_not_called()

    def test_loadable_cifs_is_registered_after_modprobe(self):
        with tempfile.TemporaryDirectory() as directory:
            filesystems = Path(directory) / "filesystems"
            filesystems.write_text("nodev\tsysfs\n")
            with patch.object(configure_mount.subprocess, "run",
                              side_effect=lambda *args, **kwargs: filesystems.write_text("nodev\tcifs\n")) as run:
                configure_mount.require_cifs_support(filesystems)
            self.assertEqual(run.call_args.args[0], ["modprobe", "cifs"])

    def test_missing_kernel_support_is_explained(self):
        with tempfile.TemporaryDirectory() as directory:
            filesystems = Path(directory) / "filesystems"
            filesystems.write_text("nodev\tsysfs\n")
            with patch.object(configure_mount.subprocess, "run"):
                with self.assertRaisesRegex(RuntimeError, "CONFIG_CIFS=m/y"):
                    configure_mount.require_cifs_support(filesystems)


if __name__ == "__main__":
    unittest.main()
