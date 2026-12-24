---
name: kleinanzeigen-watch
description: "Use when the user wants to watch kleinanzeigen.de for new listings ('sag Bescheid, wenn ein Rennrad unter 300 € auftaucht'): saved searches with price and title filters."
version: 1.0.0
author: James-Butler2026
license: MIT
metadata:
  hermes:
    tags: [kleinanzeigen, watch, schnäppchen]
    related_skills: []
---

# Kleinanzeigen-Wächter

Prüft gespeicherte Suchen und meldet nur neue Anzeigen. Ohne Login.
`S` steht für `<skill-dir>/scripts/kleinanzeigen_watch.py`.

## Suche anlegen

`config.example.json` nach `$HERMES_HOME/data/kleinanzeigen-watch.json` kopieren und anpassen:

| Feld | Bedeutung |
|---|---|
| `name` | Überschrift der Meldung |
| `keywords` | Suchbegriffe wie auf der Webseite |
| `max_preis` | Obergrenze in Euro oder `null`; Anzeigen ohne Preis kommen trotzdem |
| `titel_muss` | regulärer Ausdruck, der im Titel vorkommen muss, oder `null` |
| `titel_nicht` | regulärer Ausdruck, der den Titel ausschließt, oder `null` |

Nach jeder neuen Suche einmal `python3 $S --seed`: merkt sich alles Aktuelle, sonst kommen
beim ersten Lauf alle alten Anzeigen auf einmal. Achtung: `--seed` gilt für alle Suchen.

Der Titelfilter ist das wichtigste Werkzeug gegen Zubehör und Defektes. Erst breit suchen,
dann nach den ersten Fehltreffern enger stellen.

## Per Cron

`pip install requests beautifulsoup4 lxml` in ein venv, `cron/kleinanzeigen.sh` nach
`$HERMES_HOME/scripts/` kopieren und dort `SKILL_PYTHON` auf das venv zeigen lassen. Dann:

```bash
hermes cron create "*/30 7-22 * * *" --name "Kleinanzeigen" --script kleinanzeigen.sh --no-agent --deliver telegram
```

Bitte nicht öfter als alle 15 bis 30 Minuten abfragen. Kann eine Suche nicht geladen werden,
schlägt der Job sichtbar fehl, statt still nichts zu melden.

Pfade: `KLEINANZEIGEN_CONFIG`, `KLEINANZEIGEN_DB`.
