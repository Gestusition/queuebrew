"""Pushover alerts to staff when the live queue reaches the profile's alert threshold."""

import logging
import threading
import time
import urllib.parse
import urllib.request

from config import ALERT_COOLDOWN_MINUTES, PUSHOVER_APP_TOKEN, PUSHOVER_USER_KEY

_alert_lock = threading.Lock()
_last_alert = 0.0


def send_pushover(occupancy: int) -> None:
    global _last_alert
    if not PUSHOVER_APP_TOKEN or not PUSHOVER_USER_KEY:
        return
    with _alert_lock:
        if _last_alert and time.monotonic() - _last_alert < ALERT_COOLDOWN_MINUTES * 60:
            return
        _last_alert = time.monotonic()
    body = urllib.parse.urlencode(
        {
            "token": PUSHOVER_APP_TOKEN,
            "user": PUSHOVER_USER_KEY,
            "title": "QueueBrew high demand",
            "message": f"Current occupancy is {occupancy}. Review the staffing recommendation.",
        }
    ).encode("utf-8")
    try:
        request = urllib.request.Request("https://api.pushover.net/1/messages.json", data=body, method="POST")
        with urllib.request.urlopen(request, timeout=4) as response:
            if response.status != 200:
                logging.warning("Pushover returned HTTP %s", response.status)
    except Exception as error:
        logging.warning("Pushover notification failed: %s", error)
