---
name: paket-tracking
description: "Use when the user sends a parcel tracking number or asks where a parcel is: DHL, Hermes and GLS status, notifies only on changes. DPD link only. German carriers."
version: 1.0.0
author: James-Butler2026
license: MIT
metadata:
  hermes:
    tags: [pakete, dhl, hermes, gls, dpd]
    related_skills: []
---

# Paketverfolgung

Sendungsnummern speichern, regelmäßig prüfen und nur bei Änderungen melden.
`S` steht für `<skill-dir>/scripts/paket.py`.

```bash
python3 $S add 00340000000000000001 --desc "Schuhe"
python3 $S list
python3 $S check --dry-run
python3 $S remove 3
```

Den Paketdienst erkennt das Skript am Nummernformat. 14 Ziffern gelten als DPD, manche
Hermes-Nummern sehen aber genauso aus: dann `--carrier hermes` angeben.

## Was automatisch geht

| Dienst | Abfrage | Hinweis |
|---|---|---|
| DHL | JSON von dhl.de | ohne Zusatzpakete |
| GLS | JSON von gls-group.eu | kennt nicht jede Nummer |
| Hermes | Seite im Browser, Text per OCR | braucht Playwright, Pillow, pytesseract, tesseract-ocr-deu |
| DPD | keine | wird gespeichert und verlinkt, die Seite sperrt automatische Abfragen |

Die Abfragen sind keine offiziellen Schnittstellen und können sich jederzeit ändern. Zwei bis
drei Prüfungen am Tag reichen.

## Meldung per Cron

`cron/paket-check.sh` nach `$HERMES_HOME/scripts/` kopieren, dann:

```bash
hermes cron create "0 10,16 * * *" --name "Pakete" --script paket-check.sh --no-agent --deliver telegram
```

Keine Änderung = keine Nachricht. Ist ein Dienst nicht erreichbar, schlägt der Job sichtbar fehl.

Beim Ändern der Statusregeln in `scripts/status.py` danach `python3 tests/test_status.py` laufen lassen.
„Wird voraussichtlich heute zugestellt" ist noch keine Zustellung.

Pfad: `PACKAGES_DB` (sonst `$HERMES_HOME/data/packages.db`).
