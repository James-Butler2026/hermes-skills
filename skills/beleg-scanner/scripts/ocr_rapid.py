#!/usr/bin/env python3
"""ocr_rapid.py — RapidOCR als Helfer für den Beleg-Scanner.

Läuft im isolierten OCR-venv (RapidOCR + onnxruntime, kein torch), damit die
Haupt-Python-Umgebung unberührt bleibt. Wird von beleg_scan.py per subprocess
aufgerufen und gibt JSON auf stdout aus.

    ocr_rapid.py <bild> [--modus=cluster|sequenz]

Zwei Zeilenbaumodi, weil kein Verfahren auf allen Ketten gewinnt:

  cluster  — Boxen nach y gruppieren, je Zeile nach x sortieren.
  sequenz  — Beträge an die vorherige Zeile hängen.

beleg_scan.py lässt beide Varianten durch den Parser laufen und nimmt die, die zur
aufgedruckten Summe passt — deshalb hier kein "richtiger" Modus, sondern zwei.
"""
from __future__ import annotations


import json
import re
import sys

# Pakete einer fremden Python-Version aus einem geerbten PYTHONPATH entfernen.
_mine = f"python3.{sys.version_info.minor}"
sys.path[:] = [p for p in sys.path if not re.search(r"python3\.\d+", p) or _mine in p]

BETRAG = re.compile(r"^\d{1,3}[.,]\d{2}\s*[A-Z]?\s*\*?$")
BETRAG_ENDE = re.compile(r"\d{1,3}[.,]\d{2}\s*[A-Z]?\s*\*?$")
# Gewichts-/Mengenzeile: ein Betrag danach gehört zum Folgeartikel.
GEWICHT = re.compile(r"\d+[.,]?\d*\s*(kg|g|l|ml)\b|EUR\s*/\s*kg|\u00d7|\bx\s*$", re.I)


def modus_cluster(boxen: list[dict]) -> list[str]:
    """Boxen nach y gruppieren (gleiche Zeile), je Zeile nach x sortieren."""
    if not boxen:
        return []
    hoehen = sorted(h for h in (b.get("hoehe") or 0.0 for b in boxen) if h > 0)
    basis = hoehen[len(hoehen) // 2] if hoehen else 12.0
    toleranz = max(5.0, basis * 0.45)

    gruppen: list[list[dict]] = []
    for eintrag in sorted(boxen, key=lambda z: z["y"]):
        if gruppen and abs(eintrag["y"] - gruppen[-1][-1]["y"]) <= toleranz:
            gruppen[-1].append(eintrag)
        else:
            gruppen.append([eintrag])

    zeilen: list[str] = []
    for gruppe in gruppen:
        gruppe.sort(key=lambda z: z["x"])
        text = "  ".join(g["text"] for g in gruppe if g["text"].strip())
        if text.strip():
            zeilen.append(text.strip())
    return zeilen


def modus_sequenz(boxen: list[dict]) -> list[str]:
    """Erkennungsreihenfolge: Betrag an die vorherige Zeile hängen."""
    zeilen: list[str] = []
    wartet: str | None = None
    for eintrag in sorted(boxen, key=lambda z: (z["y"], z["x"])):
        t = eintrag["text"].strip()
        if not t:
            continue
        if BETRAG.match(t):
            if zeilen and GEWICHT.search(zeilen[-1]):
                wartet = t
                continue
            if zeilen and BETRAG_ENDE.search(zeilen[-1]):
                continue
            if zeilen:
                zeilen[-1] = f"{zeilen[-1]}  {t}".strip()
            else:
                zeilen.append(t)
            continue
        if wartet:
            if not BETRAG_ENDE.search(t):
                t = f"{t}  {wartet}".strip()
            wartet = None
        zeilen.append(t)
    if wartet:
        zeilen.append(wartet)
    return zeilen


def main() -> None:
    modus = "cluster"
    werte = []
    for a in sys.argv[1:]:
        if a.startswith("--modus="):
            modus = a.split("=", 1)[1]
        elif not a.startswith("--"):
            werte.append(a)
    if not werte:
        print(json.dumps({"ok": False, "fehler": "bildpfad fehlt"}))
        return
    pfad = werte[0]

    try:
        from rapidocr import RapidOCR
    except Exception as exc:  # pragma: no cover
        print(json.dumps({"ok": False, "fehler": f"rapidocr fehlt: {exc}"}))
        return

    try:
        engine = RapidOCR()
        ergebnis = engine(pfad)
    except Exception as exc:
        print(json.dumps({"ok": False, "fehler": f"ocr fehlgeschlagen: {exc}"}))
        return

    txts = list(getattr(ergebnis, "txts", None) or [])
    scores = list(getattr(ergebnis, "scores", None) or [])
    boxes = getattr(ergebnis, "boxes", None)

    boxen: list[dict] = []
    for i, txt in enumerate(txts):
        text = str(txt).strip()
        if not text:
            continue
        x = y = hoehe = 0.0
        if boxes is not None and len(boxes) > i:
            try:
                punkte = [(float(p[0]), float(p[1])) for p in boxes[i]]
                xs = [p[0] for p in punkte]
                ys = [p[1] for p in punkte]
                x, y = min(xs), min(ys)
                hoehe = max(ys) - min(ys)
            except (TypeError, IndexError, ValueError):
                pass
        boxen.append({
            "text": text,
            "x": round(x, 1),
            "y": round(y, 1),
            "hoehe": round(hoehe, 1),
            "score": round(float(scores[i]), 3) if i < len(scores) else None,
        })

    zeilen = modus_cluster(boxen) if modus == "cluster" else modus_sequenz(boxen)
    print(json.dumps({
        "ok": True,
        "modus": modus,
        "text": "\n".join(zeilen),
        "lines": boxen,
        "anzahl": len(boxen),
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
