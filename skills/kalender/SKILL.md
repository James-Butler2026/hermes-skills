---
name: kalender
description: "Use when the user mentions an appointment, birthday or reminder in German ('Zahnarzt am 15.3. um 14:30') or asks what is on: local SQLite calendar with reminders via cron."
version: 1.0.0
author: James-Butler2026
license: MIT
metadata:
  hermes:
    tags: [kalender, termine, erinnerung, geburtstag]
    related_skills: []
---

# Kalender

Lokaler Kalender mit Eingabe in normaler Sprache, Wiederholungen und Erinnerungen.
Nur Python-Standardbibliothek. `S` steht für `<skill-dir>/scripts/kalender.py`.

## Eintragen

```bash
python3 $S "Zahnarzt am 15.3. um 14:30, erinnere mich 1 Tag vorher"
python3 $S "Mama Geburtstag 24. Mai"
python3 $S "Müll rausbringen jeden Donnerstag um 19 Uhr"
python3 $S "Auto in die Werkstatt nächste Woche Montag um 8 Uhr"
```

- Versteht: heute, morgen, übermorgen, Wochentage, „in 3 Tagen/Wochen", `15.3.`, `15. März 2027`,
  täglich, wöchentlich, alle 2 Wochen, monatlich, jährlich.
- Datum ohne Jahr ist immer das nächste in der Zukunft. Geburtstage werden automatisch jährlich.
- Unsicher, ob richtig verstanden: erst `--dry-run`.
- Nenne dem Nutzer Datum mit Wochentag aus der Ausgabe, damit er Fehler gleich sieht.

## Anzeigen und löschen

`--today`, `--week`, `--month`, `--upcoming` (90 Tage), `--delete NR`

Zum Ändern den Termin löschen und neu eintragen.

## Erinnerungen

Ein einziger stündlicher Cronjob reicht für alle Termine. `cron/kalender-melden.sh` nach
`$HERMES_HOME/scripts/` kopieren, dann:

```bash
hermes cron create "0 * * * *" --name "Kalender" --script kalender-melden.sh --no-agent --deliver telegram
```

Gemeldet wird 1 Stunde vor jedem Termin, zusätzlich zum eigenen Vorlauf, und um 8 Uhr die
Übersicht für heute und morgen. Gibt es nichts, kommt keine Nachricht.
Ansehen ohne Folgen: `python3 <skill-dir>/scripts/kalender_melden.py --probe`

Für Termine keine einzelnen Cronjobs anlegen, sonst kommt alles doppelt.

## Einstellungen

`CALENDAR_DB` (sonst `$HERMES_HOME/data/calendar.db`), `CALENDAR_TZ` (Europe/Berlin),
`CALENDAR_MORNING_HOUR` (8).
