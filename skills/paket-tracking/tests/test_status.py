"""Statuserkennung und Nummernformate prüfen: python3 tests/test_status.py (alle Nummern erfunden)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
from paket import carrier_erkennen  # noqa: E402
from status import status_aus_text  # noqa: E402
from tracker_dhl import auswerten  # noqa: E402
from tracker_hermes import status_der_seite  # noqa: E402

TEXTE = [
    ("Die Sendung wurde ins Zustellfahrzeug geladen und wird voraussichtlich heute zugestellt.", "in_delivery"),
    ("Die Sendung wurde an der Empfangsadresse zugestellt.", "delivered"),
    ("Die Sendung wurde erfolgreich zugestellt.", "delivered"),
    ("Die Sendung konnte nicht zugestellt werden.", "failed"),
    ("Abholung in der Filiale ist erfolgt.", "delivered"),
    ("Die Sendung liegt in der Filiale zur Abholung bereit.", "in_store"),
    ("Die Sendung wurde elektronisch angekündigt.", "registered"),
    ("Die Sendung wurde im Start-Paketzentrum bearbeitet.", "in_transit"),
    ("In Zustellung", "in_delivery"),
    ("", "unknown"),
]
SEITEN = [
    ("Sendung wurde ins Zustellfahrzeug geladen. Zustellung: heute ca. 15:20 - 17:20 Uhr. "
     "Sie wird voraussichtlich heute zugestellt", "in_delivery"),
    ("elektronisch angekündigt ... Hermes Logistikzentrum eingetroffen", "in_transit"),
    ("Die Sendung wurde im\nPaketshop abgeholt.", "delivered"),
    ("Zustellung: heute ca. 15:20 - 17:20 Uhr", "unknown"),
]
NUMMERN = [("H" + "1" * 19, "hermes"), ("1" * 20, "dhl"), ("1" * 12, "dhl"), ("JJD" + "1" * 20, "dhl"),
           ("1" * 14, "dpd"), ("1" * 11, "gls"), ("1" * 9, None)]

fehler = 0
for gruppe, funktion in ((TEXTE, status_aus_text), (SEITEN, lambda t: status_der_seite(t)[0]),
                         (NUMMERN, carrier_erkennen)):
    for eingabe, soll in gruppe:
        ist = funktion(eingabe)
        if ist != soll:
            fehler += 1
            print(f"FEHLER: {eingabe[:60]!r} -> {ist}, erwartet {soll}")
dhl = auswerten({"sendungen": [{"sendungsdetails": {"sendungsverlauf": {
    "status": "In Zustellung", "events": [{"datum": "2026-01-02", "status": "In Zustellung"}]}}}]})
if dhl["status"] != "in_delivery" or len(dhl["events"]) != 1:
    fehler += 1
    print("FEHLER: DHL-Antwort", dhl)
print(f"{len(TEXTE) + len(SEITEN) + len(NUMMERN) + 1 - fehler} richtig, {fehler} falsch")
sys.exit(1 if fehler else 0)
