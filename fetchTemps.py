"""Temperature providers and fail-safe fan policy."""
import json
import logging
import math
from pathlib import Path
import time
from urllib.parse import urlsplit, urlunsplit
import requests
import fetchFans

PROVIDERS = {"prometheus": 9090, "pivac": 9510}
SETTINGS = Path("/etc/pivac/temperature.json")


def load_settings():
    try:
        settings = json.loads(SETTINGS.read_text())
        if not isinstance(settings, dict):
            raise ValueError("Temperature settings must be an object")
        return settings
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as error:
        logging.error("Cannot read temperature settings; failing safe: %s", error)
        return {"provider": None}


def endpoint(address, provider, port=None):
    parts = urlsplit(address)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValueError("Temperature address must be an HTTP(S) URL")
    host = parts.hostname
    if ":" in host:
        host = "[" + host + "]"
    number = int(port if port is not None else parts.port or PROVIDERS[provider])
    if not 1 <= number <= 65535:
        raise ValueError("Invalid port")
    return urlunsplit((parts.scheme, host + ":" + str(number), parts.path.rstrip("/"), "", ""))


def valid_temperature(value):
    if isinstance(value, bool):
        raise ValueError("Invalid temperature")
    value = float(value)
    if not math.isfinite(value) or not 0 <= value <= 150:
        raise ValueError("Temperature outside supported range (0..150 C)")
    return value


def measurement(payload, provider, max_age, now):
    if not isinstance(payload, dict):
        raise ValueError("Invalid temperature response")
    if provider == "prometheus":
        if payload.get("status") != "success":
            raise ValueError("Prometheus query failed")
        timestamp, value = payload["data"]["result"][0]["value"]
    else:
        timestamp, value = payload["timestamp"], payload["temperature_c"]
    if isinstance(timestamp, bool):
        raise ValueError("Invalid timestamp")
    timestamp = float(timestamp)
    if not math.isfinite(timestamp) or not -5 <= now - timestamp <= max_age:
        raise ValueError("Stale or future temperature")
    return valid_temperature(value)


def temperature_reading(node, settings=None):
    settings = settings or {}
    try:
        provider = node.get("Provider", settings.get("provider", "prometheus"))
        if provider not in PROVIDERS:
            raise ValueError("Unknown temperature provider")
        port = node.get("Port", settings.get("port") if provider == settings.get("provider", "prometheus") else None)
        max_age = float(node.get("MaxAgeSeconds", settings.get("max_age_seconds", 30)))
        if not math.isfinite(max_age) or max_age <= 0:
            raise ValueError("Invalid maximum age")
        addresses = [node["Address"][0]["URL"], node["Address"][1]["IP"]]
    except (KeyError, IndexError, TypeError, ValueError, AttributeError):
        return {"temperature_c": None, "timestamp": None, "status": "invalid"}
    failure = "unreachable"
    for address in addresses:
        try:
            url = endpoint(address, provider, port)
            kwargs = {"timeout": (3, 5)}
            if provider == "prometheus":
                url += "/api/v1/query"
                kwargs["params"] = {"query": 'round(node_thermal_zone_temp{type="cpu-thermal"})'}
            else:
                url += "/temperature"
            response = requests.get(url, **kwargs)
            response.raise_for_status()
            payload = response.json()
            value = measurement(payload, provider, max_age, time.time())
            timestamp = payload["data"]["result"][0]["value"][0] if provider == "prometheus" else payload["timestamp"]
            return {"temperature_c": value, "timestamp": float(timestamp), "status": "online"}
        except (requests.RequestException, OSError):
            continue
        except (ValueError, KeyError, IndexError, TypeError, AttributeError) as error:
            failure = "stale" if "Stale or future" in str(error) else "invalid"
    return {"temperature_c": None, "timestamp": None, "status": failure}


def temperature_response(node, settings=None):
    reading = temperature_reading(node, settings)
    return "-1" if reading["temperature_c"] is None else format(reading["temperature_c"], ".6g")


def prometheusResponse(name, url, ip):
    """Legacy public entry point."""
    return temperature_response({"Name": name, "Address": [{"URL": url}, {"IP": ip}]})


def get_Color(temp, fan):
    try:
        temp = valid_temperature(temp)
    except (ValueError, TypeError):
        temp = -1
    if temp < 0:
        if fan not in (None, "null"):
            fetchFans.set_Fan_Speed(fan, 100, "FAILSAFE")
        return ["#FF8000", "FAILSAFE"]
    if temp >= 59:
        # set fan(x) to HIGH
        if fan not in (None, "null"):
            fetchFans.set_Fan_Speed(fan, 100, "HIGH")
            # temp red
        return ["#FF0000", "HIGH"]
    elif temp > 40:
        # set fan(x) to MED
        if fan not in (None, "null"):
            fetchFans.set_Fan_Speed(fan, 75, "MED")
            # temp yellow
        return ["#FFFF00","MED"]
    else:
        # set fan(x) to LOW
        if fan not in (None, "null"):
            fetchFans.set_Fan_Speed(fan, 35, "LOW")
            # temp green
        return ["#00FF00","LOW"]
