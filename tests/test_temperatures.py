import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
from client import pivac_agent as agent
import fetchTemps
import installer
import pivac_cli


class Providers(unittest.TestCase):
    def setUp(self):
        self.node = {"Name": "test", "Address": [{"URL": "http://node"}, {"IP": "http://192.0.2.1"}]}

    def response(self, payload):
        response = Mock()
        response.json.return_value = payload
        return response

    def test_legacy_config_and_entry_point_use_prometheus(self):
        payload = {"status": "success", "data": {"result": [{"value": [time.time(), "58"]}]}}
        with patch.object(fetchTemps.requests, "get", return_value=self.response(payload)) as get:
            self.assertEqual(fetchTemps.temperature_response(self.node), "58")
            self.assertEqual(get.call_args.args[0], "http://node:9090/api/v1/query")
            self.assertIn("node_thermal_zone_temp", get.call_args.kwargs["params"]["query"])
            self.assertEqual(fetchTemps.prometheusResponse("test", "http://node:9000", "http://ip"), "58")
            self.assertEqual(get.call_args.args[0], "http://node:9000/api/v1/query")

    def test_client_default_custom_global_and_per_node_ports(self):
        self.node["Provider"] = "pivac"
        payload = {"timestamp": time.time(), "temperature_c": 58.9}
        with patch.object(fetchTemps.requests, "get", return_value=self.response(payload)) as get:
            self.assertEqual(fetchTemps.temperature_response(self.node), "58.9")
            self.assertEqual(get.call_args.args[0], "http://node:9510/temperature")
            self.node["Address"][0]["URL"] = "http://node:9090"
            settings = {"provider": "pivac", "port": 9520}
            self.assertEqual(fetchTemps.temperature_response(self.node, settings), "58.9")
            self.assertEqual(get.call_args.args[0], "http://node:9520/temperature")
            self.node.update(Provider="prometheus", Port=9091)
            get.return_value = self.response({"status": "success", "data": {"result": [{"value": [time.time(), "60"]}]}})
            self.assertEqual(fetchTemps.temperature_response(self.node, settings), "60")
            self.assertEqual(get.call_args.args[0], "http://node:9091/api/v1/query")

    def test_fallback_after_unreachable_or_stale_hostname(self):
        self.node["Provider"] = "pivac"
        good = self.response({"timestamp": time.time(), "temperature_c": 40})
        stale = self.response({"timestamp": time.time() - 31, "temperature_c": 40})
        for first in (OSError(), stale):
            with patch.object(fetchTemps.requests, "get", side_effect=[first, good]) as get:
                self.assertEqual(fetchTemps.temperature_response(self.node), "40")
                self.assertEqual(get.call_count, 2)
                self.assertEqual(get.call_args.args[0], "http://192.0.2.1:9510/temperature")

    def test_malformed_stale_nonfinite_and_http_errors_fail_safe(self):
        self.node["Provider"] = "pivac"
        payloads = [None, [], {}, {"timestamp": time.time() - 31, "temperature_c": 40},
                    {"timestamp": time.time() + 60, "temperature_c": 40},
                    {"timestamp": float("nan"), "temperature_c": 40}]
        payloads += [{"timestamp": time.time(), "temperature_c": value}
                     for value in (None, True, "bad", "NaN", float("inf"), -1, 151)]
        for payload in payloads:
            with self.subTest(payload=payload), patch.object(fetchTemps.requests, "get", return_value=self.response(payload)), \
                    patch.object(fetchTemps.fetchFans, "set_Fan_Speed") as fan:
                value = fetchTemps.temperature_response(self.node)
                self.assertEqual(value, "-1")
                self.assertEqual(fetchTemps.get_Color(value, [3, 7])[1], "FAILSAFE")
                fan.assert_called_once_with([3, 7], 100, "FAILSAFE")
        failed = self.response({"timestamp": time.time(), "temperature_c": 40})
        failed.raise_for_status.side_effect = fetchTemps.requests.HTTPError()
        with patch.object(fetchTemps.requests, "get", return_value=failed):
            self.assertEqual(fetchTemps.temperature_response(self.node), "-1")

    def test_invalid_provider_never_requests_and_direct_invalid_fan_values(self):
        with patch.object(fetchTemps.requests, "get") as get:
            self.node["Provider"] = "other"
            self.assertEqual(fetchTemps.temperature_response(self.node), "-1")
            get.assert_not_called()
        with patch.object(fetchTemps.fetchFans, "set_Fan_Speed") as fan:
            for value in (float("nan"), float("inf"), None, "bad", True):
                self.assertEqual(fetchTemps.get_Color(value, 3)[1], "FAILSAFE")
            self.assertEqual(fetchTemps.get_Color(58.9, 3)[1], "MED")
            fan.assert_called_with(3, 75, "MED")

    def test_missing_and_corrupt_settings_and_malformed_addresses(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "temperature.json"
            with patch.object(fetchTemps, "SETTINGS", path):
                self.assertEqual(fetchTemps.load_settings(), {})
                for contents in ("bad JSON", "[]"):
                    path.write_text(contents)
                    with self.assertLogs(level="ERROR"):
                        settings = fetchTemps.load_settings()
                    self.assertEqual(fetchTemps.temperature_response(self.node, settings), "-1")
        for addresses in ([], [{"URL": "invalid"}], [{"URL": None}, {"IP": 42}]):
            with patch.object(fetchTemps.requests, "get") as get:
                self.assertEqual(fetchTemps.temperature_response(dict(self.node, Address=addresses)), "-1")
                get.assert_not_called()

    def test_monitor_uses_float_and_keeps_failure_in_aggregate(self):
        import api_monitor
        screen = api_monitor.monitor.__new__(api_monitor.monitor)
        screen.mainConfig = [dict(self.node, disName="Test", Fan=3)]
        screen.temperature_settings = {"provider": "pivac"}
        from fan_state import FanState
        for value, speed in (("58.9", "MED"), ("-1", "FAILSAFE")):
            screen.state = FanState(screen.mainConfig, Mock(), screen.temperature_settings)
            reading = dict(temperature_c=float(value) if value != "-1" else None,
                           timestamp=time.time(), status="online" if value != "-1" else "unreachable")
            with patch.object(fetchTemps, "temperature_reading", return_value=reading) as fetch:
                rows, data = screen._fetch_temperatures()
                fetch.assert_called_once_with(screen.mainConfig[0], screen.temperature_settings)
                self.assertEqual(data["data"][0]["test"]["speed"], speed)
                self.assertEqual(data["data"][0]["test"]["temp"], value)


class Agent(unittest.TestCase):
    def test_sensor_selection_hottest_cpu_soc_and_explicit_override(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for number, kind, value in ((0, "gpu-thermal", "99000"), (1, "cpu-thermal", "45000"), (2, "soc-thermal", "48000")):
                zone = root / ("thermal_zone" + str(number))
                zone.mkdir()
                (zone / "type").write_text(kind)
                (zone / "temp").write_text(value)
            self.assertEqual(agent.read_temperature(root), 48)
            self.assertEqual(agent.read_temperature(root, [root / "thermal_zone0"]), 99)
            (root / "thermal_zone1/temp").write_text("bad")
            (root / "thermal_zone2/temp").unlink()
            with self.assertRaises(ValueError):
                agent.read_temperature(root)

    def test_unknown_zone_fallback_and_missing_sensors(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with self.assertRaises(ValueError):
                agent.read_temperature(root)
            zone = root / "thermal_zone0"
            zone.mkdir()
            (zone / "type").write_text("vendor-thermal")
            (zone / "temp").write_text("42000")
            self.assertEqual(agent.read_temperature(root), 42)
            for value in ("nan", "-1000", "151000"):
                (zone / "temp").write_text(value)
                with self.assertRaises(ValueError):
                    agent.read_temperature(root)

    def test_bounded_history_averages_retention_and_sensor_failure(self):
        history = agent.History(interval=5, retention=10)
        for tick, value in ((0, 40), (5, 50), (10, 60), (15, 70)):
            history.sample(lambda: value, now=1000 + tick, monotonic=tick)
        payload = history.snapshot(monotonic=15)
        self.assertEqual([s["temperature_c"] for s in payload["history"]], [50, 60, 70])
        self.assertEqual(payload["average_c"], 60)
        self.assertEqual(payload["maximum_c"], 70)
        self.assertEqual(payload["timestamp"], 1015)
        history.sample(Mock(side_effect=PermissionError()), now=1020, monotonic=20)
        self.assertIsNone(history.snapshot(monotonic=20)["temperature_c"])
        self.assertEqual(history.snapshot(monotonic=26)["history"], [])
        self.assertLessEqual(agent.History(.1, 86400).samples.maxlen, 10000)

    def test_real_http_api_and_failure_status(self):
        history = agent.History()
        server = ThreadingHTTPServer(("127.0.0.1", 0), agent.handler_for(history))
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        url = "http://127.0.0.1:" + str(server.server_port)
        try:
            with self.assertRaises(urllib.error.HTTPError) as error:
                urllib.request.urlopen(url + "/temperature", timeout=2)
            self.assertEqual(error.exception.code, 503)
            error.exception.close()
            history.sample(lambda: 45)
            with urllib.request.urlopen(url + "/temperature", timeout=2) as response:
                payload = json.load(response)
                self.assertEqual(payload["temperature_c"], 45)
                self.assertEqual(payload["maximum_c"], 45)
                self.assertEqual(response.headers["Cache-Control"], "no-store")
            with self.assertRaises(urllib.error.HTTPError) as error:
                urllib.request.urlopen(url + "/missing", timeout=2)
            self.assertEqual(error.exception.code, 404)
            error.exception.close()
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)

    def test_arguments_reject_invalid_resource_limits(self):
        for argv in (["--port", "0"], ["--port", "80"], ["--interval", "0"], ["--interval", "nan"],
                     ["--retention", "inf"], ["--retention", "1"]):
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                agent.arguments(argv)


class Setup(unittest.TestCase):
    def test_cli_passes_provider_settings(self):
        for command in ("install", "temperature"):
            args = pivac_cli.parser().parse_args([command, "--yes", "--temperature-provider", "pivac", "--temperature-port", "9520"])
            with patch.object(pivac_cli.os, "geteuid", return_value=0, create=True):
                argv = pivac_cli.command_for(args)
            self.assertEqual(argv[-4:], ["--temperature-provider", "pivac", "--temperature-port", "9520"])

    def test_setup_saves_defaults_preserves_nodes_and_backs_up_settings(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            nodes = root / "default_config.json"
            nodes.write_text('{"data": [{"Fan": [3, 7]}]}')
            setup = installer.Installer(installer.arguments(["--yes", "--temperature-provider", "pivac"]), root)
            with patch.object(installer, "CONFIG", root), patch.object(installer, "service_active", return_value=True), patch.object(installer, "run") as run:
                setup.temperature()
                self.assertEqual(json.loads((root / "temperature.json").read_text()),
                                 {"provider": "pivac", "port": 9510, "max_age_seconds": 30})
                setup.temperature()
                self.assertTrue(list(root.glob("temperature.json.backup.*")))
                run.assert_called_with(["systemctl", "restart", "pivac.service"])
            self.assertEqual(nodes.read_text(), '{"data": [{"Fan": [3, 7]}]}')

    def test_unattended_update_preserves_legacy_configuration(self):
        setup = installer.Installer(installer.arguments(["--yes", "--no-start"]), ".")
        with patch.multiple(setup, dependencies=Mock(), interfaces=Mock(), install_source=Mock(), temperature=Mock()):
            setup.install()
            setup.temperature.assert_not_called()

    def test_setup_rejects_invalid_port_and_age(self):
        for argv in (["--temperature-port", "65536"], ["--temperature-max-age", "nan"], ["--temperature-max-age", "0"]):
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                installer.arguments(argv)


if __name__ == "__main__":
    unittest.main()
