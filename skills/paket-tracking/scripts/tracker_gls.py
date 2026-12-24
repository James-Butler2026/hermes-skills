"""GLS: öffentliche Abfrage von gls-group.eu. Kennt nicht jede Nummer; dann bleibt der Status unbekannt."""
import json
import urllib.error
import urllib.parse
import urllib.request

from status import status_aus_text

URL = "https://gls-group.eu/app/service/search/rest/de/de/routing/parcel?"
KOPF = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64)", "Accept": "application/json"}


def verfolgen(code: str) -> dict:
    req = urllib.request.Request(URL + urllib.parse.urlencode({"search": code}), headers=KOPF)
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return auswerten(json.load(r))
    except urllib.error.HTTPError as e:
        if e.code in (404, 500):  # so antwortet GLS bei unbekannten Nummern
            return {"status": "unknown", "text": "", "events": []}
        raise


def auswerten(daten: dict) -> dict:
    pakete = daten.get("parcels") or daten.get("shipments") or []
    if not pakete:
        return {"status": "unknown", "text": "", "events": []}
    p = pakete[0] if isinstance(pakete, list) else pakete
    text = p.get("statusText") or p.get("status") or p.get("statusDescription") or ""
    events = [(e.get("dateTime") or e.get("date") or "", e.get("description") or e.get("status") or "")
              for e in p.get("events") or p.get("history") or [] if isinstance(e, dict)]
    return {"status": status_aus_text(str(text)), "text": str(text), "events": events}
