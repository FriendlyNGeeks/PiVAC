# SPDX-FileCopyrightText: 2021 ladyada for Adafruit Industries
# SPDX-License-Identifier: MIT
"""TFT rendering and button polling stay responsive during temperature requests."""
import concurrent.futures
import json
import logging
import os
import subprocess
import time
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from controls import ButtonControls
from hardware import Display, GPIO, load_config
import fetchConfig
import fetchTemps


class monitor:
    def __init__(self):
        self.mainConfig = fetchConfig.fetch_Settings()
        self.hardware = load_config()
        self.disp = Display(self.hardware)
        self.image = Image.new("RGB", (self.disp.width, self.disp.height))
        self.draw = ImageDraw.Draw(self.image)
        self.font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 22)
        self.small_font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 16)
        self.rotation = self.hardware["rotation"]
        self.backlight = GPIO(self.hardware["backlight"], output=True, value=True)
        self.buttonA = GPIO(self.hardware["button_a"], pull_up=True)
        self.buttonB = GPIO(self.hardware["button_b"], pull_up=True)
        self.controls = ButtonControls(time.monotonic(), self.hardware["shutdown_button"])
        self.screen_awake = True
        self.rows = []
        self._render(None)

    def _fetch_temperatures(self):
        rows, data = [], []
        for item in self.mainConfig:
            name, label = item["Name"], item["disName"]
            degree = fetchTemps.prometheusResponse(name, item["Address"][0]["URL"],
                                                   item["Address"][1]["IP"])
            color, speed = fetchTemps.get_Color(int(degree), item["Fan"])
            text = label + (": NA" if degree in ("-1", "", "0") else ": " + degree + "Â°")
            rows.append((text, color))
            data.append({name: dict(name=name, disName=label, temp=degree,
                                   color=color, speed=speed)})
        return rows, {"data": data}

    def _render(self, countdown):
        self.draw.rectangle((0, 0, self.disp.width, self.disp.height), fill=0)
        if countdown is not None:
            lines = [("Hold A to", "#FFFFFF"), ("shut down", "#FFFFFF"),
                     (str(countdown) + "s", "#FF8000"), ("Release to", "#AAAAAA"),
                     ("cancel", "#AAAAAA")]
        else:
            addresses = subprocess.check_output(["hostname", "-I"], timeout=2).decode().split()
            address = addresses[0] if addresses else "No IP"
            uptime_seconds = float(Path("/proc/uptime").read_text().split()[0])
            hours, remainder = divmod(int(uptime_seconds), 3600)
            minutes = remainder // 60
            # IP uses a smaller font so the entire address fits the narrow panel.
            self.draw.text((2, 2), address, font=self.small_font, fill="#FFFFFF")
            lines = [("CPU: %.2f" % os.getloadavg()[0], "#AAAAAA"),
                     ("UT: %dh %02dm" % (hours, minutes), "#4488FF")]
            lines += self.rows or [("Fetching...", "#FF8000")]
        y = 2 if countdown is not None else 24
        for text, color in lines:
            self.draw.text((2, y), text, font=self.font, fill=color)
            y += 28
        self.disp.image(self.image, self.rotation)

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
                    logging.info("TFT %s", "awake" if self.screen_awake else "asleep")
                if state["shutdown"]:
                    logging.warning("Button A held five seconds; powering off")
                    subprocess.run(["/usr/bin/systemctl", "poweroff"], check=True)
                    return
                if future is not None and future.done():
                    self.rows, data = future.result()
                    os.environ["jsonData"] = json.dumps(data)
                    future = None
                if future is None and now >= next_fetch:
                    future = network.submit(self._fetch_temperatures)
                    next_fetch = now + 120
                if self.screen_awake and (now >= next_frame or state["countdown"] != last_countdown):
                    self._render(state["countdown"])
                    last_countdown = state["countdown"]
                    next_frame = now + 1
                time.sleep(0.02)
