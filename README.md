![Hermes Skills](assets/banner.svg)

# Hermes Skills

Sechs deutschsprachige Skills für den [Hermes Agent](https://github.com/NousResearch/hermes-agent) von Nous Research.
Du schreibst in normaler Sprache, der Agent erledigt den Rest. Alle Daten bleiben in SQLite-Dateien auf deinem Rechner.

*Six German-language skills for Hermes Agent: expenses, receipts, calendar, parcels, news and classifieds.*

| Skill | Was er macht | Braucht |
|---|---|---|
| [**expense-tracker**](skills/expense-tracker/SKILL.md) | Ausgaben erfassen, Berichte, Budgets | nur Python |
| [**beleg-scanner**](skills/beleg-scanner/SKILL.md) | Kassenzettel lesen und nach Warengruppen buchen | tesseract oder RapidOCR |
| [**kalender**](skills/kalender/SKILL.md) | Termine, Geburtstage, Erinnerungen | nur Python |
| [**paket-tracking**](skills/paket-tracking/SKILL.md) | DHL, Hermes und GLS prüfen, nur Änderungen melden | nur Python, für Hermes auch Playwright und tesseract |
| [**heise-ticker**](skills/heise-ticker/SKILL.md) | tägliche News, Eilmeldungen zu deiner Software | nur Python |
| [**kleinanzeigen-watch**](skills/kleinanzeigen-watch/SKILL.md) | neue Anzeigen zu gespeicherten Suchen | requests, beautifulsoup4, lxml |

## Installieren

```bash
git clone https://github.com/James-Butler2026/hermes-skills.git
mkdir -p ~/.hermes/skills
cp -r hermes-skills/skills/kalender ~/.hermes/skills/
```

Danach eine neue Unterhaltung starten und zum Beispiel schreiben: „Trag ein: Zahnarzt am 15.3. um 14:30".

Hast du `HERMES_HOME` gesetzt, etwa in Docker, nimm diesen Ordner statt `~/.hermes`. Nötig ist Python 3.10 oder neuer.

## Regelmäßige Meldungen

Bei fünf der sechs Skills liegt ein Startskript im Ordner `cron/`. Zwei Schritte, hier für den Kalender:

```bash
mkdir -p ~/.hermes/scripts
cp hermes-skills/skills/kalender/cron/kalender-melden.sh ~/.hermes/scripts/
hermes cron create "0 * * * *" --name "Kalender" --script kalender-melden.sh --no-agent --deliver telegram
```

Die Skripte laufen ohne Sprachmodell und kosten deshalb keine Tokens. Gibt es nichts Neues, kommt keine Nachricht.
Statt `telegram` geht jeder andere Kanal, den du in Hermes eingerichtet hast. Die Befehle für die übrigen
Skills stehen in der jeweiligen `SKILL.md`.

## Gut zu wissen

- **Privates gehört nicht in die Skills.** Schlüssel und Chat-IDs stehen in deiner Hermes-Konfiguration,
  eigene Suchen und Listen in `~/.hermes/data/`.
- **Paketdienste, heise und Kleinanzeigen** werden über ihre öffentlichen Seiten abgefragt. Bitte sparsam abfragen
  und die Nutzungsbedingungen beachten. Ändert sich eine Seite, kann der Skill ausfallen.
- **Beleg-Scanner:** Texterkennung macht Fehler. Der Skill bucht nicht, wenn Posten und Summe nicht zusammenpassen,
  ein Blick auf den Beleg lohnt sich trotzdem.

Fehler gefunden? Schreib ein [Issue](https://github.com/James-Butler2026/hermes-skills/issues), aber bitte ohne
echte Sendungsnummern oder Beträge.

## Herkunft und Lizenz

Mehrere Skills stammen aus meinem älteren Repo [openclaw-skills](https://github.com/James-Butler2026/openclaw-skills)
und sind für Hermes überarbeitet. Hier geht es weiter. Lizenz: [MIT](LICENSE).
