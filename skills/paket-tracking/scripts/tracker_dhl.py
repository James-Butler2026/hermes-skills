"""DHL: öffentliche Sendungsverfolgung von dhl.de (JSON, ohne Schlüssel, nicht offiziell dokumentiert)."""
import json
import time
import urllib.parse
import urllib.request

from status import status_aus_text

URL = "https://www.dhl.de/int-verfolgen/data/search?"
KOPF = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64)", "Accept": "application/json",
        "Referer": "https://www.dhl.de/"}


def verfolgen(code: str) -> dict:
    url = URL + urllib.parse.urlencode({"piececode": code, "language": "de"})
    for versuch in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=KOPF), timeout=30) as r:
                return auswerten(json.load(r))
        except (OSError, ValueError):
            if versuch == 2:
                raise
            time.sleep(2 * (versuch + 1))
    raise RuntimeError("unerreichbar")


def auswerten(daten: dict) -> dict:
    events, text = [], ""
    for sendung in daten.get("sendungen") or []:
        verlauf = (sendung.get("sendungsdetails") or {}).get("sendungsverlauf") or {}
        text = text or verlauf.get("status") or ""
        events += [(e.get("datum") or "", e["status"]) for e in verlauf.get("events") or [] if e.get("status")]
    return {"status": status_aus_text(text), "text": text, "events": events}
