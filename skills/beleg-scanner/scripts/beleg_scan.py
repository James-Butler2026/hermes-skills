#!/usr/bin/env python3
"""Kassenzettel lesen und als Ausgabe buchen.

    beleg_scan.py <bild-oder-pdf>             Trockenlauf: nur lesen und anzeigen
    beleg_scan.py <bild> --json               maschinenlesbar
    beleg_scan.py <bild> --book               Ausgabe und Posten schreiben
    beleg_scan.py <bild> --attach ID          Posten an eine vorhandene Ausgabe hängen
    beleg_scan.py --text datei.txt            schon erkannten Text parsen (ohne OCR)

OCR läuft lokal: RapidOCR, falls BELEG_OCR_PYTHON auf ein passendes venv zeigt,
sonst tesseract (deu). Es gewinnt der Durchlauf, dessen Postensumme zur
aufgedruckten Summe passt.

Datenbank: EXPENSES_DB, sonst $HERMES_HOME/data/expenses.db (dieselbe wie beim
Skill expense-tracker).
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
import os
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from datetime import datetime, date
from pathlib import Path

# Ein geerbter PYTHONPATH kann auf Pakete einer anderen Python-Version zeigen. Dann
# scheitern C-Erweiterungen wie PIL ("cannot import name '_imaging'"). Solche Pfade raus.
_mine = f"python3.{sys.version_info.minor}"
sys.path[:] = [p for p in sys.path if not re.search(r"python3\.\d+", p) or _mine in p]


HOME = Path(os.environ.get("HERMES_HOME") or Path.home() / ".hermes")
DB = Path(os.environ.get("EXPENSES_DB") or HOME / "data" / "expenses.db")
UNTERKAT = Path(os.environ.get("BELEG_KATEGORIEN")
                or Path(__file__).resolve().parent.parent / "config" / "unterkategorien.json")

# Zeilen, die nie ein Artikel sind
# Kopf-, Summen- und Zahlungsteil-Zeilen sind keine Ware.
STOPP = re.compile(
    r"^(summe|visa|bar|ec[- ]?karte|gegeben|rückgeld|rueckgeld|zwischensumme|"
    r"netto|brutto|mwst|ust|steuer|posten|kundenbeleg|kundenbon|k-u-n-d|terminal|ta-nr|"
    r"karte|kartenzahlung|kartendaten|karten-nr|kartennr|pan|beleg|beles|beies|bon|b0n|"
    r"datum|zeit|uhrzeit|filiale|kasse|bediener|bon-?nr|rechnung|trace|folge|"
    r"vielen dank|auf wiedersehen|öffnungszeit|oeffnungszeit|gutschrift|"
    r"eur|betrag|betras|zahlbetrag|endbetrag|endsumme|kontaktlos|"
    r"trinkgeld|ec-cash|maestro|girocard|debit|mastercard)",
    re.I,
)

# Ab hier beginnt der Zahlungsteil — danach wird kein Artikel mehr gesammelt.
ZAHLUNGSTEIL = re.compile(
    r"^(kartenzahlung|visa|debit|kreditkarte|girocard|ec[- ]?karte|bar|barzahlung|"
    r"betrag|betras|zahlbetrag|summe|endsumme|gesamt|einkaufswert|zu zahlen|"
    r"gegeben|rückgeld|rueckgeld|artikel)\b",
    re.I,
)

# Zeile, die ausschließlich aus einem Geldbetrag besteht (Dopplungen im Zahlungsteil)
NUR_BETRAG = re.compile(r"^\s*\d{1,4}[.,]\d{2}\s*€?\s*\*?[AB]?\s*$")

ZAHL = re.compile(r"\d{1,4}[.,]\d{2}")


@dataclass
class Posten:
    name: str
    summe: float
    menge: float | None = None
    einzelpreis: float | None = None
    mwst: str | None = None
    unterkategorie: str = "Sonstiges"


@dataclass
class Beleg:
    haendler: str = ""
    ort: str = ""
    datum: date | None = None
    uhrzeit: str = ""
    summe_ocr: float | None = None
    zahlart: str = ""
    posten: list[Posten] = field(default_factory=list)
    warnungen: list[str] = field(default_factory=list)
    quelle: str = ""
    summe_aus_zettel: bool = False   # SUMME-Zeile wirklich gelesen (nicht aus Posten gerechnet)


def euro(s: str) -> float:
    return float(s.replace(".", "").replace(",", "."))


def bild_laden(pfad: Path) -> "Image.Image":
    from PIL import Image

    if pfad.suffix.lower() == ".pdf":
        import pymupdf

        doc = pymupdf.open(pfad)
        seite = doc[0]
        pix = seite.get_pixmap(dpi=300, alpha=False)
        return Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
    return Image.open(pfad)


def vorbereiten(bild: "Image.Image") -> "Image.Image":
    from PIL import Image, ImageOps

    im = ImageOps.exif_transpose(bild).convert("L")
    if im.size[1] < 1600:  # kleine Fotos hochskalieren, sonst leidet die Ziffernerkennung
        faktor = 1600 / im.size[1]
        im = im.resize((int(im.size[0] * faktor), int(im.size[1] * faktor)), Image.LANCZOS)
    return ImageOps.autocontrast(im, cutoff=1)


OCR_PY = os.environ.get("BELEG_OCR_PYTHON", "")
OCR_HELPER = str(Path(__file__).resolve().parent / "ocr_rapid.py")


def rapid_ocr(im: Image.Image, modus: str = "cluster") -> str | None:
    """RapidOCR im isolierten venv. Gibt None zurück, wenn es nicht verfügbar ist.

    RapidOCR liest Kassenzettel deutlich zuverlässiger als tesseract (Beträge, PFAND-
    Zeilen, Gewichtsangaben). Es läuft bewusst als subprocess im eigenen venv, damit die
    Hauptumgebung kein torch/onnxruntime braucht.
    """
    if not (OCR_PY and os.path.exists(OCR_PY) and os.path.exists(OCR_HELPER)):
        return None
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as fh:
            tmp = fh.name
        im.save(tmp, format="PNG")
        out = subprocess.run([OCR_PY, OCR_HELPER, tmp, f"--modus={modus}"],
                             capture_output=True,
                             text=True, timeout=180)
        if out.returncode != 0 or not out.stdout.strip():
            return None
        daten = json.loads(out.stdout)
        return daten.get("text") if daten.get("ok") else None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    finally:
        if tmp and os.path.exists(tmp):
            try:
                os.unlink(tmp)
            except OSError:
                pass


def ocr(im: "Image.Image", psm: int = 4) -> str:
    import pytesseract

    return pytesseract.image_to_string(im, lang="deu", config=f"--oem 3 --psm {psm}")


def ocr_kandidaten(bild: Image.Image, nur_rapid: bool = False) -> list[tuple[str, str]]:
    """Alle OCR-Durchläufe (ganzes Bild + Streifen) mit Namen."""
    gross = vorbereiten(bild)
    kandidaten = []
    for modus in ("cluster", "sequenz"):
        rapid = rapid_ocr(gross, modus)
        if rapid:
            kandidaten.append((f"rapidocr-{modus}", rapid))
    if nur_rapid:
        return kandidaten
    kandidaten += [("ganz psm4", ocr(gross)), ("ganz psm6", ocr(gross, psm=6))]
    h = gross.size[1]
    if h > 1400:
        for anzahl in (2, 3):
            stueck = h // anzahl
            ueber = int(h * 0.05)
            teile = []
            for i in range(anzahl):
                oben = max(0, i * stueck - ueber)
                unten = min(h, (i + 1) * stueck + ueber)
                teile.append(ocr(gross.crop((0, oben, gross.size[0], unten)), psm=6))
            gesehen: list[str] = []
            for zeile in "\n".join(teile).splitlines():
                if not zeile.strip():
                    continue
                if gesehen and zeile.strip() == gesehen[-1]:
                    continue
                gesehen.append(zeile.strip())
            kandidaten.append((f"{anzahl} Streifen", "\n".join(gesehen)))
    return kandidaten


def lese_beleg(bild: Image.Image, regeln: dict, quelle: str = "") -> "Beleg":
    """Alle OCR-Durchläufe parsen und den nehmen, der zur Zettelsumme passt.

    „Meiste Zeilen mit Betrag" ist kein Qualitätsmaß: ein Streifen-Durchlauf mit
    Buchstabensalat liefert mehr Zeilen als der saubere Ganzseiten-Lauf und gewinnt
    dann mit einer völlig falschen Summe. Entscheidend ist,
    ob die Postensumme die SUMME-Zeile trifft.
    """
    def bewerte(kandidaten):
        bester = None
        for name, text in kandidaten:
            b = beleg_parsen(text, quelle, regeln)
            posten_summe = round(sum(p.summe for p in b.posten), 2)
            # Nur eine wirklich gelesene SUMME-Zeile zählt. Ohne diese Bedingung ist ein
            # Buchstabensalat-Pass „selbstkonsistent" (Summe wird aus den Posten gerechnet)
            # und schlägt den sauberen Durchlauf.
            passt = b.summe_aus_zettel and abs(posten_summe - (b.summe_ocr or 0)) <= 0.05
            diff = abs(posten_summe - (b.summe_ocr or 0))
            # Ein Durchlauf, der Artikel ohne lesbaren Preis stehen lässt und die Lücke als
            # "Restposten" auffüllt, ist schlechter als einer, der alle Preise liest —
            # auch wenn beide zur eigenen Summenzeile passen.
            restposten = sum(1 for p in b.posten if "Restposten" in p.name)
            rang = (1 if passt else 0, 1 if b.summe_aus_zettel else 0, -restposten, -diff, len(b.posten))
            if bester is None or rang > bester[0]:
                bester = (rang, name, b)
        return bester

    # Erst RapidOCR (schnell und deutlich besser). Nur wenn dabei kein Durchlauf die
    # aufgedruckte Summe trifft, kommen die tesseract-Durchläufe dazu — die kosten
    # Sekunden pro Bild und liefern fast immer schlechtere Ergebnisse.
    b = None
    schnell = [(n, t) for n, t in ocr_kandidaten(bild, nur_rapid=True)]
    if schnell:
        bester = bewerte(schnell)
        if bester and bester[0][0] == 1:
            b = bester[2]
    if b is None:
        bester = bewerte(ocr_kandidaten(bild))
        assert bester is not None
        b = bester[2]
    b.quelle = quelle or b.quelle
    return b


def _normal(s: str) -> str:
    return (s.lower().replace("ä", "ae").replace("ö", "oe")
            .replace("ü", "ue").replace("ß", "ss"))


def unterkategorie(name: str, regeln: dict) -> str:
    """Erste passende Unterkategorie. Kurze Stichworte nur als ganzes Wort,
    sonst trifft 'ei' mitten in 'Weinland'.

    Marken- und Produktnamen aus ``_marken`` gewinnen vor den allgemeinen
    Stichworten: 'HARIBO ERDBEERE' ist Süßware, nicht Obst, und 'APFELWEIN COLA'
    ist ein Getränk. Ohne diesen Vorlauf entscheidet die Reihenfolge der
    Kategorien, und 'erdbeere'/'apfel' schlagen den Markennamen.
    """
    n = _normal(name)
    for marke, kat in (regeln.get("_marken") or {}).items():
        if marke.startswith("_"):
            continue
        mt = _normal(marke).strip()
        if not mt:
            continue
        if len(mt) <= 4:
            if re.search(rf"\b{re.escape(mt)}\b", n):
                return kat
        elif mt in n:
            return kat
    for kat, woerter in regeln.items():
        if kat.startswith("_"):
            continue
        for w in woerter:
            wt = _normal(w).strip()
            if not wt:
                continue
            if len(wt) <= 4:
                if re.search(rf"\b{re.escape(wt)}\b", n):
                    return kat
            elif wt in n:
                return kat
    return "Sonstiges"


GELD = r"\d{1,4}[.,]\d{1,2}(?!\d?\s*%)"   # "Milch 3,5%" ist kein Preis
# Kassenzettel-Format:  NAME  Einzelpreis[€] [x Menge]  [Zeilensumme]  [MwSt-Kennung]
# Tesseract liest das Euro-Zeichen auf Thermopapier oft als "e" — auch mehrfach ("€ex").
POSTEN_MUSTER = re.compile(
    rf"(?P<einzel>{GELD})\s*(?:[e€E]\s*)*(?:[x*]\s*(?P<menge>\d{{1,3}})\b)?"
    rf"(?:\s+(?P<summe>{GELD}))?"
)


def zeile_als_posten(zeile: str) -> Posten | None:
    """Eine Zettelzeile in einen Posten übersetzen. Gibt None zurück, wenn keine Ware."""
    z = zeile.strip().strip("*")
    if not z or STOPP.match(z):
        return None
    m = POSTEN_MUSTER.search(z)
    if not m:
        return None

    name = z[: m.start()]
    name = re.sub(r"[€*|]|\s+[xX]\s*$", " ", name)
    # Kopf-/Summenwörter aus dem Namen entfernen. OCR klebt sie gelegentlich an den
    # letzten Artikel ("Artikel SUMME [13] 24,00 1,50").
    name = re.sub(r"\b(summe|gesamt|gesamtbetrag|betrag|endsumme|zwischensumme|"
                  r"kundenbeleg|kundenbon|eur|euro|steuer|netto|brutto)\b", " ", name, flags=re.I)
    name = re.sub(r"\[\d+\]|\b[A-Z]-[A-Z](-[A-Z])*-\b", " ", name)
    name = re.sub(r"\s{2,}", " ", name).strip(" .-*,")
    buchstaben = re.sub(r"[^A-Za-zÄÖÜäöüß ]", " ", name)
    buchstaben = " ".join(w for w in buchstaben.split() if len(w) > 1)
    if len(buchstaben.replace(" ", "")) < 3:
        return None

    # Alle Geldbeträge der Zeile sammeln: OCR schreibt manchmal Ziffernmüll dazwischen
    # ("2,000ex 2 4,00"). Erster Betrag = Einzelpreis, letzter = Zeilensumme.
    betraege = [euro(mm.group(0)) for mm in re.finditer(GELD, z)]
    einzel = betraege[0]
    menge = None
    qm = re.search(r"[xX*]\s*(\d{1,3})\b", z[m.start():])
    if qm:
        menge = float(qm.group(1))
    if len(betraege) >= 2:
        summe = betraege[-1]
    else:
        # nur ein Betrag: das ist die Zeilensumme (Pfand o. Ä.), nicht der Einzelpreis
        summe = einzel

    mwst = None
    mm = re.search(r"([AB])\s*\*?\s*$", z)
    if mm:
        mwst = mm.group(1)
    return Posten(name=name, summe=summe, menge=menge, einzelpreis=einzel, mwst=mwst)


def beleg_parsen(text: str, quelle: str, regeln: dict) -> Beleg:
    b = Beleg(quelle=quelle)
    zeilen = [z for z in text.splitlines() if z.strip()]

    # Kopf: Händler, Ort, Datum
    for z in zeilen[:8]:
        if not b.haendler and re.search(
            r"(edeka|rewe|aldi|lidl|kaufland|netto|penny|norma|dm|rossmann|tegut|marktkauf|"
            r"tankstelle|aral|shell|esso|apotheke|fielmann|apollo|optiker|sanitätshaus|"
            r"mueller|müller|action|tedi|kik|ernsting|family|hit\b|globus|metro|selgros)",
            z, re.I,
        ):
            b.haendler = re.sub(r"[^\w\s&.\-äöüßÄÖÜ]", "", z).strip()
        if not b.ort:
            m = re.search(r"\b\d{5}\s+([A-ZÄÖÜ][\wäöüß\- ]{2,30})", z)
            if m:
                b.ort = m.group(1).strip()
        if not b.datum:
            m = re.search(r"\b(\d{1,2})\s*[.,/]\s*(\d{1,2})\s*[.,/]\s*(\d{2,4})\b", z)
            if m:
                tag, monat, jahr = m.groups()
                jahr = int(jahr)
                jahr = jahr + 2000 if jahr < 100 else jahr
                try:
                    b.datum = date(jahr, int(monat), int(tag))
                except ValueError:
                    pass
        if not b.uhrzeit:
            m = re.search(r"\b(\d{1,2}[:.]\d{2})\s*Uhr\b", z) or re.search(r"\b([0-2]?\d[:.][0-5]\d)\b", z)
            if m:
                b.uhrzeit = m.group(1).replace(".", ":")

    # Datum, zweiter Durchgang: viele Ketten drucken es erst unten ("02. 01.2026 16:41
    # Bon-Nr.:1234"), der Kopf-Scan sieht nur die ersten acht Zeilen. TSE-Zeilen tragen
    # Zeitstempel im ISO-Format und werden ausgelassen, sonst wird "2026-01-02T16:42"
    # als 26.01.2002 gelesen.
    if not b.datum:
        for z in zeilen:
            if "tse" in z.lower():
                continue
            m = re.search(r"\b(\d{1,2})\s*[.,/]\s*(\d{1,2})\s*[.,/]\s*(20\d{2}|\d{2})\b", z)
            if not m:
                continue
            tag, monat, jahr = m.groups()
            jahr = int(jahr)
            jahr = jahr + 2000 if jahr < 100 else jahr
            try:
                b.datum = date(jahr, int(monat), int(tag))
            except ValueError:
                continue
            break

    # Summe und Zahlart
    # Die Steuertabelle wiederholt den Betrag ("Gesamtbetrag 10,00 0,70 10,70") und wird von
    # tesseract gern falsch gelesen. Eine echte SUMME-/Zahlbetrag-Zeile schlägt sie deshalb:
    # erst nach starken Markern suchen, schwache ("gesamt", "betrag") nur als Rückfall.
    summe_stark = None
    summe_schwach = None
    for z in zeilen:
        if re.search(r"summe|zu zahlen|zahlbetrag|endsumme|einkaufswert", z, re.I):
            zahlen = ZAHL.findall(z)
            if zahlen:
                # Auf der Summenzeile steht der Gesamtbetrag als groesste Zahl. OCR haengt
                # gelegentlich eine Zeile des naechsten Postens an ("SUMME 24,00 1,50") —
                # der letzte Wert war dann 1,50 und die ganze Pruefung lief ins Leere.
                summe_stark = max(euro(z) for z in zahlen)
        elif re.search(r"gesamt|betrag|betras", z, re.I):
            zahlen = ZAHL.findall(z)
            if zahlen and summe_schwach is None:
                summe_schwach = euro(zahlen[-1])
    b.summe_ocr = summe_stark if summe_stark is not None else summe_schwach
    b.summe_aus_zettel = b.summe_ocr is not None

    # Zahlart
    for z in zeilen:
        if re.search(r"visa|master|girocard|ec[- ]?karte|bar\b|debit|maestro", z, re.I):
            zahlen = ZAHL.findall(z)
            if zahlen and not b.zahlart:
                b.zahlart = z.split()[0].strip("*").capitalize()

    # Posten: alles zwischen Kopf und Zahlungsteil
    sammeln = True
    offene_namen: list[str] = []  # Artikelnamen ohne Preis, warten auf "4x 4,49 €"
    for z in zeilen:
        if ZAHLUNGSTEIL.match(z.strip()) or NUR_BETRAG.match(z):
            sammeln = False
        if not sammeln:
            continue

        # Mengenzeile: "4x 4,49 €" gehört zum Namen aus der Zeile darüber.
        # PENNY druckt stattdessen "3 Stk   1,69" — Einheit statt "x" mitlesen.
        mz = re.match(
            rf"^\s*(?P<menge>\d{{1,3}})\s*(?:Stk\.?|Stück)?\s*[xX*]?\s*"
            rf"(?P<preis>{GELD})\s*[e€E]?\s*$", z.strip())
        if mz:
            menge = float(mz.group("menge"))
            einzel = euro(mz.group("preis"))
            if offene_namen:
                name = offene_namen.pop()
                p = Posten(name=name, summe=round(einzel * menge, 2),
                           menge=menge, einzelpreis=einzel)
                p.unterkategorie = unterkategorie(p.name, regeln)
                b.posten.append(p)
                continue
            # Kein offener Name: die Zeile ist nur die Mengennotiz zu einem Posten,
            # dessen Zeilensumme bereits Menge × Einzelpreis ist (3 × 1,50 = 4,50).
            # Ohne diesen Zweig zählt sie ein zweites Mal und die Summe platzt.
            if b.posten and abs(b.posten[-1].summe - einzel * menge) < 0.02:
                if not b.posten[-1].menge:
                    b.posten[-1].menge = menge
                    b.posten[-1].einzelpreis = einzel
                continue

        p = zeile_als_posten(z)
        if p:
            p.unterkategorie = unterkategorie(p.name, regeln)
            b.posten.append(p)
        else:
            # Zeile ohne Betrag, die wie ein Artikelname aussieht -> vormerken.
            # Adress-/Kopfzeilen ("Musterstr. 1") sind keine Artikelnamen: sie
            # wurden sonst vorgemerkt und von der nächsten Mengenzeile ("3 Stk x 1,69")
            # zu einem Phantomposten mit falscher Summe verarbeitet.
            roh = z.strip().strip("*")
            if re.search(r"\bstr\.?\b|\b\d{5}\b|\buid\b|\bust\b|steuer|\btel\b|"
                         r"www\.|markt:|kasse:|bon\b|bed\.|kasse\b", roh, re.I):
                continue
            # Erst ab dem ersten echten Posten vormerken — sonst landen Kopfzeilen
            # ("PENNY-MARKT GMBH") im Puffer und werden von der nächsten Mengenzeile
            # zu einem Phantomposten verarbeitet.
            if (b.posten
                    and 3 <= len(roh) <= 40
                    and len(re.sub(r"[^A-Za-zÄÖÜäöüß]", "", roh)) >= 4
                    and not STOPP.match(roh) and not re.search(r"\d{3}", roh)):
                offene_namen.append(roh)

    # Artikelnamen, zu denen kein Preis lesbar war, werden NICHT als Posten erfunden.
    # Die Differenz zur Zettelsumme landet als ein Restposten.
    ohne_preis = [p for p in b.posten if p.summe <= 0]
    for p in ohne_preis:
        b.posten.remove(p)
    anzahl_unlesbar = len(ohne_preis) + len(offene_namen)
    if b.summe_ocr:
        rest = round(b.summe_ocr - sum(p.summe for p in b.posten), 2)
        if rest > 0.005:
            if anzahl_unlesbar:
                b.posten.append(Posten(
                    name="Restposten (Preis nicht lesbar)",
                    summe=rest, unterkategorie="Sonstiges"))
                b.warnungen.append(
                    f"{anzahl_unlesbar} Artikel ohne lesbaren Preis — als Restposten "
                    f"{rest:.2f} € zusammengefasst."
                )

    # Aufeinanderfolgende Dubletten (OCR-Dopplung) zusammenfassen
    eindeutig: list[Posten] = []
    for p in b.posten:
        if eindeutig and p.name == eindeutig[-1].name and abs(p.summe - eindeutig[-1].summe) < 0.001:
            continue
        eindeutig.append(p)
    b.posten = eindeutig

    # Nicht zuordenbare Posten eines Lebensmittel-Markts sind Lebensmittel, nicht
    # "Sonstiges" — sonst steht bei jedem Supermarktbon die halbe Summe in einer
    # nichtssagenden Restgruppe. Gewürze/Duftkerzen usw. bleiben ihre echte Gruppe,
    # weil deren Keywords vorher greifen.
    if hauptkategorie(b) == "Lebensmittel":
        for p in b.posten:
            if p.unterkategorie == "Sonstiges":
                p.unterkategorie = "Lebensmittel"

    if b.datum is None:
        b.warnungen.append("Datum nicht erkannt — mit --datum JJJJ-MM-TT setzen.")
    if b.summe_ocr is None and b.posten:
        b.summe_ocr = round(sum(p.summe for p in b.posten), 2)
        b.warnungen.append("Keine SUMME-Zeile erkannt — Summe aus Posten gerechnet.")
    if b.posten:
        gerechnet = round(sum(p.summe for p in b.posten), 2)
        if b.summe_ocr and abs(gerechnet - b.summe_ocr) > 0.05:
            b.warnungen.append(
                f"Postensumme {gerechnet:.2f} € weicht von Zettelsumme {b.summe_ocr:.2f} € ab "
                f"({len(b.posten)} Posten erkannt) — bitte Beleg prüfen."
            )
    else:
        b.warnungen.append("Keine Posten erkannt.")
    return b


def hauptkategorie(b: Beleg) -> str:
    haendler = (b.haendler + " " + b.quelle).lower()
    if re.search(r"apotheke|drogerie|\bdm\b|rossmann|fielmann|apollo|optiker|sanitätshaus|"
                 r"arzt|praxis|klinik", haendler):
        return "Gesundheit"
    if re.search(r"aral|shell|esso|tankstelle|jet\b|avia|agip|total|omv|hem\b|"
                 r"super plus|diesel|benzin", haendler):
        return "Tanken"
    if re.search(r"\baction\b|tedi|\bkik\b|ernsting|media ?markt|saturn|ikea|\bobi\b|bauhaus|hornbach",
                 haendler):
        return "Shopping"
    return "Lebensmittel"


def anzeigen(b: Beleg) -> None:
    print(f"Quelle:   {b.quelle}")
    print(f"Händler:  {b.haendler or '?'} {('— ' + b.ort) if b.ort else ''}")
    print(f"Datum:    {b.datum.isoformat() if b.datum else '?'}  {b.uhrzeit}")
    print(f"Zahlart:  {b.zahlart or '?'}")
    print(f"Summe:    {b.summe_ocr:.2f} €" if b.summe_ocr else "Summe:    ?")
    print()
    if b.posten:
        print(f"{'Posten':38} {'Menge':>6} {'Einzel':>8} {'Summe':>8}  Unterkategorie")
        print("-" * 88)
        for p in b.posten:
            menge = f"{p.menge:g}" if p.menge else ""
            einzel = f"{p.einzelpreis:.2f}" if p.einzelpreis else ""
            print(f"{p.name[:38]:38} {menge:>6} {einzel:>8} {p.summe:>8.2f}  {p.unterkategorie}")
        print("-" * 88)
        print(f"{'Summe der Posten':38} {'':>6} {'':>8} {sum(p.summe for p in b.posten):>8.2f}")
        print()
        print("Nach Unterkategorie:")
        summen: dict[str, float] = {}
        for p in b.posten:
            summen[p.unterkategorie] = round(summen.get(p.unterkategorie, 0.0) + p.summe, 2)
        for kat, s in sorted(summen.items(), key=lambda kv: kv[1], reverse=True):
            print(f"  {kat:24} {s:>7.2f} €")
    for w in b.warnungen:
        print(f"\n! {w}")


def verbinden() -> sqlite3.Connection:
    DB.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB, timeout=10)
    tabelle_anlegen(con)
    return con


def tabelle_anlegen(con: sqlite3.Connection) -> None:
    # Gleicher Aufbau wie im Skill expense-tracker, damit beide allein lauffähig sind.
    con.execute("""CREATE TABLE IF NOT EXISTS expenses (
        id INTEGER PRIMARY KEY AUTOINCREMENT, amount REAL NOT NULL, category TEXT NOT NULL,
        store TEXT, description TEXT, date TEXT NOT NULL,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP, kw INTEGER, month_week INTEGER)""")
    con.execute("""CREATE TABLE IF NOT EXISTS receipt_items (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        expense_id INTEGER NOT NULL,
        position INTEGER,
        name TEXT,
        menge REAL,
        einzelpreis REAL,
        summe REAL,
        unterkategorie TEXT,
        quelle TEXT,
        created TEXT DEFAULT (datetime('now'))
    )""")
    con.execute("CREATE INDEX IF NOT EXISTS idx_receipt_items_expense ON receipt_items(expense_id)")
    con.commit()


def items_schreiben(b: Beleg, expense_id: int, con: sqlite3.Connection | None = None) -> None:
    """Alle Posten des Belegs an eine Ausgabe hängen."""
    eigen = con is None
    if eigen:
        con = verbinden()
    for i, p in enumerate(b.posten, 1):
        con.execute(
            """INSERT INTO receipt_items (expense_id, position, name, menge, einzelpreis, summe, unterkategorie, quelle)
               VALUES (?,?,?,?,?,?,?,?)""",
            (expense_id, i, p.name, p.menge, p.einzelpreis, p.summe, p.unterkategorie, b.quelle),
        )
    con.commit()
    if eigen:
        con.close()


def buchen(b: Beleg, haendler: str | None, datum: str | None) -> int:
    """Neue Ausgabe anlegen und die Posten dazu schreiben."""
    con = verbinden()
    betrag = b.summe_ocr or round(sum(p.summe for p in b.posten), 2)
    laden = haendler or b.haendler or "Unbekannt"
    tag = datum or (b.datum.isoformat() if b.datum else date.today().isoformat())
    beschreibung = (f"Beleg {len(b.posten)} Posten" if b.posten
                    else "Beleg ohne Posten (Betrag von Hand)")
    kategorie = hauptkategorie(b)

    cur = con.execute(
        "INSERT INTO expenses (date, amount, category, store, description) VALUES (?,?,?,?,?)",
        (tag + "T12:00:00", betrag, kategorie, laden, beschreibung),
    )
    expense_id = cur.lastrowid
    items_schreiben(b, expense_id, con)
    con.close()
    return expense_id


def main() -> int:
    ap = argparse.ArgumentParser(description="Kassenzettel lesen und buchen")
    ap.add_argument("bild", nargs="?", help="Pfad zum Foto oder PDF")
    ap.add_argument("--text", metavar="DATEI", help="erkannten Text aus einer Datei parsen, ohne OCR")
    ap.add_argument("--book", action="store_true", help="wirklich in die Datenbank schreiben")
    ap.add_argument("--json", action="store_true", help="Ergebnis als JSON ausgeben")
    ap.add_argument("--datum", help="Buchungsdatum JJJJ-MM-TT (überschreibt den Zettel)")
    ap.add_argument("--haendler", help="Händlername überschreiben")
    ap.add_argument("--betrag", type=float,
                    help="Summe von Hand setzen, wenn das Foto nicht lesbar ist (Tankbelege)")
    ap.add_argument("--attach", type=int, metavar="ID",
                    help="Posten an eine bereits gebuchte Ausgabe hängen (bucht nicht neu)")
    args = ap.parse_args()

    if not (args.bild or args.text):
        ap.error("Bild oder --text angeben")
    pfad = Path(args.text or args.bild).expanduser()
    if not pfad.exists():
        print(f"Datei nicht gefunden: {pfad}", file=sys.stderr)
        return 2

    regeln = json.loads(UNTERKAT.read_text(encoding="utf-8"))
    if args.text:
        beleg = beleg_parsen(pfad.read_text(encoding="utf-8"), pfad.name, regeln)
    else:
        beleg = lese_beleg(bild_laden(pfad), regeln, pfad.name)

    # Foto nicht lesbar (schiefer Tankbeleg): Betrag von Hand, sonst würde 0,00 € gebucht
    if args.betrag is not None:
        beleg.summe_ocr = round(float(args.betrag), 2)
        beleg.warnungen = [w for w in beleg.warnungen if "Keine Posten" not in w]
        beleg.warnungen.append(f"Betrag von Hand gesetzt: {beleg.summe_ocr:.2f} €")

    if args.haendler:
        beleg.haendler = args.haendler
    if args.datum:
        try:
            beleg.datum = date.fromisoformat(args.datum)
        except ValueError:
            print(f"--datum ist kein Datum: {args.datum}", file=sys.stderr)
            return 2
        beleg.warnungen = [w for w in beleg.warnungen if "Datum nicht erkannt" not in w]

    if args.json:
        print(json.dumps({
            "haendler": beleg.haendler, "ort": beleg.ort,
            "datum": beleg.datum.isoformat() if beleg.datum else None,
            "uhrzeit": beleg.uhrzeit, "zahlart": beleg.zahlart,
            "summe": beleg.summe_ocr,
            "posten": [p.__dict__ | {"unterkategorie": p.unterkategorie} for p in beleg.posten],
            "warnungen": beleg.warnungen,
        }, ensure_ascii=False, indent=2, default=str))
        return 0

    anzeigen(beleg)

    if args.attach:
        if not beleg.posten:
            print("\nNichts angehängt: keine Posten erkannt.", file=sys.stderr)
            return 1
        con = verbinden()
        da = con.execute("SELECT 1 FROM expenses WHERE id=?", (args.attach,)).fetchone()
        con.close()
        if not da:
            print(f"\nAusgabe #{args.attach} gibt es nicht.", file=sys.stderr)
            return 1
        items_schreiben(beleg, args.attach)
        print(f"\n{len(beleg.posten)} Posten an Ausgabe #{args.attach} angehängt.")
        return 0

    if args.book:
        # Ohne Posten wird nur gebucht, wenn der Betrag ausdrücklich von Hand kam
        if not beleg.posten and args.betrag is None:
            print("\nNicht gebucht: keine Posten erkannt.", file=sys.stderr)
            return 1
        abweichung = abs(sum(p.summe for p in beleg.posten) - (beleg.summe_ocr or 0))
        if beleg.posten and args.betrag is None and abweichung > 0.05:
            print("\nNicht gebucht: Posten und Summe passen nicht zusammen. "
                  "Beleg prüfen, dann mit --betrag buchen.", file=sys.stderr)
            return 1
        if beleg.datum is None:
            print("\nNicht gebucht: kein Datum erkannt. Bitte --datum angeben.", file=sys.stderr)
            return 1
        exp_id = buchen(beleg, args.haendler, args.datum)
        if beleg.posten:
            print(f"\nGebucht als Ausgabe #{exp_id} mit {len(beleg.posten)} Posten.")
        else:
            print(f"\nGebucht als Ausgabe #{exp_id} (Betrag von Hand, ohne Posten).")
    else:
        print("\nTrockenlauf — nichts gebucht. Mit --book schreiben.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
