"""Thread-safe fan arbitration, manual overrides and bounded dashboard history."""
from collections import deque
import copy
import math
import threading
import time
from urllib.parse import urlsplit


class FanState:
    def __init__(self, config, writer, settings=None, demo=False, clock=time.time):
        self.writer, self.settings, self.demo, self.clock = writer, settings or {}, demo, clock
        self.lock = threading.RLock()
        self.started_at = clock()
        self.nodes, self.histories = {}, {}
        self.events = deque(maxlen=30)
        self.outputs = {}
        self.actuation_error = None
        self.retention = 600
        self.demo_faults = set()
        self.controller = dict(temperature_c=None, temperature_status="unavailable",
                               uptime_seconds=None, sampled_at=None)
        self.tft = dict(available=False, awake=None, captured_at=None, sequence=0,
                        width=None, height=None, rotation=None, countdown=None, data_url=None)
        for item in config:
            identifier = item["Name"]
            if identifier in self.nodes:
                raise ValueError("Node names must be unique")
            fan = item.get("Fan")
            channels = [] if fan in (None, "null") else fan if isinstance(fan, list) else [fan]
            if (fan not in (None, "null") and not channels) or any(
                    type(channel) is not int or not 0 <= channel < 16 for channel in channels):
                raise ValueError("Fan channels must be integers from 0 to 15")
            age = float(item.get("MaxAgeSeconds", self.settings.get("max_age_seconds", 30)))
            if not math.isfinite(age) or age <= 0:
                raise ValueError("Maximum sample age must be finite and positive")
            address = item["Address"][1]["IP"]
            self.nodes[identifier] = dict(id=identifier, name=identifier, label=item["disName"],
                address=urlsplit(address).hostname, hostname=urlsplit(item["Address"][0]["URL"]).hostname,
                provider=item.get("Provider", self.settings.get("provider", "prometheus")),
                channels=list(channels), temperature_c=None, measured_at=None, received_at=None,
                status="starting", max_age_seconds=age, override=False, manual_percent=50,
                requested_pwm=100 if channels else None, pwm=None, policy="FAILSAFE",
                safety_forced=bool(channels), safety_reason="Waiting for first valid reading")
            self.histories[identifier] = deque(maxlen=600)

    def _event(self, message, kind="info"):
        self.events.appendleft(dict(timestamp=self.clock(), message=message, kind=kind))

    def _policy(self, node, now):
        temp, timestamp = node["temperature_c"], node["measured_at"]
        reason = None
        if node["status"] != "online" or temp is None or timestamp is None:
            reason = "Waiting for first valid reading" if node["status"] == "starting" else "Sensor unavailable or invalid"
        elif now - timestamp > node["max_age_seconds"] or timestamp > now + 5:
            node["status"] = "stale"
            reason = "Temperature reading is stale"
        elif temp >= 59:
            reason = "High temperature · 59°C safety threshold"
        if self.actuation_error:
            reason = "Fan output write failed; retrying full output"
        node["safety_forced"] = bool(reason and node["channels"])
        node["safety_reason"] = reason
        node["policy"] = "HIGH" if reason and temp is not None and temp >= 59 and not self.actuation_error else "FAILSAFE" if reason else "MANUAL" if node["override"] else (
            "HIGH" if temp >= 59 else "MED" if temp > 40 else "LOW")
        node["requested_pwm"] = None if not node["channels"] else 100 if reason else (
            node["manual_percent"] if node["override"] else 75 if temp > 40 else 35)

    def _apply(self):
        now = self.clock()
        requested = {}
        for node in self.nodes.values():
            self._policy(node, now)
            for channel in node["channels"]:
                requested[channel] = max(requested.get(channel, 0), node["requested_pwm"])
        try:
            for channel, percent in requested.items():
                if self.outputs.get(channel) != percent:
                    self.writer(channel, percent, "DASHBOARD")
                    self.outputs[channel] = percent
        except Exception as error:
            self.outputs.clear()
            self.actuation_error = str(error)
            for node in self.nodes.values():
                node.update(pwm=None, safety_forced=bool(node["channels"]),
                            safety_reason="Fan output write failed; actual output unknown")
            self._event("Fan output write failed; full output will be retried", "danger")
            raise RuntimeError("Fan output failed; command was not acknowledged") from error
        self.actuation_error = None
        for node in self.nodes.values():
            node["pwm"] = max((self.outputs[c] for c in node["channels"]), default=None)
            node["shared_channel_limited"] = node["pwm"] != node["requested_pwm"]

    def tick(self):
        """Independent one-second watchdog; polling delays cannot keep data fresh."""
        with self.lock:
            self._apply()

    def update_reading(self, identifier, reading):
        with self.lock:
            node = self.nodes[identifier]
            before = node["status"]
            temp, timestamp = reading.get("temperature_c"), reading.get("timestamp")
            valid = (type(temp) in (int, float) and math.isfinite(temp) and 0 <= temp <= 150
                     and type(timestamp) in (int, float) and math.isfinite(timestamp)
                     and -5 <= self.clock() - timestamp <= node["max_age_seconds"])
            node.update(temperature_c=temp if valid else None, measured_at=timestamp if valid else None,
                        received_at=self.clock(), status="online" if valid else reading.get("status", "invalid"))
            if not valid and node["status"] == "online":
                node["status"] = "invalid"
            history = self.histories[identifier]
            point = dict(timestamp=timestamp if valid else self.clock(), temperature_c=temp if valid else None)
            if not history or point["timestamp"] > history[-1]["timestamp"]:
                history.append(point)
            if before != node["status"] and before != "starting":
                self._event(node["name"] + (" sensor recovered" if valid else " sensor unavailable · failsafe active"),
                            "info" if valid else "danger")
            self._apply()

    def set_override(self, identifier, enabled, percent):
        if type(enabled) is not bool or type(percent) is not int or not 0 <= percent <= 100:
            raise ValueError("Override requires a boolean enabled and an integer percent from 0 to 100")
        with self.lock:
            if identifier not in self.nodes:
                raise ValueError("Unknown node")
            node = self.nodes[identifier]
            if not node["channels"]:
                raise ValueError("This node has no assigned fan channels")
            previous = node["override"], node["manual_percent"]
            node.update(override=enabled, manual_percent=percent)
            try:
                self._apply()
            except RuntimeError:
                node["override"], node["manual_percent"] = previous
                raise
            self._event(node["name"] + (" manual target set to " + str(percent) + "%" if enabled else " returned to automatic control"))
            return copy.deepcopy(node)

    def set_demo_fault(self, identifier, enabled):
        if not self.demo or identifier not in self.nodes or type(enabled) is not bool:
            raise ValueError("Sensor simulation is available only for known demo nodes")
        with self.lock:
            if enabled:
                self.demo_faults.add(identifier)
                self.update_reading(identifier, dict(status="unreachable"))
            else:
                self.demo_faults.discard(identifier)

    def snapshot(self):
        with self.lock:
            now = self.clock()
            nodes, legacy = [], []
            for identifier, original in self.nodes.items():
                history = self.histories[identifier]
                while history and history[0]["timestamp"] < now - self.retention:
                    history.popleft()
                node = copy.deepcopy(original)
                node["channel_outputs"] = {str(channel): self.outputs.get(channel) for channel in node["channels"]}
                node["age_seconds"] = max(0, now - node["measured_at"]) if node["measured_at"] is not None else None
                node["history"] = list(history)
                nodes.append(node)
                color = "#FF8000" if node["policy"] == "FAILSAFE" else "#FF0000" if node["temperature_c"] is not None and node["temperature_c"] >= 59 else "#FFFF00" if node["temperature_c"] is not None and node["temperature_c"] > 40 else "#00FF00"
                legacy.append({identifier: dict(name=identifier, disName=node["label"],
                    temp="-1" if node["temperature_c"] is None or node["status"] != "online" else format(node["temperature_c"], ".6g"),
                    color=color, speed=node["policy"])})
            return dict(schema_version=1, mode="demo" if self.demo else "live", server_time=now,
                        uptime_seconds=max(0, now - self.started_at), retention_seconds=self.retention,
                        poll_interval_seconds=2 if self.demo else 10, nodes=nodes, data=legacy,
                        events=list(self.events), actuation_error=self.actuation_error,
                        tft={key: value for key, value in self.tft.items() if key != "data_url"},
                        controller=copy.deepcopy(self.controller),
                        demo_faults=sorted(self.demo_faults))

    def update_controller(self, temperature_c, uptime_seconds):
        valid = type(temperature_c) in (int, float) and math.isfinite(temperature_c) and 0 <= temperature_c <= 150
        valid_uptime = type(uptime_seconds) in (int, float) and math.isfinite(uptime_seconds) and uptime_seconds >= 0
        with self.lock:
            self.controller.update(temperature_c=temperature_c if valid else None,
                                   temperature_status="online" if valid else "unavailable",
                                   uptime_seconds=uptime_seconds if valid_uptime else None,
                                   sampled_at=self.clock())

    def latest_status(self):
        """Compact public HTTP contract: latest values only, no time/history."""
        snapshot = self.snapshot()
        data = []
        for node, legacy in zip(snapshot["nodes"], snapshot["data"]):
            values = dict(legacy[node["id"]])
            values.update(channels=node["channels"], fan_percent=node["pwm"],
                          channel_outputs=node["channel_outputs"],
                          override=node["override"], manual_percent=node["manual_percent"] if node["override"] else None,
                          status=node["status"], safety_forced=node["safety_forced"],
                          safety_reason=node["safety_reason"])
            data.append({node["id"]: values})
        return dict(mode=snapshot["mode"], data=data)

    def publish_tft(self, image, rotation, awake=True, countdown=None):
        from tft_render import encode_frame
        if rotation not in (0, 180) or image.width > 512 or image.height > 512:
            raise ValueError("Unsupported TFT frame")
        data_url = encode_frame(image, rotation)
        with self.lock:
            self.tft.update(available=True, awake=bool(awake), captured_at=self.clock(),
                            sequence=self.tft["sequence"] + 1, width=image.width, height=image.height,
                            rotation=rotation, countdown=countdown, data_url=data_url)

    def set_tft_awake(self, awake):
        with self.lock:
            self.tft.update(awake=bool(awake), sequence=self.tft["sequence"] + 1)

    def tft_snapshot(self):
        with self.lock:
            return copy.deepcopy(self.tft)
