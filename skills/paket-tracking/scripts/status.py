"""Ereignistexte der Paketdienste auf einen einheitlichen Status abbilden.

Der erste Treffer gewinnt, die Reihenfolge ist wichtig:
  * "nicht zugestellt" muss vor "zugestellt" stehen.
  * "wird voraussichtlich heute zugestellt" ist noch KEINE Zustellung.
  * "Abholung in der Filiale ist erfolgt" ist eine Zustellung, "liegt in der Filiale" nicht.
"""
import re

REGELN = [
    ("failed", r"nicht zugestellt|nicht zustellen|nicht erfolgreich|zustellhindernis|fehlgeschlagen"),
    ("delivered", r"(wurde|ist)\b(?:(?!\bwird\b)[^.]){0,120}\bzugestellt|erfolgreich zugestellt|"
                  r"zustellung (war )?erfolgreich|abholung in der filiale ist erfolgt|"
                  r"(filiale|paketshop) abgeholt|^\s*(paket )?zugestellt|\bdelivered\b"),
    ("in_delivery", r"zustellfahrzeug|in zustellung|zustellung läuft|heute zugestellt|out.?for.?delivery"),
    ("in_store", r"abholbereit|zur abholung|(in|an) (der|die|einer?) filiale"),
    ("registered", r"angek(ü|ue)ndigt|auftragsdaten|announced"),
    ("in_transit", r"paketzentrum|logistikzentrum|zustellbasis|zustellzentrum|transport|unterwegs|"
                   r"sortier|bearbeitet|eingetroffen|in.?transit"),
]


def status_aus_text(text: str) -> str:
    text = (text or "").lower()
    for status, muster in REGELN:
        if re.search(muster, text):
            return status
    return "unknown"
