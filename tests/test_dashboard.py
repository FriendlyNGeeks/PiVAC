import asyncio
import base64
import io
import json
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from aiohttp import WSServerHandshakeError
from aiohttp.test_utils import TestClient, TestServer
from PIL import Image
from api_server import create_app
from fan_state import FanState
from tft_render import encode_frame, render_tft, rows_from_status
from host_metrics import read_host_metrics


def config(fan=3, name="NODE"):
    return dict(Name=name, disName=name.title(), Fan=fan, Provider="pivac",
                Address=[{"URL": "http://" + name.lower() + ".local:9510"}, {"IP": "http://192.0.2.1:9510"}])


class FanPolicy(unittest.TestCase):
    def setUp(self):
        self.now = 1000
        self.writer = Mock()
        self.state = FanState([config()], self.writer, clock=lambda: self.now)

    def reading(self, value=45, timestamp=None):
        self.state.update_reading("NODE", dict(temperature_c=value, timestamp=self.now if timestamp is None else timestamp, status="online"))

    def node(self):
        return self.state.snapshot()["nodes"][0]

    def test_startup_auto_and_manual_survive_subsequent_polls(self):
        self.state.tick()
        self.writer.assert_called_with(3, 100, "DASHBOARD")
        self.reading(45)
        self.assertEqual(self.node()["pwm"], 75)
        self.state.set_override("NODE", True, 22)
        self.now += 10
        self.reading(50)
        self.state.tick()
        self.assertEqual(self.node()["pwm"], 22)
        self.assertTrue(self.node()["override"])
        self.state.set_override("NODE", False, 22)
        self.assertEqual(self.node()["pwm"], 75)

    def test_watchdog_staleness_cannot_be_overridden_and_recovers(self):
        self.reading(39)
        self.state.set_override("NODE", True, 0)
        self.now += 31
        self.state.tick()
        node = self.node()
        self.assertEqual((node["pwm"], node["status"], node["manual_percent"]), (100, "stale", 0))
        self.assertTrue(node["safety_forced"])
        self.state.set_override("NODE", True, 12)
        self.assertEqual(self.node()["pwm"], 100)
        self.reading(39)
        self.assertEqual(self.node()["pwm"], 12)
        self.assertFalse(self.node()["safety_forced"])

    def test_invalid_unreachable_and_hot_readings_force_full_output(self):
        self.reading()
        self.state.set_override("NODE", True, 10)
        for reading in (dict(status="unreachable"), dict(status="stale"),
                        dict(temperature_c=float("nan"), timestamp=self.now, status="online"),
                        dict(temperature_c=True, timestamp=self.now, status="online"),
                        dict(temperature_c=150.1, timestamp=self.now, status="online"),
                        dict(temperature_c=40, timestamp=self.now + 6, status="online"),
                        dict(temperature_c=59, timestamp=self.now, status="online")):
            with self.subTest(reading=reading):
                self.state.update_reading("NODE", reading)
                self.assertEqual(self.node()["pwm"], 100)
                self.assertTrue(self.node()["safety_forced"])
                self.assertEqual(self.node()["manual_percent"], 10)
        self.assertEqual(self.state.snapshot()["data"][0]["NODE"]["color"], "#FF0000")

    def test_group_null_and_shared_channels_arbitrate_higher_demand(self):
        state = FanState([config([3, 7]), config(None, "PASSIVE"), config(7, "SHARED")], self.writer, clock=lambda: self.now)
        state.update_reading("NODE", dict(temperature_c=35, timestamp=self.now, status="online"))
        self.assertEqual(state.snapshot()["nodes"][0]["pwm"], 100)  # SHARED is still unknown.
        state.update_reading("SHARED", dict(temperature_c=35, timestamp=self.now, status="online"))
        state.set_override("NODE", True, 20)
        nodes = state.snapshot()["nodes"]
        self.assertEqual(nodes[0]["pwm"], 35)
        self.assertTrue(nodes[0]["shared_channel_limited"])
        self.assertEqual(nodes[0]["channel_outputs"], {"3": 20, "7": 35})
        self.assertIsNone(nodes[1]["pwm"])
        self.assertFalse(nodes[1]["safety_forced"])
        with self.assertRaises(ValueError):
            state.set_override("PASSIVE", True, 40)
        self.assertTrue(all(call.args[0] in (3, 7) for call in self.writer.call_args_list))

    def test_validation_before_writes(self):
        self.reading()
        self.writer.reset_mock()
        for identifier, enabled, percent in (("BAD", True, 20), ("NODE", 1, 20),
                                             ("NODE", True, True), ("NODE", True, -1),
                                             ("NODE", True, 101), ("NODE", True, 40.5)):
            with self.assertRaises(ValueError):
                self.state.set_override(identifier, enabled, percent)
        self.writer.assert_not_called()

    def test_hardware_failure_is_not_acknowledged_and_retries_full_output(self):
        self.reading()
        self.writer.side_effect = OSError("I2C unavailable")
        with self.assertRaises(RuntimeError):
            self.state.set_override("NODE", True, 10)
        self.assertFalse(self.node()["override"])
        self.assertIsNone(self.node()["pwm"])
        self.assertIsNotNone(self.state.snapshot()["actuation_error"])
        self.writer.side_effect = None
        self.state.tick()
        self.writer.assert_called_with(3, 100, "DASHBOARD")
        self.state.tick()
        self.assertEqual(self.node()["pwm"], 75)

    def test_histories_and_journal_are_bounded_and_snapshots_isolated(self):
        for _ in range(700):
            self.now += .5
            self.reading(42)
        self.assertEqual(len(self.node()["history"]), 600)
        snapshot = self.state.snapshot()
        snapshot["nodes"][0]["channels"].append(12)
        self.assertEqual(self.node()["channels"], [3])
        for index in range(40):
            self.state.set_override("NODE", True, index)
        self.assertEqual(len(self.state.snapshot()["events"]), 30)
        self.now += 601
        self.assertEqual(self.node()["history"], [])

    def test_poll_and_override_writes_are_serialized(self):
        self.reading(45)
        entered, release = threading.Event(), threading.Event()
        def delayed(*args):
            entered.set()
            release.wait(timeout=2)
        self.writer.side_effect = delayed
        override = threading.Thread(target=lambda: self.state.set_override("NODE", True, 22))
        override.start()
        self.assertTrue(entered.wait(timeout=1))
        poll = threading.Thread(target=lambda: self.reading(48))
        poll.start()
        release.set()
        override.join(timeout=2)
        poll.join(timeout=2)
        self.assertFalse(poll.is_alive())
        self.assertEqual(self.node()["pwm"], 22)
        self.assertEqual(self.writer.call_args.args[1], 22)


class HostMetrics(unittest.TestCase):
    def test_current_temperature_and_system_uptime_use_local_kernel_files(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            zone = root / "thermal_zone1"
            zone.mkdir()
            (zone / "type").write_text("cpu-thermal")
            (zone / "temp").write_text("42500")
            uptime = root / "uptime"
            uptime.write_text("90061.5 120000")
            self.assertEqual(read_host_metrics(root, uptime), {"temperature_c": 42.5, "uptime_seconds": 90061.5})
            (zone / "temp").write_text("NaN")
            uptime.write_text("bad")
            self.assertEqual(read_host_metrics(root, uptime), {"temperature_c": None, "uptime_seconds": None})

    def test_host_metrics_refresh_in_websocket_state_but_not_http_status(self):
        state = FanState([config()], Mock(), clock=lambda: 1000)
        state.update_controller(42.1, 90061)
        self.assertEqual(state.snapshot()["controller"]["temperature_c"], 42.1)
        self.assertEqual(state.snapshot()["controller"]["uptime_seconds"], 90061)
        self.assertEqual(state.snapshot()["controller"]["sampled_at"], 1000)
        state.update_controller(43.2, 90062)
        self.assertEqual(state.snapshot()["controller"]["temperature_c"], 43.2)
        self.assertNotIn("controller", state.latest_status())
        state.update_controller(float("nan"), -1)
        self.assertEqual(state.snapshot()["controller"]["temperature_status"], "unavailable")
        self.assertIsNone(state.snapshot()["controller"]["uptime_seconds"])


class TftFrames(unittest.TestCase):
    def test_rotation_colors_and_exact_image_payload(self):
        image = Image.new("RGB", (2, 2), (255, 0, 0))
        image.putpixel((0, 0), (0, 255, 0))
        encoded = encode_frame(image, 180)
        decoded = Image.open(io.BytesIO(base64.b64decode(encoded.split(",")[1])))
        self.assertEqual(decoded.size, (2, 2))
        self.assertEqual(decoded.getpixel((1, 1)), (0, 255, 0))
        self.assertEqual(decoded.getpixel((0, 0)), (255, 0, 0))

    def test_shared_renderer_countdown_and_display_sleep(self):
        state = FanState([config()], Mock())
        normal = render_tft(rows_from_status(state.snapshot()), "192.0.2.1", .2, 3600)
        countdown = render_tft([], "unused", 0, 0, countdown=3)
        self.assertEqual(normal.size, (135, 240))
        self.assertNotEqual(normal.tobytes(), countdown.tobytes())
        self.assertIn((255, 128, 0), [color for _, color in countdown.getcolors(135 * 240)])
        state.publish_tft(countdown, 180, True, 3)
        first = state.tft_snapshot()
        self.assertEqual(first["countdown"], 3)
        self.assertEqual(first["rotation"], 180)
        state.set_tft_awake(False)
        second = state.tft_snapshot()
        self.assertFalse(second["awake"])
        self.assertEqual(second["data_url"], first["data_url"])
        self.assertGreater(second["sequence"], first["sequence"])
        self.assertNotIn("data_url", state.snapshot()["tft"])

    def test_monitor_publishes_only_the_image_sent_to_display(self):
        import api_monitor
        screen = api_monitor.monitor.__new__(api_monitor.monitor)
        screen.state = FanState([config()], Mock())
        screen.disp = Mock(width=135, height=240)
        screen.screen_awake, screen.rotation = True, 0
        with patch.object(api_monitor.subprocess, "check_output", return_value=b"192.0.2.1"), \
             patch.object(api_monitor.Path, "read_text", return_value="3600 1"), \
             patch.object(api_monitor.os, "getloadavg", return_value=(.1, 0, 0), create=True):
            screen._render(4)
            sent = screen.disp.image.call_args.args[0]
            self.assertIs(sent, screen.image)
            self.assertEqual(screen.state.tft_snapshot()["data_url"], encode_frame(sent, 0))
            previous = screen.state.tft_snapshot()["sequence"]
            screen.disp.image.side_effect = OSError("SPI failed")
            with self.assertRaises(OSError):
                screen._render(3)
            self.assertEqual(screen.state.tft_snapshot()["sequence"], previous)

    def test_sleeping_hardware_still_refreshes_visible_software_frame(self):
        import api_monitor
        screen = api_monitor.monitor.__new__(api_monitor.monitor)
        screen.state = FanState([config()], Mock())
        screen.disp = Mock(width=135, height=240)
        screen.screen_awake, screen.rotation = False, 0
        with patch.object(api_monitor.subprocess, "check_output", return_value=b"192.0.2.1"), \
             patch.object(api_monitor.Path, "read_text", return_value="3600 1"), \
             patch.object(api_monitor.os, "getloadavg", return_value=(.1, 0, 0), create=True):
            screen._render(4)
            first = screen.state.tft_snapshot()
            screen._render(3)
            second = screen.state.tft_snapshot()
        screen.disp.image.assert_not_called()
        self.assertFalse(second["awake"])
        self.assertTrue(second["available"])
        self.assertGreater(second["sequence"], first["sequence"])
        self.assertNotEqual(second["data_url"], first["data_url"])


class WebProtocol(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.state = FanState([config()], Mock())
        import time
        self.state.update_reading("NODE", dict(temperature_c=45, timestamp=time.time(), status="online"))
        self.directory = tempfile.TemporaryDirectory()
        root = Path(self.directory.name)
        (root / "assets").mkdir()
        (root / "index.html").write_text("<!doctype html><html>PiVAC dashboard</html>")
        (root / "assets/app.js").write_text("// built asset")
        self.client = TestClient(TestServer(create_app(self.state, assets=root, interval=.05)))
        await self.client.start_server()

    async def asyncTearDown(self):
        await self.client.close()
        self.directory.cleanup()

    async def until(self, ws, kind):
        for _ in range(50):
            message = await ws.receive_json(timeout=3)
            if message["type"] == kind:
                return message
        self.fail("Expected WebSocket message " + kind)

    async def test_root_static_and_machine_json_paths(self):
        root = await self.client.get("/")
        self.assertIn("text/html", root.headers["Content-Type"])
        self.assertIn("PiVAC dashboard", await root.text())
        status = await self.client.get("/api/status")
        payload = await status.json()
        self.assertEqual(payload["data"][0]["NODE"]["fan_percent"], 75)
        self.assertEqual(payload["data"][0]["NODE"]["temp"], "45")
        self.assertEqual(status.headers["Cache-Control"], "no-store")
        self.assertEqual((await self.client.get("/assets/app.js")).status, 200)
        self.assertEqual((await self.client.get("/old-json-route")).status, 404)

    async def test_http_latest_only_contract_excludes_all_timing_history_and_tft(self):
        import time
        for value in (42, 43, 44):
            self.state.update_reading("NODE", dict(temperature_c=value, timestamp=time.time(), status="online"))
        self.state.publish_tft(Image.new("RGB", (135, 240), "red"), 0)
        self.state.update_controller(43, 86400)
        self.state.set_override("NODE", True, 52)
        payload = await (await self.client.get("/api/status")).json()
        node = payload["data"][0]["NODE"]
        self.assertEqual(node["temp"], "44")
        self.assertEqual(node["fan_percent"], 52)
        self.assertTrue(node["override"])
        def check(value):
            if isinstance(value, dict):
                for key, nested in value.items():
                    self.assertFalse(any(token in key.lower() for token in ("time", "history", "seen", "age", "events", "tft", "_at")), key)
                    check(nested)
            elif isinstance(value, list):
                for nested in value:
                    check(nested)
        check(payload)
        self.assertGreater(len(self.state.snapshot()["nodes"][0]["history"]), 1)

    async def test_ack_broadcast_reconnect_and_unknown_protocol_errors(self):
        ws = await self.client.ws_connect("/ws")
        self.assertEqual((await self.until(ws, "status"))["status"]["nodes"][0]["pwm"], 75)
        await ws.send_json(dict(type="set_override", node_id="NODE", enabled=True, percent=43, request_id="one"))
        ack = await self.until(ws, "ack")
        self.assertEqual(ack["request_id"], "one")
        self.assertEqual(ack["status"]["nodes"][0]["pwm"], 43)
        await ws.close()
        ws = await self.client.ws_connect("/ws")
        self.assertEqual((await self.until(ws, "status"))["status"]["nodes"][0]["pwm"], 43)
        for command in ([], {"type": "bad", "node_id": "NODE", "request_id": "bad"},
                        dict(type="set_override", node_id="NODE", enabled=True, percent=True, request_id="bool"),
                        dict(type="demo_fault", node_id="NODE", enabled=True, request_id="live")):
            await ws.send_json(command)
            error = await self.until(ws, "error")
            self.assertIn("message", error)
        await ws.send_str("{bad json")
        await self.until(ws, "error")
        self.assertEqual(self.state.snapshot()["nodes"][0]["pwm"], 43)
        await ws.close()

    async def test_other_origins_cannot_control_fans(self):
        with self.assertRaises(WSServerHandshakeError):
            await self.client.ws_connect("/ws", headers={"Origin": "https://untrusted.invalid"})

    async def test_tft_is_routed_on_same_websocket_and_sleep_state_is_visible(self):
        self.state.publish_tft(Image.new("RGB", (135, 240), "#00FF00"), 180, True, 5)
        ws = await self.client.ws_connect("/ws")
        frame = (await self.until(ws, "tft_frame"))["frame"]
        self.assertEqual(frame["rotation"], 180)
        self.assertEqual(frame["countdown"], 5)
        self.assertTrue(frame["data_url"].startswith("data:image/png;base64,"))
        self.state.set_tft_awake(False)
        while True:
            frame = (await self.until(ws, "tft_frame"))["frame"]
            if not frame["awake"]:
                break
        self.assertFalse(frame["awake"])
        await ws.close()


if __name__ == "__main__":
    unittest.main()
