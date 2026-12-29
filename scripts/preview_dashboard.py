#!/usr/bin/env python3
"""Local-only dashboard simulator. Never imports or writes fan hardware."""
import argparse
import asyncio
import contextlib
import math
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from aiohttp import web
from api_server import create_app
from fan_state import FanState
from tft_render import render_tft, rows_from_status

DEMO_CONFIG = [dict(Name=name, disName=label, Provider="pivac", Fan=fan,
                   Address=[{"URL": "http://" + name.lower() + ".local:9510"},
                            {"IP": "http://192.168.5." + str(address) + ":9510"}])
               for name, label, address, fan in [("PROXMOX", "Prox", 160, 3),
                   ("WATCHTOWER", "Watch", 151, 7), ("PEONS", "Peons", 158, 11),
                   ("ZEROSOL", "0-Sol", 156, 15)]]


def temperature(index, timestamp, epoch):
    elapsed = timestamp - epoch
    return round([46.4, 52.1, 38.2, 43.3][index]
                 + 2.2 * math.sin(elapsed / 77 + index * 1.3)
                 + 0.7 * math.sin(elapsed / 19 + index * 2), 1)


def demo_app():
    epoch = time.time()
    simulated_clock = [epoch - 600]
    state = FanState(DEMO_CONFIG, writer=lambda *args: None, demo=True,
                     clock=lambda: simulated_clock[0] if simulated_clock[0] is not None else time.time())
    for step in range(121):
        timestamp = epoch - 600 + step * 5
        simulated_clock[0] = timestamp
        for index, node in enumerate(DEMO_CONFIG):
            state.update_reading(node["Name"], dict(temperature_c=temperature(index, timestamp, epoch),
                                                  timestamp=timestamp, status="online"))
    simulated_clock[0] = None
    state.started_at = epoch
    state._event("Local simulator started · generated temperature history", "demo")
    state.update_controller(47.2, 3600)
    frame = render_tft(rows_from_status(state.snapshot()), "127.0.0.1", 0.12, 3600)
    state.publish_tft(frame, 0, True)
    app = create_app(state)

    async def simulation(app):
        async def loop():
            while True:
                timestamp = time.time()
                for index, node in enumerate(DEMO_CONFIG):
                    with state.lock:
                        if node["Name"] in state.demo_faults:
                            continue
                    state.update_reading(node["Name"], dict(temperature_c=temperature(index, timestamp, epoch),
                                                          timestamp=timestamp, status="online"))
                physical_awake = state.tft_snapshot()["awake"] is not False
                state.update_controller(round(47.2 + .5 * math.sin((timestamp - epoch) / 40), 1),
                                        3600 + timestamp - epoch)
                frame = render_tft(rows_from_status(state.snapshot()), "127.0.0.1", 0.12,
                                   3600 + timestamp - epoch)
                state.publish_tft(frame, 0, physical_awake)
                await asyncio.sleep(2)
        task = asyncio.create_task(loop())
        yield
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
    app.cleanup_ctx.append(simulation)
    return app


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8088)
    args = parser.parse_args()
    web.run_app(demo_app(), host="127.0.0.1", port=args.port)
