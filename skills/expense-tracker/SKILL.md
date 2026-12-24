---
name: expense-tracker
description: "Use when the user names an expense ('12,50 € bei Rewe') or asks what they spent: track expenses in SQLite, budgets, weekly/monthly/yearly reports. German."
version: 1.0.0
author: James-Butler2026
license: MIT
metadata:
  hermes:
    tags: [ausgaben, budget, finanzen, sqlite]
    related_skills: [beleg-scanner]
---

# Ausgaben-Tracker

Ausgaben in normaler Sprache erfassen und auswerten. Eine Datei, nur Python-Standardbibliothek.
`S` steht für `<skill-dir>/scripts/expense_tracker.py`.

## Erfassen

```bash
python3 $S "12,50 € bei Rewe"
python3 $S "1.250,00 € Miete" --category Sonstiges
python3 $S "60 € Aral" --date 2026-01-15
```

Betrag, Kategorie und Händler erkennt das Skript selbst. Es gibt die gespeicherte Zeile mit
Nummer aus. Nenne dem Nutzer genau diese Werte (Nummer, Betrag, Kategorie), nichts aus dem Kopf.

- Nur Kategorien aus `config/categories.json` verwenden, keine neuen erfinden. Im Zweifel `Sonstiges`.
- Fehlt der Zusammenhang („nochmal 12 €"), kurz nach Händler oder Zweck fragen.
- Falsch erfasst: `--edit NR` mit `--amount`, `--category`, `--store`, `--description`, `--date`.
- `--delete NR` nur, wenn der Nutzer das Löschen ausdrücklich will.

## Auswerten

| Frage | Schalter |
|---|---|
| Diese Woche, letzte Woche | `--weekly`, `--last-week` |
| Monat bis heute, ganzer Monat mit Budget | `--month-to-date`, `--monthly` |
| Monat abschließen und speichern | `--full-month` |
| Jahr, alles, gespart | `--year`, `--total`, `--savings` |
| Händler, Trends, Vergleich | `--stores-month`, `--trends`, `--compare --months-back 2` |
| Budgets und Warnung | `--goals`, `--budget-warnings`, `--tips` |
| Letzte Einträge mit Nummer | `--list --limit 20` |
| CSV, Sicherung | `--export`, `--backup` |

## Einkommen, Fixkosten, Budgets

```bash
python3 $S --add-income Gehalt 2000
python3 $S --add-fixed Strom 80 --from 2026-06 --until 2027-05-31
python3 $S --set-budget Shopping 100
```

Einkommen gilt immer mit dem heutigen Stand, auch für vergangene Monate.
Die Kategorie `Geldanlage` zählt in Berichten nicht als Ausgabe.

## Wochenbericht per Cron

`cron/ausgaben-woche.sh` nach `$HERMES_HOME/scripts/` kopieren, dann:

```bash
hermes cron create "0 20 * * 0" --name "Ausgaben Woche" --script ausgaben-woche.sh --no-agent --deliver telegram
```

## Pfade

`EXPENSES_DB` (sonst `$HERMES_HOME/data/expenses.db`), `EXPENSES_CONFIG_DIR`, `EXPENSES_EXPORT_DIR`.
