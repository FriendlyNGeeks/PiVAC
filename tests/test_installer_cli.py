import contextlib
import io
import json
import os
from pathlib import Path
import stat
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
import pivac_cli
import installer
import configure_mount


class CommandTests(unittest.TestCase):
    def test_source_without_dashboard_assets_does_not_stop_existing_service(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source"
            source.mkdir()
            setup = installer.Installer(installer.arguments(["--action", "source"]), root)
            setup.get_source = Mock(return_value=source)
            setup.environment = Mock()
            with patch.multiple(installer, APP=root / "app", LEGACY=root / "pivac"), \
                 patch.object(installer, "service_active") as active, patch.object(installer, "run") as run:
                with self.assertRaisesRegex(ValueError, "Dashboard assets missing"):
                    setup.install_source()
                active.assert_not_called()
                run.assert_not_called()
                setup.environment.assert_not_called()

    def test_help_does_not_need_root_or_execute_commands(self):
        with patch.object(pivac_cli.subprocess, "run") as run, contextlib.redirect_stdout(io.StringIO()) as output:
            with self.assertRaises(SystemExit) as result:
                pivac_cli.main(["--help"])
        self.assertEqual(result.exception.code, 0)
        self.assertIn("wizard", output.getvalue())
        self.assertIn("start", output.getvalue())
        run.assert_not_called()

    def test_every_command_has_detailed_side_effect_free_help(self):
        with patch.object(pivac_cli.subprocess, "run") as run:
            for command in pivac_cli.COMMANDS:
                with contextlib.redirect_stdout(io.StringIO()) as output:
                    with self.assertRaises(SystemExit) as result:
                        pivac_cli.main([command, "--help"])
                self.assertEqual(result.exception.code, 0)
                self.assertIn("Example", output.getvalue())
            run.assert_not_called()

    def test_flag_alias_mount_help_and_optional_parameters(self):
        argv = pivac_cli.normalize_command(["--mount", "--share", "//example.invalid/shared folder",
                                             "--username", "test-user", "--domain", ""])
        args = pivac_cli.parser().parse_args(argv)
        with patch.object(pivac_cli.os, "geteuid", return_value=0, create=True):
            command = pivac_cli.command_for(args)
        self.assertEqual(command[-6:], ["--share", "//example.invalid/shared folder",
                                       "--username", "test-user", "--domain", ""])
        helper = configure_mount.arguments(["--share", "//example.invalid/share",
                                            "--mountpoint", "/mnt/example", "--username", "test-user"])
        self.assertEqual(helper.share, "//example.invalid/share")
        self.assertIsNone(helper.domain)
        self.assertIsNone(helper.config_file)
        with contextlib.redirect_stdout(io.StringIO()) as output:
            with self.assertRaises(SystemExit) as result:
                pivac_cli.main(["--mount", "--help"])
        self.assertEqual(result.exception.code, 0)
        self.assertIn("--mountpoint", output.getvalue())
        self.assertIn("ALWAYS", output.getvalue())

    def test_mount_parameters_reach_the_prompted_helper(self):
        args = installer.arguments(["--action", "mount", "--share", "//example.invalid/share",
                                    "--username", "test-user", "--domain", ""])
        setup = installer.Installer(args, "/tmp/example-source")
        setup.get_source = Mock(return_value=Path("/tmp/example-source"))
        with patch.object(installer, "run") as run, patch.object(installer, "service_active", return_value=False):
            setup.mount()
        run.assert_called_once_with(["python3", Path("/tmp/example-source/scripts/configure_mount.py"),
                                     "--share", "//example.invalid/share",
                                     "--username", "test-user", "--domain", ""])

    def test_password_arguments_are_rejected(self):
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as result:
                pivac_cli.parser().parse_args(["mount", "--password", "synthetic-secret"])
        self.assertEqual(result.exception.code, 2)

    def test_negative_log_count_is_rejected(self):
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                pivac_cli.parser().parse_args(["logs", "--lines", "-1"])

    def test_start_stop_and_wizard_commands(self):
        with patch.object(pivac_cli.os, "geteuid", return_value=1000, create=True):
            args = pivac_cli.parser().parse_args(["stop"])
            self.assertEqual(pivac_cli.command_for(args), ["sudo", "systemctl", "stop", "pivac.service"])
            args = pivac_cli.parser().parse_args(["wizard"])
            self.assertEqual(pivac_cli.command_for(args), ["sudo", "bash", str(pivac_cli.INSTALLER), "--menu"])

    def test_install_flags_are_forwarded_without_shell_interpolation(self):
        args = pivac_cli.parser().parse_args(["install", "--yes", "--board", "raspberry-pi",
                                             "--rotation", "180", "--configure-mount", "--no-start"])
        with patch.object(pivac_cli.os, "geteuid", return_value=0, create=True):
            command = pivac_cli.command_for(args)
        self.assertIn("--configure-mount", command)
        self.assertIn("--no-start", command)
        self.assertEqual(command[-2:], ["--rotation", "180"])
        self.assertEqual(command[0], "bash")

    def test_legacy_migration_preserves_fan_and_hardware_configuration(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            legacy, app, config = root / "bin/pivac", root / "opt/pivac", root / "etc/pivac"
            legacy.mkdir(parents=True)
            (legacy / "main.py").write_text("# old app")
            old_data = '{"data":[{"Fan":[3,7]}]}'
            (legacy / "default_config.json").write_text(old_data)
            config.mkdir(parents=True)
            hardware = '{"board":"geniatech-xpi3566-zero","rotation":0,"shutdown_button":true}'
            (config / "hardware.json").write_text(hardware)
            unit_dir = root / "systemd"
            unit_dir.mkdir()
            args = installer.arguments(["--action", "source"])
            source = root / "source"
            source.mkdir()
            (source / "dashboard/dist").mkdir(parents=True)
            (source / "dashboard/dist/index.html").write_text("<html>PiVAC</html>")
            for name in ("main.py", "pivac_cli.py", "default_config.json"):
                (source / name).write_text((ROOT / name).read_text())
            for subdir in ("services", "scripts"):
                (source / subdir).mkdir()
            (source / "services/pivac.service").write_text("WorkingDirectory=/opt/pivac")
            (source / "scripts/rtl8152_modeswitch.sh").write_text("#!/bin/bash\n")
            setup = installer.Installer(args, root / "temp")
            setup.get_source = Mock(return_value=source)
            setup.environment = Mock()
            with patch.multiple(installer, APP=app, LEGACY=legacy, CONFIG=config, SYSTEMD=unit_dir), \
                 patch.object(installer, "service_active", return_value=True), \
                 patch.object(installer, "run") as run:
                setup.install_source()
            self.assertTrue(legacy.is_file())
            self.assertIn("# PiVAC command launcher", legacy.read_text())
            self.assertEqual((app / "default_config.json").read_text(), old_data)
            self.assertEqual((config / "hardware.json").read_text(), hardware)
            self.assertTrue(list(legacy.parent.glob("pivac.legacy.*")))
            self.assertIn(unittest.mock.call(["systemctl", "restart", "pivac.service"]), run.call_args_list)


class MountTests(unittest.TestCase):
    def test_private_credentials_and_idempotent_fstab(self):
        if os.name != "posix":
            self.skipTest("POSIX file permissions are verified on Linux")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            fstab, config = root / "fstab", root / "config"
            fstab.write_text("# existing filesystem\n/dev/example / ext4 defaults 0 1\n")
            password = "synthetic-test-secret,with=specials"
            for _ in range(2):
                configure_mount.save_configuration("//example.invalid/shared folder", "/mnt/test config",
                                                   "test-user", password, config_dir=config, fstab=fstab)
            credentials = config / "private/smb.credentials"
            self.assertEqual(stat.S_IMODE(credentials.stat().st_mode), 0o600)
            self.assertEqual(stat.S_IMODE(credentials.parent.stat().st_mode), 0o700)
            public_settings = fstab.read_text() + (config / "runtime.env").read_text()
            self.assertNotIn(password, public_settings)
            self.assertNotIn("test-user", public_settings)
            self.assertEqual(fstab.read_text().count("# BEGIN PiVAC"), 1)
            self.assertIn("shared\\040folder", fstab.read_text())
            self.assertIn("test\\040config", fstab.read_text())
            self.assertIn("x-systemd.automount", fstab.read_text())
            self.assertIn("PIVAC_REMOTE_CONFIG=", (config / "runtime.env").read_text())

    def test_rejects_newline_and_relative_mount_directory(self):
        for values in [
            ("//example.invalid/share", "/mnt/config", "user", "bad\npassword", "", "remote_config.json"),
            ("//example.invalid/share", "relative", "user", "password", "", "remote_config.json"),
            ("//example.invalid/share", "/mnt/config", "user", "password", "", "../secret.json"),
        ]:
            with self.assertRaises(ValueError):
                configure_mount.validate(*values)

    def test_managed_block_replacement_preserves_unrelated_entries(self):
        original = "before\n# BEGIN PiVAC remote configuration\nold\n# END PiVAC remote configuration\nafter\n"
        result = configure_mount.replace_managed_block(original, "new")
        self.assertIn("before", result)
        self.assertIn("after", result)
        self.assertNotIn("\nold\n", result)
        self.assertIn("\nnew\n", result)

    def test_mount_command_line_never_contains_a_password(self):
        code = (ROOT / "scripts/configure_mount.py").read_text()
        self.assertIn('getpass.getpass("SMB password: "', code)
        self.assertIn('["mount", mountpoint]', code)
        self.assertNotIn("password=", (ROOT / "scripts/autoInstall.sh").read_text())


if __name__ == "__main__":
    unittest.main()
