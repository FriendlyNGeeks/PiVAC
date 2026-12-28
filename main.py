# SPDX-FileCopyrightText: 2021 ladyada for Adafruit Industries
# SPDX-License-Identifier: MIT

"""Run the monitor and HTTP API concurrently; let systemd restart on failure."""
import concurrent.futures
import logging
import os

from api_monitor import monitor
from api_server import apiHttp
import fetchFans


def start_Service(name, service):
    logging.info("Starting service: %s", name)
    service.start()


def main():
    logging.basicConfig(level=logging.INFO)
    os.environ["jsonData"] = '{"data":[]}'
    fetchFans.initialize()
    # Start configured fans at full output before potentially slow network fetches.
    from fetchConfig import fetch_Settings
    for item in fetch_Settings():
        if item["Fan"] not in (None, "null"):
            fetchFans.set_Fan_Speed(item["Fan"], 100, "STARTUP")
    services = [("monitor", monitor()), ("api", apiHttp())]
    executor = concurrent.futures.ThreadPoolExecutor(max_workers=2)
    futures = [executor.submit(start_Service, name, service) for name, service in services]
    done, _ = concurrent.futures.wait(futures, return_when=concurrent.futures.FIRST_COMPLETED)
    for future in done:
        try:
            future.result()
        except Exception:
            logging.exception("PiVAC service failed")
    # A sibling may be in a blocking server loop. Exit the process for systemd.
    logging.error("A PiVAC worker stopped; restarting through systemd")
    os._exit(1)


if __name__ == "__main__":
    main()
