---
name: heise-ticker
description: "Use when the user wants a daily heise.de news digest or instant alerts for critical vulnerabilities in software they run. RSS only, German."
version: 1.0.0
author: James-Butler2026
license: MIT
metadata:
  hermes:
    tags: [news, heise, security, rss]
    related_skills: []
---

# heise-Ticker

Tägliche Auswahl aus den RSS-Feeds von heise online, sortiert nach dem, was dich betrifft.
heise+ und Werbung werden aussortiert. Nur Python-Standardbibliothek.
`S` steht für `<skill-dir>/scripts/heise_ticker.py`.

## Einrichten

`config.example.json` nach `$HERMES_HOME/data/heise-ticker.json` kopieren und anpassen:

- `stack`: Begriff im Artikel → Anzeigename. Sicherheitsmeldungen dazu stehen ganz oben unter „Betrifft dich".
- `eil_stack`: nur eindeutige Namen von Diensten, die wirklich laufen. Daraus entstehen Eilmeldungen.
- `themen`: Etiketten unter jedem Artikel.
- `stunde`: nur in dieser Stunde wird gesendet, `null` schaltet die Sperre ab.

Diese Datei verrät, welche Software du betreibst. Nicht veröffentlichen.

## Per Cron

`cron/heise-ticker.sh` und `cron/heise-eil.sh` nach `$HERMES_HOME/scripts/` kopieren, dann:

```bash
hermes cron create "0 12 * * *" --name "heise Ticker" --script heise-ticker.sh --no-agent --timezone Europe/Berlin --deliver telegram
hermes cron create "0 7-22 * * *" --name "heise Eil" --script heise-eil.sh --no-agent --timezone Europe/Berlin --deliver telegram
```

Eine Eilmeldung braucht drei Dinge: Sicherheitsthema, Treffer in `eil_stack` und ein Signal wie
„aktiv ausgenutzt", „Zero-Day" oder CVSS ab 9. Jede kommt nur einmal.

## Testen

```bash
HEISE_TEST=1 HEISE_DB=/tmp/h.db python3 $S
HEISE_DB=/tmp/h.db python3 $S --eil
```

Fehlt ein erwarteter Artikel: Er ist schon gemeldet, liegt hinter heise+, ist älter als 26 Stunden
oder die Gruppe war voll.
