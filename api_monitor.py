# SPDX-FileCopyrightText: 2021 ladyada for Adafruit Industries
# SPDX-License-Identifier: MIT
"""TFT rendering and button polling stay responsive during temperature requests."""
import concurrent.futures
import logging
import os
import subprocess
import time
from pathlib import Path

from tft_render import render_tft, rows_from_status
from host_metrics import read_host_metrics
from controls import ButtonControls
from hardware import Display, GPIO, load_config
import fetchConfig
import fetchTemps
from fan_state import FanState
import fetchFans


class monitor:
    def __init__(self, state=None, config=None, settings=None):
        self.mainConfig = config if config is not None else fetchConfig.fetch_Settings()
        self.temperature_settings = settings if settings is not None else fetchTemps.load_settings()
        self.state = state or FanState(self.mainConfig, fetchFans.set_Fan_Speed, self.temperature_settings)
        self.hardware = load_config()
        self.disp = Display(self.hardware)
        self.rotation = self.hardware["rotation"]
        self.backlight = GPIO(self.hardware["backlight"], output=True, value=True)
        self.buttonA = GPIO(self.hardware["button_a"], pull_up=True)
        self.buttonB = GPIO(self.hardware["button_b"], pull_up=True)
        self.controls = ButtonControls(time.monotonic(), self.hardware["shutdown_button"])
        self.screen_awake = True
        self.rows = []
        self._render(None)

    def _fetch_temperatures(self):
        for item in self.mainConfig:
            reading = fetchTemps.temperature_reading(item, self.temperature_settings)
            self.state.update_reading(item["Name"], reading)
        snapshot = self.state.snapshot()
        return rows_from_status(snapshot), snapshot

    def _render(self, countdown):
        addresses = subprocess.check_output(["hostname", "-I"], timeout=2).decode().split()
        address = addresses[0] if addresses else "No IP"
        host = read_host_metrics()
        self.state.update_controller(**host)
        uptime_seconds = host["uptime_seconds"] or 0
        self.image = render_tft(rows_from_status(self.state.snapshot()), address, os.getloadavg()[0],
                                uptime_seconds, countdown, self.disp.width, self.disp.height)
        if self.screen_awake:
            self.disp.image(self.image, self.rotation)
        # The software mirror stays current even when the physical panel sleeps.
        self.state.publish_tft(self.image, self.rotation, self.screen_awake, countdown)

    def start(self):
        next_fetch, next_frame = 0.0, 0.0
        future = None
        last_countdown = None
        # Only network fetching/fan updates run here. GPIO polling stays on this
        # thread at 50 Hz even while a remote node is unreachable.
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as network:
            while True:
                now = time.monotonic()
                state = self.controls.update(not self.buttonA.value, not self.buttonB.value, now)
                for event in state["events"]:
                    logging.info(event)
                self.backlight.value = state["backlight"]
                if self.screen_awake != state["backlight"]:
                    self.disp.set_sleep(not state["backlight"])
                    self.screen_awake = state["backlight"]
                    self.state.set_tft_awake(self.screen_awake)
                    logging.info("TFT %s", "awake" if self.screen_awake else "asleep")
                if state["shutdown"]:
                    logging.warning("Button A held five seconds; powering off")
                    subprocess.run(["/usr/bin/systemctl", "poweroff"], check=True)
                    return
                if future is not None and future.done():
                    self.rows, _ = future.result()
                    future = None
                if future is None and now >= next_fetch:
                    future = network.submit(self._fetch_temperatures)
                    next_fetch = now + 10
                if now >= next_frame or state["countdown"] != last_countdown:
                    self._render(state["countdown"])
                    last_countdown = state["countdown"]
                    next_frame = now + 1
                time.sleep(0.02)
