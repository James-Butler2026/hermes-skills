#!/usr/bin/env python3
"""Kleinanzeigen-Wächter: prüft gespeicherte Suchen und meldet NUR neue Inserate.

Leere Ausgabe = nichts Neues = keine Nachricht (passt zu Hermes-Cron mit --no-agent).

    kleinanzeigen_watch.py            neue Anzeigen melden
    kleinanzeigen_watch.py --seed     alles Aktuelle still als gesehen merken

Die Suchen stehen in einer JSON-Datei, siehe config.example.json. Änderungen gelten
ab dem nächsten Lauf. Pfade: KLEINANZEIGEN_CONFIG, KLEINANZEIGEN_DB, sonst
$HERMES_HOME/data/.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import sys
import time
import urllib.parse
from datetime import datetime
from pathlib import Path

import requests
from bs4 import BeautifulSoup

DATEN = Path(os.environ.get("HERMES_HOME") or Path.home() / ".hermes") / "data"
KONFIG = os.environ.get("KLEINANZEIGEN_CONFIG") or str(DATEN / "kleinanzeigen-watch.json")
DB = os.environ.get("KLEINANZEIGEN_DB") or str(DATEN / "kleinanzeigen-seen.db")
BASIS = os.environ.get("KLEINANZEIGEN_BASIS", "https://www.kleinanzeigen.de")
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
KOPF = {"User-Agent": UA, "Accept-Language": "de-DE,de;q=0.9",
        "Accept": "text/html,application/xhtml+xml"}



def konfig_laden() -> list[dict]:
    if not os.path.exists(KONFIG):
        print(f"Keine Konfiguration: {KONFIG} (Vorlage: config.example.json)", file=sys.stderr)
        return []
    with open(KONFIG, encoding="utf-8") as fh:
        return json.load(fh).get("suchen", [])


def db_oeffnen() -> sqlite3.Connection:
    os.makedirs(os.path.dirname(os.path.abspath(DB)), exist_ok=True)
    conn = sqlite3.connect(DB)
    conn.execute("""CREATE TABLE IF NOT EXISTS seen(
        adid TEXT PRIMARY KEY, titel TEXT, preis TEXT, ort TEXT,
        url TEXT, gesehen_am TEXT)""")
    conn.commit()
    return conn


def suche_url(keywords: str) -> str:
    """Die Sortierung 'neuste' ist Pflicht — sonst stehen neue Anzeigen nicht oben."""
    slug = re.sub(r"[^a-z0-9]+", "-", keywords.lower()).strip("-")
    return f"{BASIS}/s-sortierung:neuste/{slug}/k0"


def hole(url: str, versuche: int = 3) -> str:
    letzter = ""
    for n in range(1, versuche + 1):
        try:
            antwort = requests.get(url, headers=KOPF, timeout=25)
            if antwort.status_code == 200 and len(antwort.text) > 20_000:
                return antwort.text
            letzter = f"HTTP {antwort.status_code}, {len(antwort.text)} Bytes"
        except requests.RequestException as fehler:
            letzter = f"{type(fehler).__name__}: {fehler}"
        if n < versuche:
            time.sleep(3 * n)
    raise RuntimeError(f"Suche nicht abrufbar ({letzter}) — {url}")


def karten_lesen(html: str) -> list[dict]:
    soup = BeautifulSoup(html, "lxml")
    treffer = []
    for karte in soup.select("article[data-adid]"):
        adid = (karte.get("data-adid") or "").strip()
        href = (karte.get("data-href") or "").strip()
        if not adid or not href:
            continue
        text = re.sub(r"\s+", " ", karte.get_text(" ", strip=True))

        # Titel bevorzugt aus dem eingebetteten JSON-LD, sonst aus dem Kartentext
        titel, beschreibung = "", ""
        skript = karte.find("script", type="application/ld+json")
        if skript and skript.string:
            try:
                daten = json.loads(skript.string)
                titel = (daten.get("title") or "").strip()
                beschreibung = (daten.get("description") or "").strip()
            except json.JSONDecodeError:
                pass
        if not titel:
            h2 = karte.select_one("h2")
            titel = h2.get_text(" ", strip=True) if h2 else text[:80]

        preise = re.findall(r"\d{1,5}(?:[.,]\d{1,2})?\s*€(?:\s*VB)?", text)
        preis = preise[-1].strip() if preise else ""
        if "VB Gesuch" in text or re.search(r"\bGesuch\b", text):
            preis = (preis + " GESUCH").strip()

        # Ortszeile: "<PLZ> <Ort> <Datum>, <Zeit>" steht vor dem Titel
        ort = ""
        treffer_ort = re.search(r"(\d{5}\s+[A-ZÄÖÜ][^\d]{2,40}?)\s+(Heute|Gestern|\d{2}\.\d{2}\.)", text)
        if treffer_ort:
            ort = treffer_ort.group(1).strip()
        zeit = ""
        treffer_zeit = re.search(r"((?:Heute|Gestern),\s*\d{2}:\d{2}|\d{2}\.\d{2}\.\d{2},\s*\d{2}:\d{2})", text)
        if treffer_zeit:
            zeit = treffer_zeit.group(1)

        treffer.append({"adid": adid, "url": BASIS + href, "titel": titel,
                        "preis": preis, "ort": ort, "zeit": zeit,
                        "beschreibung": beschreibung, "rohtext": text})
    return treffer


def preis_wert(preis: str) -> float | None:
    treffer = re.search(r"(\d{1,5})(?:[.,](\d{1,2}))?", preis or "")
    if not treffer:
        return None
    euro = int(treffer.group(1))
    cent = int(treffer.group(2)) if treffer.group(2) else 0
    return euro + cent / 100


def passt(anzeige: dict, suche: dict) -> bool:
    titel = anzeige["titel"]
    if suche.get("titel_muss") and not re.search(suche["titel_muss"], titel):
        return False
    if suche.get("titel_nicht") and re.search(suche["titel_nicht"], titel):
        return False
    if "GESUCH" in (anzeige["preis"] or ""):
        return False          # Suchgesuche sind keine Angebote
    grenze = suche.get("max_preis")
    if grenze:
        wert = preis_wert(anzeige["preis"])
        if wert is not None and wert > float(grenze):
            return False
    return True


def main() -> int:
    if "-h" in sys.argv or "--help" in sys.argv:
        print(__doc__)
        return 0
    seed = "--seed" in sys.argv
    conn = db_oeffnen()
    suchen = konfig_laden()
    if not suchen:
        print("Keine Suchen konfiguriert.", file=sys.stderr)
        return 1

    neue_je_suche: dict[str, list[dict]] = {}
    gesehen = 0
    fehlgeschlagen: list[str] = []
    for suche in suchen:
        url = suche_url(suche["keywords"])
        try:
            html = hole(url)
        except RuntimeError as fehler:
            print(f"FEHLER {suche['name']}: {fehler}", file=sys.stderr)
            fehlgeschlagen.append(suche["name"])
            continue
        anzeigen = [a for a in karten_lesen(html) if passt(a, suche)]
        gesehen += len(anzeigen)
        neu = []
        for anzeige in anzeigen:
            bekannt = conn.execute("SELECT 1 FROM seen WHERE adid=?", (anzeige["adid"],)).fetchone()
            if bekannt:
                continue
            conn.execute("INSERT OR IGNORE INTO seen(adid,titel,preis,ort,url,gesehen_am)"
                         " VALUES(?,?,?,?,?,?)",
                         (anzeige["adid"], anzeige["titel"], anzeige["preis"],
                          anzeige["ort"], anzeige["url"],
                          datetime.now().isoformat(timespec="seconds")))
            if not seed:
                neu.append(anzeige)
        conn.commit()
        neue_je_suche[suche["name"]] = neu

    if seed:
        print(f"Seed: {gesehen} Anzeigen geprüft, alle als gesehen markiert (keine Meldung).")
        return 1 if fehlgeschlagen else 0

    bloecke = []
    for name, liste in neue_je_suche.items():
        if not liste:
            continue
        kopf = f"🛒 {len(liste)} neu — {name}" if len(liste) > 1 else f"🛒 Neu — {name}"
        zeilen = [kopf]
        for a in liste[:10]:
            preis = a["preis"] or "Preis n. a."
            zeilen.append(f"• {preis} — {a['titel']}")
            zusatz = " · ".join(x for x in (a["ort"], a["zeit"]) if x)
            if zusatz:
                zeilen.append(f"   {zusatz}")
            zeilen.append(f"   {a['url']}")
        if len(liste) > 10:
            zeilen.append(f"… und {len(liste) - 10} weitere")
        bloecke.append("\n".join(zeilen))

    if bloecke:
        print("\n\n".join(bloecke))

    # Blind ist schlimmer als still: wenn eine Suche nicht abrufbar war, laut scheitern.
    if fehlgeschlagen:
        print(f"WARNUNG: {len(fehlgeschlagen)} Suche(n) nicht abrufbar: "
              f"{', '.join(fehlgeschlagen)} — der Waechter ist fuer diese Suche blind.",
              file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
