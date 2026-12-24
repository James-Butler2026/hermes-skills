#!/usr/bin/env python3
"""Paketverfolgung: Nummer eintragen, Status prüfen, nur Änderungen melden.

    paket.py add NUMMER [--carrier dhl|hermes|gls|dpd] [--desc "Text"]
    paket.py list
    paket.py check             alle offenen Pakete prüfen (für Cron, --no-agent)
    paket.py check --dry-run   nur anzeigen, nichts speichern
    paket.py remove NR

`check` gibt nur etwas aus, wenn sich ein Status geändert hat. DPD wird nur gespeichert
und verlinkt, nicht automatisch abgefragt.

Datenbank: PACKAGES_DB, sonst $HERMES_HOME/data/packages.db.
"""
from __future__ import annotations

import argparse
import os
import re
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote_plus

sys.path.insert(0, str(Path(__file__).resolve().parent))
from status import status_aus_text  # noqa: E402

HOME = Path(os.environ.get("HERMES_HOME") or Path.home() / ".hermes")
DB = Path(os.environ.get("PACKAGES_DB") or HOME / "data" / "packages.db")

LINKS = {
    "dhl": "https://www.dhl.de/de/privatkunden/pakete-empfangen/verfolgen.html?piececode={}",
    "hermes": "https://www.myhermes.de/empfangen/sendungsverfolgung/sendungsinformation#{}",
    "gls": "https://www.gls-pakete.de/reach-sendungsverfolgung?trackingNumber={}",
    "dpd": "https://tracking.dpd.de/status/de_DE/parcel/{}",
}
NAMEN = {"registered": "angekündigt", "in_transit": "unterwegs", "in_delivery": "in Zustellung",
         "in_store": "liegt zur Abholung bereit", "failed": "Zustellung fehlgeschlagen",
         "delivered": "zugestellt"}


def verbinden() -> sqlite3.Connection:
    DB.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB, timeout=10)
    con.row_factory = sqlite3.Row
    con.executescript("""
        CREATE TABLE IF NOT EXISTS packages (
            id INTEGER PRIMARY KEY AUTOINCREMENT, tracking_code TEXT UNIQUE NOT NULL,
            carrier TEXT NOT NULL, description TEXT, status TEXT DEFAULT 'registered',
            created_at TEXT, updated_at TEXT, delivered INTEGER DEFAULT 0, delivered_at TEXT);
        CREATE TABLE IF NOT EXISTS package_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            package_id INTEGER NOT NULL REFERENCES packages(id),
            timestamp TEXT, status TEXT, description TEXT,
            UNIQUE (package_id, timestamp, description));
    """)
    return con


def jetzt() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def carrier_erkennen(code: str) -> str | None:
    """Paketdienst aus dem Nummernformat. None = nicht eindeutig."""
    for muster, dienst in ((r"H\d{16,20}", "hermes"), (r"\d{20}|\d{12}|JJD\d{14,24}", "dhl"),
                           (r"\d{14}", "dpd"), (r"\d{11}|[A-Z]{2}\d{10,12}", "gls")):
        if re.fullmatch(muster, code):
            return dienst
    return None


def abfragen(carrier: str, code: str) -> dict | None:
    """Fragt den Paketdienst. None = Dienst wird nicht automatisch abgefragt."""
    if carrier == "dhl":
        from tracker_dhl import verfolgen
    elif carrier == "gls":
        from tracker_gls import verfolgen
    elif carrier == "hermes":
        from tracker_hermes import verfolgen
    else:
        return None
    return verfolgen(code)


def hinzufuegen(con, code: str, carrier: str | None, text: str) -> int:
    code = re.sub(r"[\s\-]", "", code).upper()
    if not re.fullmatch(r"[A-Z0-9]{8,30}", code):
        print("❌ Das sieht nicht nach einer Sendungsnummer aus.")
        return 2
    carrier = carrier or carrier_erkennen(code)
    if not carrier:
        print("❌ Paketdienst nicht erkannt. Bitte --carrier dhl|hermes|gls|dpd angeben.")
        return 2
    try:
        nr = con.execute("INSERT INTO packages (tracking_code, carrier, description, created_at, updated_at) "
                         "VALUES (?, ?, ?, ?, ?)", (code, carrier, text, jetzt(), jetzt())).lastrowid
    except sqlite3.IntegrityError:
        print(f"ℹ️ {code} ist schon eingetragen.")
        return 0
    con.commit()
    print(f"✅ #{nr} {code} ({carrier.upper()}) {text}".rstrip())
    if carrier == "dpd":
        print(f"   DPD wird nicht automatisch geprüft: {LINKS['dpd'].format(code)}")
    return 0


def pruefen(con, trocken: bool) -> int:
    meldungen, fehler = [], []
    for p in con.execute("SELECT * FROM packages WHERE delivered = 0 ORDER BY id").fetchall():
        try:
            daten = abfragen(p["carrier"], p["tracking_code"])
        except Exception as exc:  # ein Paket darf die anderen nicht aufhalten
            fehler.append(f"{p['tracking_code']}: {type(exc).__name__}: {exc}")
            continue
        if daten is None:
            continue
        neu = daten["status"]
        if not trocken:
            for zeit, satz in daten.get("events", []):
                con.execute("INSERT OR IGNORE INTO package_events (package_id, timestamp, status, description) "
                            "VALUES (?, ?, ?, ?)", (p["id"], zeit, status_aus_text(satz), satz))
        # "unknown" heißt nur: der Dienst sagt (noch) nichts. Das ist keine Änderung.
        if neu == "unknown" or neu == p["status"]:
            continue
        if not trocken:
            fertig = neu == "delivered"
            con.execute("UPDATE packages SET status=?, delivered=?, delivered_at=?, updated_at=? WHERE id=?",
                        (neu, int(fertig), jetzt() if fertig else None, jetzt(), p["id"]))
        name = p["description"] or p["tracking_code"]
        meldungen.append(f"{'✅' if neu == 'delivered' else '📦'} {name}: {NAMEN.get(neu, neu)}\n"
                         f"   {p['carrier'].upper()} · {daten.get('text') or ''}\n"
                         f"   {LINKS[p['carrier']].format(quote_plus(p['tracking_code']))}")
    if meldungen:
        print("\n\n".join(meldungen))
    if not trocken:
        con.commit()
    for f in fehler:
        print(f"Nicht abrufbar: {f}", file=sys.stderr)
    # Blind ist schlimmer als still: Fehler führen zu einer Fehlermeldung des Cronjobs.
    return 1 if fehler else 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Pakete verfolgen")
    sub = ap.add_subparsers(dest="befehl", required=True)
    a = sub.add_parser("add")
    a.add_argument("code")
    a.add_argument("--carrier", choices=sorted(LINKS))
    a.add_argument("--desc", default="")
    sub.add_parser("list")
    c = sub.add_parser("check")
    c.add_argument("--dry-run", action="store_true")
    r = sub.add_parser("remove")
    r.add_argument("nr", type=int)
    args = ap.parse_args()

    con = verbinden()
    if args.befehl == "add":
        return hinzufuegen(con, args.code, args.carrier, args.desc)
    if args.befehl == "check":
        return pruefen(con, args.dry_run)
    if args.befehl == "remove":
        con.execute("DELETE FROM package_events WHERE package_id=?", (args.nr,))
        n = con.execute("DELETE FROM packages WHERE id=?", (args.nr,)).rowcount
        con.commit()
        print(f"🗑 Paket #{args.nr} entfernt." if n else f"❌ Paket #{args.nr} gibt es nicht.")
        return 0 if n else 1
    offen = con.execute("SELECT * FROM packages WHERE delivered=0 ORDER BY id").fetchall()
    for p in offen:
        print(f"#{p['id']} {p['description'] or 'Paket'}: {NAMEN.get(p['status'], p['status'])} "
              f"({p['carrier'].upper()} {p['tracking_code']})")
    if not offen:
        print("Keine offenen Pakete.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
