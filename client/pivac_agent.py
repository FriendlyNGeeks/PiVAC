#!/usr/bin/env python3
"""Standalone Linux CPU/SoC temperature agent; Python standard library only."""
import argparse
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import math
from pathlib import Path
import threading
import time


def read_temperature(root=Path("/sys/class/thermal"), zones=()):
    candidates = [Path(zone) for zone in zones] if zones else list(root.glob("thermal_zone*"))
    preferred = []
    if not zones:
        for zone in candidates:
            try:
                kind = (zone / "type").read_text().lower()
                if any(token in kind for token in ("cpu", "soc", "package", "pkg")):
                    preferred.append(zone)
            except OSError:
                continue
    values = []
    for zone in preferred or candidates:
        try:
            value = float((zone / "temp").read_text()) / 1000
            if math.isfinite(value) and 0 <= value <= 150:
                values.append(value)
        except (OSError, ValueError):
            continue
    if not values:
        raise ValueError("No readable thermal sensor in range 0..150 C")
    return max(values)


class History:
    def __init__(self, interval=5, retention=600):
        if not math.isfinite(interval) or interval < 0.1:
            raise ValueError("Sample interval must be at least 0.1 seconds")
        if not math.isfinite(retention) or not interval <= retention <= 86400:
            raise ValueError("Retention must be between sample interval and 86400 seconds")
        self.interval, self.retention = interval, retention
        self.samples = deque(maxlen=min(10000, math.ceil(retention / interval) + 1))
        self.latest = None
        self.lock = threading.Lock()

    def sample(self, reader=read_temperature, now=None, monotonic=None):
        now = time.time() if now is None else now
        monotonic = time.monotonic() if monotonic is None else monotonic
        try:
            value = reader()
            if isinstance(value, bool) or not math.isfinite(value) or not 0 <= value <= 150:
                raise ValueError("Invalid temperature")
        except (OSError, ValueError, TypeError):
            value = None
        with self.lock:
            self.latest = {"timestamp": now, "temperature_c": value}
            if value is not None:
                self.samples.append((monotonic, dict(self.latest)))
            self._prune(monotonic)

    def _prune(self, now):
        while self.samples and now - self.samples[0][0] > self.retention:
            self.samples.popleft()

    def snapshot(self, monotonic=None):
        with self.lock:
            self._prune(time.monotonic() if monotonic is None else monotonic)
            samples = [dict(sample) for _, sample in self.samples]
            values = [sample["temperature_c"] for sample in samples]
            return dict(self.latest or {"timestamp": None, "temperature_c": None},
                        average_c=sum(values) / len(values) if values else None,
                        maximum_c=max(values) if values else None,
                        sample_interval_seconds=self.interval,
                        retention_seconds=self.retention, history=samples)


def handler_for(history):
    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            super().setup()
            self.connection.settimeout(3)

        def do_GET(self):
            if self.path != "/temperature":
                self.send_error(404)
                return
            payload = history.snapshot()
            body = json.dumps(payload, allow_nan=False).encode()
            self.send_response(200 if payload["temperature_c"] is not None else 503)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass
    return Handler


def arguments(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bind", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=9510)
    parser.add_argument("--interval", type=float, default=5)
    parser.add_argument("--retention", type=float, default=600)
    parser.add_argument("--zone", action="append", default=[], help="Thermal zone directory; repeat for multiple sensors")
    args = parser.parse_args(argv)
    if not 1024 <= args.port <= 65535:
        parser.error("Unprivileged client port must be in 1024..65535")
    try:
        History(args.interval, args.retention)
    except ValueError as error:
        parser.error(str(error))
    return args


def main(argv=None):
    args = arguments(argv)
    history = History(args.interval, args.retention)
    stop = threading.Event()

    def sample_loop():
        failed = None
        while not stop.is_set():
            history.sample(lambda: read_temperature(zones=args.zone))
            unavailable = history.snapshot()["temperature_c"] is None
            if unavailable != failed:
                print("No readable CPU/SoC thermal sensor (0..150 C). Check /sys/class/thermal, permissions, or --zone. HTTP 503; controller fails safe."
                      if unavailable else "CPU/SoC temperature sensor available.", flush=True)
                failed = unavailable
            stop.wait(args.interval)

    server = ThreadingHTTPServer((args.bind, args.port), handler_for(history))
    sampler = threading.Thread(target=sample_loop, daemon=True)
    sampler.start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        server.server_close()
        sampler.join(timeout=5)


if __name__ == "__main__":
    main()
