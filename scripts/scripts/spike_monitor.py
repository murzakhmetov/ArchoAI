"""Storage conditions from the Spike sensor unit (ESP32 -> public.sensor_data) for the scanner window.

The latest reading is fetched from the Pi server every 30 s and shown as one line:
"Spike: 24.5 °C, 45 %, air 300 PPM (2 min ago)". Thresholds are the app's (models/sensor_data.dart):
green when all are normal, yellow on a warning, red on a critical value; grey when the last reading
is older than 15 minutes (the device is not sending).
"""
import datetime
import threading

import requests

REFRESH_SECONDS = 30
STALE_SECONDS = 15 * 60
GREEN, YELLOW, RED, GREY = (140, 255, 140), (255, 210, 90), (255, 110, 110), (190, 190, 190)


def status(temperature, humidity, air_quality):
    """'NORMAL', 'WARNING' or 'CRITICAL' for the worst of the three values (same limits as the app)."""
    levels = []
    levels.append(2 if temperature < 15 or temperature > 30 else 1 if temperature < 18 or temperature > 26 else 0)
    levels.append(2 if humidity < 30 or humidity > 70 else 1 if humidity < 40 or humidity > 60 else 0)
    levels.append(2 if air_quality > 1000 else 1 if air_quality > 500 else 0)
    return ("NORMAL", "WARNING", "CRITICAL")[max(levels)]


def age_text(seconds):
    if seconds < 90:
        return "just now"
    minutes = seconds / 60
    if minutes < 90:
        return f"{minutes:.0f} min ago"
    hours = minutes / 60
    if hours < 36:
        return f"{hours:.0f} h ago"
    days = hours / 24
    return f"{days:.0f} days ago"


def line(row, now=None):
    """(text, RGB colour) for the latest sensor_data row, or a 'no data' line."""
    if not row:
        return "Spike: no readings on the server", GREY
    t, h, a = float(row["temperature"]), float(row["humidity"]), float(row["air_quality"])
    now = now or datetime.datetime.now(datetime.timezone.utc)
    created = datetime.datetime.fromisoformat(str(row["created_at"]).replace("Z", "+00:00"))
    seconds = max(0.0, (now - created).total_seconds())
    state = status(t, h, a)
    text = f"Spike: {t:.1f} °C, {h:.0f} %, air {a:.0f} PPM, {state} ({age_text(seconds)})"
    if seconds > STALE_SECONDS:
        return text + ": device not sending", GREY
    return text, {"NORMAL": GREEN, "WARNING": YELLOW, "CRITICAL": RED}[state]


def latest(base_url, key, timeout=5):
    response = requests.get(f"{base_url}/rest/v1/sensor_data",
                            params={"select": "temperature,humidity,air_quality,created_at",
                                    "order": "created_at.desc", "limit": "1"},
                            headers={"apikey": key, "Authorization": f"Bearer {key}"}, timeout=timeout)
    response.raise_for_status()
    rows = response.json()
    return rows[0] if rows else None


class SpikeMonitor:
    """Background thread: puts the Spike line into ``show(text, colour)`` now and every 30 s."""

    def __init__(self, base_url, key, show, refresh=REFRESH_SECONDS):
        self.base_url, self.key, self.show, self.refresh = base_url, key, show, refresh
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="spike-monitor", daemon=True)

    def start(self):
        self._thread.start()
        return self

    def _run(self):
        while True:
            try:
                text, color = line(latest(self.base_url, self.key))
            except Exception as exc:  # server down or offline: say so, try again later
                text, color = f"Spike: server not reachable ({type(exc).__name__})", GREY
            self.show(text, color)
            if self._stop.wait(self.refresh):
                return

    def stop(self):
        self._stop.set()
