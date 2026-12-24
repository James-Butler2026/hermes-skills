---
name: beleg-scanner
description: "Use when the user sends a photo or PDF of a German receipt (Kassenzettel, Tankbeleg) and wants it booked: local OCR, line items, categories."
version: 1.0.0
author: James-Butler2026
license: MIT
metadata:
  hermes:
    tags: [belege, ocr, kassenzettel, ausgaben]
    related_skills: [expense-tracker]
---

# Beleg-Scanner

Kassenzettel lokal lesen, Posten nach Warengruppen aufteilen und in dieselbe Datenbank buchen
wie `expense-tracker`. Das Bild verlässt den Rechner nicht.
`S` steht für `<skill-dir>/scripts/beleg_scan.py`.

## Ablauf

1. **Trockenlauf:** `python3 $S <bild>`. Postensumme mit der Zettelsumme vergleichen.
2. **Buchen:** `python3 $S <bild> --book`. Das Skript bucht nicht, wenn Posten und Summe nicht
   zusammenpassen oder das Datum fehlt.
3. **Kurz berichten:** Betrag, Händler, Datum, Summe je Warengruppe.

- Hat der Nutzer den Betrag schon genannt und er ist gebucht: `--attach NR` statt `--book`,
  sonst steht die Ausgabe doppelt drin.
- Der Beleg gilt vor dem mündlich genannten Betrag.
- Datum oder Händler nicht lesbar: `--datum JJJJ-MM-TT`, `--haendler "NAME"`. Das Datum beim
  Nutzer erfragen, nicht raten.
- Foto unlesbar (oft bei Tankbelegen): `--betrag 60.00 --haendler Aral --datum … --book`.
- Unplausible Beträge vor dem Buchen am Foto prüfen. OCR verliert gern ein Komma (`9.98` wird `998.00`),
  und Posten und Summe können dann trotzdem zusammenpassen.
- Quer fotografierte Belege vorher drehen.

## Warengruppen

Stichworte stehen in `config/unterkategorien.json`. Falsch einsortierte Artikel dort ergänzen.
Markennamen gehören in `_marken`: „Haribo Erdbeere" ist Süßware, kein Obst.

```sql
SELECT unterkategorie, ROUND(SUM(summe), 2) FROM receipt_items GROUP BY 1 ORDER BY 2 DESC;
```

## Voraussetzungen

- `pip install pillow pytesseract pymupdf` und tesseract mit deutscher Sprache
  (`apt install tesseract-ocr tesseract-ocr-deu`)
- Empfohlen: RapidOCR in einem eigenen venv (`pip install rapidocr onnxruntime`), dann
  `BELEG_OCR_PYTHON=/pfad/zum/venv/bin/python3` setzen. Es liest Thermopapier deutlich besser.

`--text datei.txt` parst schon erkannten Text, praktisch zum Testen ohne OCR.
Pfade: `EXPENSES_DB`, `BELEG_KATEGORIEN`.
