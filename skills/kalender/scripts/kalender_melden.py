#!/usr/bin/env python3
"""Stündliche Kalender-Meldung für Hermes-Cron (--no-agent).

Leere Ausgabe = nichts zu melden = keine Nachricht.

  * Erinnerung 1 Stunde vor jedem Termin mit Uhrzeit, zusätzlich zum eigenen Vorlauf.
    Der Zeitpunkt wird auf die volle Stunde abgerundet: lieber etwas früher als zu spät.
  * Morgens um 8 (CALENDAR_MORNING_HOUR) einmal die Übersicht für heute und morgen.
  * Geburtstage stehen nur in der Morgenübersicht.
  * Nichts kommt doppelt. Fällt ein Lauf aus, wird nachgeholt, solange der Termin
    noch bevorsteht.

    kalender_melden.py --probe   zeigt alles inkl. Morgenübersicht, merkt sich nichts
"""
from __future__ import annotations

import os
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from kalender import findet_statt, jetzt, termine, verbinden  # noqa: E402


def dauer(minuten: int) -> str:
    """95 -> '1 Stunde 35 Minuten'; ab einem Tag ohne Minuten."""
    tage, rest = divmod(minuten, 1440)
    stunden, minuten = divmod(rest, 60)
    teile = []
    if tage:
        teile.append("1 Tag" if tage == 1 else f"{tage} Tagen")
        minuten = 0
    if stunden:
        teile.append("1 Stunde" if stunden == 1 else f"{stunden} Stunden")
    if minuten or not teile:
        teile.append("1 Minute" if minuten == 1 else f"{minuten} Minuten")
    return " ".join(teile)


def neu(con, schluessel: str, probe: bool) -> bool:
    """True, wenn das noch nicht gemeldet wurde. Merkt es sich gleich."""
    if con.execute("SELECT 1 FROM gemeldet WHERE schluessel=?", (schluessel,)).fetchone():
        return False
    if not probe:
        con.execute("INSERT INTO gemeldet VALUES (?, ?)", (schluessel, jetzt().isoformat()))
    return True


def erinnerungen(con, now: datetime, probe: bool) -> list[str]:
    faellig = []
    for r in con.execute("SELECT * FROM events").fetchall():
        vorlaeufe = set()
        if r["time"] and r["category"] != "Geburtstag":
            vorlaeufe.add(60)
        if r["reminder_minutes"]:
            vorlaeufe.add(r["reminder_minutes"])
        if not vorlaeufe:
            continue
        try:
            start = date.fromisoformat(r["date"])
            uhr = datetime.strptime(r["time"] or "08:00", "%H:%M").time()
        except ValueError:
            continue
        for offset in range(max(vorlaeufe) // 1440 + 2):
            tag = now.date() + timedelta(days=offset)
            if not findet_statt(start, r["recurrence"], tag):
                continue
            beginn = datetime.combine(tag, uhr, tzinfo=now.tzinfo)
            if beginn <= now:
                continue
            slots = {(beginn - timedelta(minutes=v)).replace(minute=0) for v in vorlaeufe}
            # Liste statt any(): jeder fällige Zeitpunkt muss als erledigt gemerkt werden.
            if any([neu(con, f"{r['id']}|{beginn:%Y-%m-%d %H:%M}|{s:%Y-%m-%d %H}", probe)
                    for s in sorted(slots) if s <= now]):
                rest = round((beginn - now).total_seconds() / 60)
                wann = "" if tag == now.date() else f" am {tag:%d.%m.%Y}"
                wann += f" um {r['time']}" if r["time"] else " (ganztägig)"
                faellig.append((rest, f"⏰ In {dauer(rest)}: {r['title']}{wann}"))
    return [text for _, text in sorted(faellig)]


def morgenuebersicht(con, now: datetime) -> list[str]:
    zeilen = []
    for kopf, tag in ((f"📅 Heute, {now:%d.%m.%Y}:", now.date()),
                      ("📅 Morgen:", now.date() + timedelta(days=1))):
        liste = termine(con, tag, tag)
        if liste:
            zeilen.append(kopf)
            zeilen += [f"  {'🎂' if e['category'] == 'Geburtstag' else '•'} "
                       f"{e['time'] or 'ganztägig'}: {e['title']}" for e in liste]
    return zeilen


def main() -> int:
    probe = "--probe" in sys.argv
    con = verbinden()
    now = jetzt()
    zeilen = erinnerungen(con, now, probe)
    stunde = int(os.environ.get("CALENDAR_MORNING_HOUR", "8"))
    if probe or (now.hour == stunde and neu(con, f"morgen|{now:%Y-%m-%d}", probe)):
        zeilen += morgenuebersicht(con, now)
    con.commit()
    if zeilen:
        print("\n".join(zeilen))
    return 0


if __name__ == "__main__":
    sys.exit(main())
