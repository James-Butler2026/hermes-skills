#!/usr/bin/env python3
"""Kalender: Termine in normaler Sprache eintragen, anzeigen, löschen.

    kalender.py "Zahnarzt am 15.3. um 14:30, erinnere mich 1 Tag vorher"
    kalender.py "Mama Geburtstag 24. Mai"
    kalender.py "Müll rausbringen jeden Donnerstag um 19 Uhr"
    kalender.py --today | --week | --month | --upcoming
    kalender.py --delete NR

Termine liegen in SQLite: CALENDAR_DB, sonst $HERMES_HOME/data/calendar.db.
Zeitzone: CALENDAR_TZ, sonst Europe/Berlin. Nur Standardbibliothek.
"""
from __future__ import annotations

import argparse
import calendar
import os
import re
import sqlite3
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

HOME = Path(os.environ.get("HERMES_HOME") or Path.home() / ".hermes")
DB_PATH = Path(os.environ.get("CALENDAR_DB") or HOME / "data" / "calendar.db")

MONATE = {"januar": 1, "februar": 2, "märz": 3, "april": 4, "mai": 5, "juni": 6, "juli": 7,
          "august": 8, "september": 9, "oktober": 10, "november": 11, "dezember": 12}
TAGE = {"montag": 0, "dienstag": 1, "mittwoch": 2, "donnerstag": 3, "freitag": 4,
        "samstag": 5, "sonntag": 6}
KURZ = ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"]
WIEDERHOLUNG = {"daily": "täglich", "weekly": "wöchentlich", "biweekly": "alle 2 Wochen",
                "monthly": "monatlich", "yearly": "jährlich"}


def zeitzone() -> ZoneInfo:
    return ZoneInfo(os.environ.get("CALENDAR_TZ", "Europe/Berlin"))


def jetzt() -> datetime:
    return datetime.now(zeitzone())


# --- Datenbank ---------------------------------------------------------------
def verbinden() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    con.executescript("""
        CREATE TABLE IF NOT EXISTS events (
            id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL, date TEXT NOT NULL,
            time TEXT, description TEXT, category TEXT DEFAULT 'Termin',
            recurrence TEXT DEFAULT 'none', reminder_minutes INTEGER,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP);
        CREATE INDEX IF NOT EXISTS idx_events_date ON events(date);
        CREATE TABLE IF NOT EXISTS gemeldet (schluessel TEXT PRIMARY KEY, zeit TEXT);
    """)
    return con


def findet_statt(start: date, wiederholung: str | None, tag: date) -> bool:
    """Fällt ein Termin mit Startdatum `start` auf `tag`?"""
    letzter = calendar.monthrange(tag.year, tag.month)[1]
    if wiederholung == "yearly":
        # Das Jahr zählt nicht: ein Geburtstag darf mit Geburtsjahr eingetragen sein.
        # 29.2. wird in Nicht-Schaltjahren am 28.2. gemeldet.
        return tag.month == start.month and tag.day == min(start.day, letzter)
    if tag < start:
        return False
    if wiederholung == "daily":
        return True
    if wiederholung == "weekly":
        return (tag - start).days % 7 == 0
    if wiederholung == "biweekly":
        return (tag - start).days % 14 == 0
    if wiederholung == "monthly":
        return tag.day == min(start.day, letzter)
    return tag == start


def termine(con: sqlite3.Connection, von: date, bis: date) -> list[dict]:
    """Alle Termine im Zeitraum, wiederkehrende an jedem Tag, an dem sie stattfinden."""
    treffer = []
    for r in con.execute("SELECT * FROM events"):
        try:
            start = date.fromisoformat(r["date"])
        except ValueError:
            continue
        tag = von
        while tag <= bis:
            if findet_statt(start, r["recurrence"], tag):
                treffer.append({**dict(r), "date": tag.isoformat()})
            tag += timedelta(days=1)
    return sorted(treffer, key=lambda e: (e["date"], e["time"] or ""))


# --- Sprache -----------------------------------------------------------------
class Satz:
    """Nimmt erkannte Teile aus dem Satz heraus; übrig bleibt der Titel."""

    def __init__(self, text: str):
        self.text = text

    def nimm(self, muster: str) -> re.Match | None:
        m = re.search(muster, self.text, re.I)
        if m:
            self.text = self.text[:m.start()] + " " + self.text[m.end():]
        return m


def _naechstes(tag: int, monat: int, heute: date) -> date | None:
    """Datum ohne Jahr: heute oder das nächste Mal in der Zukunft."""
    for jahr in range(heute.year, heute.year + 9):
        try:
            d = date(jahr, monat, tag)
        except ValueError:
            continue
        if d >= heute:
            return d
    return None


def _datum(s: Satz, heute: date) -> date | None:
    namen, tage = "|".join(MONATE), "|".join(TAGE)
    m = s.nimm(r"(?:\bam\s+)?(?<![\d:])(\d{4})-(\d{2})-(\d{2})(?!\d)")
    if m:
        return date(int(m[1]), int(m[2]), int(m[3]))
    m = s.nimm(r"(?:\bam\s+)?(?<![\d:.])(\d{1,2})\.\s?(\d{1,2})\.?(?:\s?(\d{4}|\d{2}))?(?![\d:])(?!\s*uhr)")
    if m and 1 <= int(m[2]) <= 12:
        if m[3]:
            return date(int(m[3]) if len(m[3]) == 4 else 2000 + int(m[3]), int(m[2]), int(m[1]))
        return _naechstes(int(m[1]), int(m[2]), heute)
    m = s.nimm(rf"(?:\bam\s+)?(?<!\d)(\d{{1,2}})\.?\s*({namen})\b(?:\s+(\d{{4}}))?")
    if m:
        if m[3]:
            return date(int(m[3]), MONATE[m[2].lower()], int(m[1]))
        return _naechstes(int(m[1]), MONATE[m[2].lower()], heute)
    if s.nimm(r"\bübermorgen\b"):
        return heute + timedelta(days=2)
    if s.nimm(r"\bmorgen\b"):
        return heute + timedelta(days=1)
    if s.nimm(r"\bheute\b"):
        return heute
    m = s.nimm(r"\bin\s+(\d+)\s+(tag|woche)\w*")
    if m:
        return heute + timedelta(days=int(m[1]) * (7 if m[2].lower() == "woche" else 1))
    m = s.nimm(rf"\bnächste\s+woche\s+(?:am\s+)?({tage})\b")
    if m:
        montag = heute - timedelta(days=heute.weekday()) + timedelta(days=7)
        return montag + timedelta(days=TAGE[m[1].lower()])
    m = s.nimm(rf"\b(?:am\s+|nächste[nr]?\s+)?({tage})\b")
    if m:
        return heute + timedelta(days=(TAGE[m[1].lower()] - heute.weekday()) % 7 or 7)
    return None


def _zeit(s: Satz) -> str | None:
    for muster in (r"(?:\b(?:um|ab)\s+)?(?<!\d)(\d{1,2})[:.](\d{2})\s*uhr\b",
                   r"(?:\b(?:um|ab)\s+)?(?<!\d)(\d{1,2})\s*uhr(?:\s+(\d{2})\b)?",
                   r"(?:\b(?:um|ab)\s+)?(?<!\d)(\d{1,2}):(\d{2})(?!\d)",
                   r"\b(?:um|ab)\s+(\d{1,2})()(?![\d.,:])"):
        m = s.nimm(muster)
        if m and int(m[1]) < 24 and int(m[2] or 0) < 60:
            return f"{int(m[1]):02d}:{int(m[2] or 0):02d}"
    return None


def verstehen(text: str, heute: date) -> dict:
    """Zerlegt einen Satz in Titel, Datum, Zeit, Wiederholung und Erinnerung."""
    s = Satz(text)
    e = {"time": None, "category": "Termin", "recurrence": "none", "reminder_minutes": None}

    m = s.nimm(r"[,;]?\s*(?:und\s+)?(?:bitte\s+)?(?:erinnere?\s+(?:mich\s+)?(?:daran\s+)?|erinnerung\s+)"
               r"(\d+|eine?n?)\s*(minute|min|stunde|std|tag|woche)\w*(?:\s+(?:vorher|davor))?(?:\s+daran)?")
    if m:
        n = int(m[1]) if m[1].isdigit() else 1
        einheit = m[2].lower()
        e["reminder_minutes"] = n * (1 if einheit.startswith("min") else 60 if einheit[:2] == "st"
                                     else 1440 if einheit == "tag" else 10080)

    woche = "|".join(TAGE)
    if s.nimm(r"\b(jedes jahr|jährlich)\b"):
        e["recurrence"] = "yearly"
    elif s.nimm(r"\b(jeden monat|monatlich)\b"):
        e["recurrence"] = "monthly"
    elif s.nimm(r"\b(alle (?:2|zwei) wochen|zweiwöchentlich)\b"):
        e["recurrence"] = "biweekly"
    elif s.nimm(r"\b(jede woche|wöchentlich)\b") or s.nimm(rf"\bjeden\s+(?=(?:{woche})\b)"):
        e["recurrence"] = "weekly"
    elif s.nimm(r"\b(jeden tag|täglich)\b"):
        e["recurrence"] = "daily"

    d = _datum(s, heute)
    if d is None and e["recurrence"] == "daily":
        d = heute
    e["date"] = d.isoformat() if d else None
    e["time"] = _zeit(s)

    if re.search(r"geburtstag", s.text, re.I):
        e["category"] = "Geburtstag"
        if e["recurrence"] == "none":
            e["recurrence"] = "yearly"
    titel = re.sub(r"\s+", " ", s.text).strip(" ,;.-")
    titel = re.sub(r"\s+(am|um|ab|in)$", "", titel, flags=re.I).strip(" ,;.-")
    e["title"] = titel or "Termin"
    return e


# --- Ausgabe -----------------------------------------------------------------
def zeile(e: dict) -> str:
    d = date.fromisoformat(e["date"])
    icon = {"Geburtstag": "🎂", "Erinnerung": "⏰"}.get(e["category"], "📅")
    t = f"#{e['id']} {icon} {KURZ[d.weekday()]} {d:%d.%m.%Y} {e['time'] or 'ganztägig'}: {e['title']}"
    if e["recurrence"] in WIEDERHOLUNG:
        t += f" [{WIEDERHOLUNG[e['recurrence']]}]"
    m = e["reminder_minutes"]
    if m:
        t += f" (Erinnerung {f'{m // 1440} Tage' if m % 1440 == 0 else f'{m // 60} Std.' if m % 60 == 0 else f'{m} Min.'} vorher)"
    return t.replace("1 Tage ", "1 Tag ") if m == 1440 else t


def main() -> int:
    ap = argparse.ArgumentParser(description="Termine eintragen und anzeigen")
    ap.add_argument("text", nargs="?", help="Termin in normaler Sprache")
    ap.add_argument("--today", action="store_true", help="heute")
    ap.add_argument("--week", action="store_true", help="diese Woche (Mo bis So)")
    ap.add_argument("--month", action="store_true", help="dieser Monat")
    ap.add_argument("--upcoming", action="store_true", help="die nächsten 90 Tage")
    ap.add_argument("--delete", type=int, metavar="NR", help="Termin löschen")
    ap.add_argument("--dry-run", action="store_true", help="nur zeigen, was erkannt wurde")
    a = ap.parse_args()
    heute = jetzt().date()

    if a.text:
        try:
            e = verstehen(a.text, heute)
        except ValueError:
            e = {"date": None}
        if not e["date"]:
            print("❌ Kein gültiges Datum erkannt.")
            return 1
        if a.dry_run:
            print("Trockenlauf:", zeile({**e, "id": 0}))
            return 0
        con = verbinden()
        nr = con.execute("INSERT INTO events (title, date, time, category, recurrence, reminder_minutes) "
                         "VALUES (:title, :date, :time, :category, :recurrence, :reminder_minutes)", e).lastrowid
        con.commit()
        print("✅ Gespeichert:", zeile(dict(con.execute("SELECT * FROM events WHERE id=?", (nr,)).fetchone())))
        return 0

    con = verbinden()
    if a.delete is not None:
        r = con.execute("SELECT * FROM events WHERE id=?", (a.delete,)).fetchone()
        if not r:
            print(f"❌ Termin #{a.delete} gibt es nicht.")
            return 1
        con.execute("DELETE FROM events WHERE id=?", (a.delete,))
        con.commit()
        print("🗑 Gelöscht:", zeile(dict(r)))
        return 0

    montag = heute - timedelta(days=heute.weekday())
    if a.today:
        kopf, von, bis = "Heute", heute, heute
    elif a.week:
        kopf, von, bis = "Diese Woche", montag, montag + timedelta(days=6)
    elif a.month:
        kopf, von = "Dieser Monat", heute.replace(day=1)
        bis = heute.replace(day=calendar.monthrange(heute.year, heute.month)[1])
    elif a.upcoming:
        kopf, von, bis = "Die nächsten 90 Tage", heute, heute + timedelta(days=90)
    else:
        ap.print_help()
        return 0
    liste = termine(con, von, bis)
    print(f"**{kopf}**")
    print("\n".join(zeile(e) for e in liste) if liste else "Keine Termine.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
