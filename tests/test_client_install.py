"""Run the saved shell installer in a temporary filesystem with fake services."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(os.name == "posix" and shutil.which("sh"), "Shell installer integration runs on Linux")
class ClientInstall(unittest.TestCase):
    def test_systemd_and_openrc_install_update_and_argument_validation(self):
        source = (ROOT / "scripts/install-client.sh").read_text()
        for init in ("systemd", "openrc"):
            with self.subTest(init=init), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                commands, hooks = root / "bin", root / "hooks"
                commands.mkdir()
                hooks.mkdir()
                log = root / "commands.log"
                # Only the copied test script has its root check disabled. Every
                # installation destination and init probe stays inside this root.
                script = source.replace('if [ "$(id -u)" -ne 0 ]; then', 'if false; then')
                for target in ("/run/systemd/system", "/opt/pivac-client", "/etc/pivac-client",
                               "/etc/systemd/system", "/etc/init.d", "/var/log/pivac-client.log"):
                    script = script.replace(target, str(root / target.lstrip("/")))
                (root / "etc/systemd/system").mkdir(parents=True)
                (root / "etc/init.d").mkdir(parents=True)
                if init == "systemd":
                    (root / "run/systemd/system").mkdir(parents=True)
                (commands / "python3").symlink_to(sys.executable)
                for command in ("systemctl", "rc-service", "rc-update"):
                    stub = commands / command
                    stub.write_text('#!/bin/sh\nprintf "%s\\n" "' + command + ' $*" >> "$PIVAC_TEST_LOG"\n')
                    stub.chmod(0o755)
                # Serve the local agent instead of contacting GitHub. This also
                # exercises the installer's Python validation and JSON settings.
                (hooks / "sitecustomize.py").write_text(
                    "import urllib.request\n"
                    "urllib.request.urlopen = lambda *a, **kw: open(" + repr(str(ROOT / "client/pivac_agent.py")) + ", 'rb')\n")
                saved = root / "install.sh"
                saved.write_text(script)
                environment = dict(os.environ, PATH=str(commands) + os.pathsep + os.environ["PATH"],
                                   PYTHONPATH=str(hooks), PIVAC_TEST_LOG=str(log))

                def run(*flags):
                    return subprocess.run(["sh", str(saved), *flags], env=environment,
                                          capture_output=True, text=True, timeout=20)

                result = run("--port", "9520", "--interval", "2")
                self.assertEqual(result.returncode, 0, result.stderr)
                settings = root / "etc/pivac-client/arguments.json"
                self.assertEqual(json.loads(settings.read_text()), ["--port", "9520", "--interval", "2"])
                result = run()
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(json.loads(settings.read_text()), ["--port", "9520", "--interval", "2"])
                before = log.read_text()
                result = run("--port", "80")
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(log.read_text(), before)
                self.assertEqual(json.loads(settings.read_text()), ["--port", "9520", "--interval", "2"])
                if init == "systemd":
                    unit = (root / "etc/systemd/system/pivac-client.service").read_text()
                    self.assertIn("DynamicUser=yes", unit)
                    self.assertIn("Restart=always", unit)
                    self.assertIn("systemctl enable pivac-client.service", before)
                else:
                    unit = (root / "etc/init.d/pivac-client").read_text()
                    self.assertIn('supervisor="supervise-daemon"', unit)
                    self.assertIn('command_user="nobody"', unit)
                    self.assertIn("rc-update add pivac-client default", before)
                self.assertIn(str(root / "opt/pivac-client/launch.py"), unit)


if __name__ == "__main__":
    unittest.main()
