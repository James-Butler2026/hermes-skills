"""Hermes (Paketdienst): Seite im Browser öffnen, Screenshot machen, Text per OCR lesen.

Braucht Playwright mit Chromium, Pillow, pytesseract und tesseract mit Sprache deu.
"""
import io
import re

URL = "https://www.myhermes.de/empfangen/sendungsverfolgung/sendungsinformation#"

# Bewusst enge Muster: auf der Seite steht viel Text, ein nacktes "zugestellt" oder
# "abgeholt" beweist nichts. Die Ankündigung bleibt dauerhaft stehen, deshalb zuletzt.
SEITE = [
    ("delivered", r"wurde an der empfangsadresse zugestellt|erfolgreich zugestellt|"
                  r"im paketshop abgeholt|in der filiale abgeholt|abholung in der filiale ist erfolgt"),
    ("in_delivery", r"zustellfahrzeug"),
    ("in_store", r"liegt in der filiale|liegt im paketshop"),
    ("in_transit", r"logistikzentrum|zustellbasis|unterwegs"),
    ("registered", r"elektronisch angek(ü|ue)ndigt"),
]


def status_der_seite(text: str) -> tuple[str, str]:
    """(Status, gefundene Textstelle) aus dem gesamten Seitentext."""
    text = re.sub(r"\s+", " ", text)
    for status, muster in SEITE:
        m = re.search(muster, text, re.I)
        if m:
            return status, m.group(0)
    return "unknown", ""


def verfolgen(code: str) -> dict:
    import pytesseract
    from PIL import Image
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser = p.chromium.launch()
        try:
            seite = browser.new_page(viewport={"width": 1280, "height": 900}, locale="de-DE")
            seite.goto(URL + code, wait_until="networkidle", timeout=30000)
            seite.wait_for_timeout(3000)
            ablehnen = seite.locator('button:has-text("Ablehnen"), button:has-text("Nur notwendige")').first
            if ablehnen.is_visible():
                ablehnen.click()
                seite.wait_for_timeout(1000)
            bild = seite.screenshot(full_page=True)
        finally:
            browser.close()
    status, stelle = status_der_seite(pytesseract.image_to_string(Image.open(io.BytesIO(bild)), lang="deu"))
    return {"status": status, "text": stelle, "events": []}
