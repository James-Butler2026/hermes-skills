#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""heise-Ticker: tägliche Auswahl aus den heise-RSS-Feeds plus Eilmeldungen.

    heise_ticker.py           Tagesauswahl (höchstens einmal am Tag)
    heise_ticker.py --eil     nur kritische Meldungen zu deinen eigenen Diensten

Blöcke: BETRIFFT DICH (Sicherheitsmeldung zu etwas aus deiner Liste), Sicherheit,
Rege Diskussion, Linux & Open Source, Wichtig. heise+ und Werbung fliegen raus.
Schon gemeldete Artikel merkt sich eine SQLite-Datenbank 30 Tage lang.

Einstellungen (eigene Dienste, Themen, Uhrzeit): JSON-Datei, siehe config.example.json.
Pfade: HEISE_CONFIG, HEISE_DB, sonst $HERMES_HOME/data/.
Test ohne Uhrzeit-Sperre: HEISE_TEST=1 HEISE_DB=/tmp/h.db heise_ticker.py

Nur Standardbibliothek. Exit 0 = ok (auch wenn nichts zu melden ist), 1 = Fehler.
"""

import hashlib
import html as htmlmod
import json
import os
import re
import sqlite3
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

DATEN = Path(os.environ.get("HERMES_HOME") or Path.home() / ".hermes") / "data"
DB_PATH = os.environ.get("HEISE_DB") or str(DATEN / "heise_ticker.db")
KONFIG = Path(os.environ.get("HEISE_CONFIG") or DATEN / "heise-ticker.json")


def konfig_laden():
    """Eigene Datei, sonst die mitgelieferte Vorlage."""
    vorlage = Path(__file__).resolve().parent.parent / "config.example.json"
    pfad = KONFIG if KONFIG.exists() else vorlage
    with open(pfad, encoding="utf-8") as fh:
        return json.load(fh)


CFG = konfig_laden()
BERLIN = ZoneInfo(CFG.get("zeitzone", "Europe/Berlin"))
TARGET_HOUR = CFG.get("stunde", 12)      # null = zu jeder Stunde senden
MAX_ARTICLES = CFG.get("max_artikel", 15)
LOOKBACK_HOURS = 26       # etwas Puffer, Dedup regelt den Rest
MIN_COMMENTS = 20         # ab hier gilt ein Artikel als "rege diskutiert"
DEDUP_DAYS = 30
UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36")

FEEDS = [
    "https://www.heise.de/rss/heise-atom.xml",
    "https://www.heise.de/security/rss/news-atom.xml",
    "https://www.heise.de/developer/rss/news-atom.xml",
    "https://www.heise.de/ix/rss/news-atom.xml",
]

# Uebersichtsseiten: dort steht bei den Teasern die Kommentarzahl
LISTINGS = [
    "https://www.heise.de/news/",
    "https://www.heise.de/security/",
    "https://www.heise.de/developer/",
    "https://www.heise.de/open/",
    "https://www.heise.de/ix/",
    "https://www.heise.de/tipps-tricks/",
]

# Begriff im Artikel -> Anzeigename, aus der Konfiguration
MY_STACK = CFG.get("stack", {})

SECURITY_WORDS = [
    "sicherheitslücke", "sicherheitslucke", "schwachstelle", "zero-day", "zero day",
    "exploit", "ransomware", "malware", "trojaner", "botnetz", "backdoor",
    "phishing", "datenleck", "datenklau", "angriff", "angreifer", "verwundbar",
    "lücke", "sicherheitsupdate", "cve-", "cvss",
    "ausnutzbar", "kompromittiert", "abmahnwelle", "verschlüsselungstrojaner",
    "bug", "sicherheitsforscher", "hacker", "schadcode", "sicherheitspatch",
    "datenschutzvorfall", "ausgespäht", "schutz vor", "abgegriffen",
]

PROMO_WORDS = [
    "heise-angebot", "heise angebot", "heise academy", "ix-workshop", "webinar",
    "bettercode()", "jetzt anmelden", "rabatt", "gutschein", "im angebot",
    "heise-shop", "stellenangebot", "jetzt bewerben", "#heiseshow", "heiseshow:",
]

LINUX_WORDS = [
    "linux", "kernel", "debian", "ubuntu", "fedora", "opensuse", "arch linux",
    "gnome", "kde", "plasma", "systemd", "wayland", "flatpak", "snap",
    "open source", "opensource", "freie software", "raspberry pi", "gnu",
    "bash", "shell", "distro", "distribution",
]

# Themen-Etiketten, aus der Konfiguration
THEMEN = list(CFG.get("themen", {}).items())

# Nur eindeutige Namen: "ssh" oder "kernel" stehen in zu vielen Artikeln.
EIL_STACK = CFG.get("eil_stack", {})

KRITISCH_WORDS = [
    "kritisch", "zero-day", "zero day", "0-day", "aktiv ausgenutzt", "bereits ausgenutzt",
    "wird ausgenutzt", "werden ausgenutzt", "in freier wildbahn", "attacken auf",
    "angriffe auf", "wird angegriffen", "werden angegriffen", "notfall-update",
    "notfall-patch", "notfallupdate", "jetzt patchen", "dringend", "cvss 9", "cvss 10",
    "cvss-score 9", "cvss-score 10", "cvss 9.", "cvss 10.",
]
EIL_LOOKBACK_HOURS = 12


# --- HTTP -----------------------------------------------------------------
def fetch(url, timeout=25, tries=2):
    last = None
    for attempt in range(tries):
        try:
            req = urllib.request.Request(url, headers={
                "User-Agent": UA,
                "Accept": "application/atom+xml,application/xml,text/html;q=0.9,*/*;q=0.8",
                "Accept-Language": "de-DE,de;q=0.9",
            })
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read().decode("utf-8", "replace")
        except Exception as exc:                      # noqa: BLE001
            last = exc
            if attempt + 1 < tries:
                time.sleep(2)
    log(f"  ! {url} -> {type(last).__name__}: {str(last)[:90]}")
    return ""


def log(msg):
    print(msg, file=sys.stderr)


# --- Feeds ----------------------------------------------------------------
def parse_atom(xml, source):
    """Sehr toleranter Atom/RSS-Parser ohne externe Abhaengigkeiten."""
    entries = []
    blocks = re.split(r"<entry[\s>]", xml)[1:] if "<entry" in xml else re.split(r"<item[\s>]", xml)[1:]
    for block in blocks:
        def grab(tag):
            m = re.search(r"<%s[^>]*>(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?</%s>" % (tag, tag), block, re.S)
            return htmlmod.unescape(m.group(1).strip()) if m else ""

        title = re.sub(r"<[^>]+>", "", grab("title")).strip()
        link = ""
        m = re.search(r'<link[^>]*href="([^"]+)"', block)
        if m:
            link = m.group(1)
        else:
            link = grab("link")
        pub = grab("published") or grab("updated") or grab("pubDate")
        summary = re.sub(r"<[^>]+>", " ", grab("summary") or grab("description"))
        summary = re.sub(r"\s+", " ", htmlmod.unescape(summary)).strip()
        if not title or not link:
            continue
        link = link.split("?")[0]
        entries.append({
            "title": title,
            "link": link,
            "published": parse_date(pub),
            "summary": summary[:400],
            "source": source,
        })
    return entries


def parse_date(raw):
    if not raw:
        return datetime.now(timezone.utc)
    raw = raw.strip()
    for fmt in ("%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%S.%f%z", "%a, %d %b %Y %H:%M:%S %z",
                "%Y-%m-%d %H:%M:%S"):
        try:
            dt = datetime.strptime(raw.replace("Z", "+0000").replace("+00:00", "+0000"), fmt)
            return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return datetime.now(timezone.utc)


def collect_entries():
    seen, out = set(), []
    for feed in FEEDS:
        xml = fetch(feed)
        if not xml:
            continue
        for e in parse_atom(xml, feed):
            key = e["link"]
            if key in seen:
                continue
            seen.add(key)
            out.append(e)
    return out


# --- Kommentarzahlen von den Uebersichtsseiten ----------------------------
def comment_map():
    """{artikel-url: {'count': n, 'title': t}} aus den Teaser-Boxen der Rubrikseiten.

    heise zeigt Kommentarzahlen nur bei den meistdiskutierten Teasern – genau
    das ist das gesuchte Signal 'rege Beteiligung'. Diese Artikel sind oft
    aelter als das Feed-Fenster und werden deshalb separat mitgenommen.
    """
    counts = {}
    for url in LISTINGS:
        page = fetch(url)
        if not page:
            continue
        for chunk in page.split("<article")[1:]:
            m = re.search(r'href="(/[^"?#]+\.html)"', chunk)
            if not m:
                continue
            path = m.group(1)
            c = re.search(r"(\d{1,4})\s*Kommentare?\b", chunk)
            if not c:
                continue
            title = ""
            t = re.search(r'data-upscore-title="true">([^<]+)', chunk)
            if t:
                title = htmlmod.unescape(t.group(1)).strip()
            full = "https://www.heise.de" + path
            n = int(c.group(1))
            if n > counts.get(full, {}).get("count", 0):
                counts[full] = {"count": n, "title": title or path.rsplit("/", 1)[-1]}
    return counts


# --- Klassifizierung ------------------------------------------------------
def is_paywalled(entry):
    t, l = entry["title"].lower(), entry["link"].lower()
    return t.startswith("heise+") or "heise-plus" in l or "/plus/" in l or "plus.heise" in l


def is_promo(entry):
    """Kurse, Webinare, Shop-, Stellenanzeigen und Produkttests raus."""
    text = text_of(entry)
    if any(w in text for w in PROMO_WORDS):
        return True
    # Bestenlisten, Tests und Deals immer raus, auch wenn ein eigener Dienst vorkommt.
    if re.search(r"/(bestenlisten|tests|kaufberatung|deals)/", entry["link"]):
        return True
    return False


def text_of(entry):
    return (entry["title"] + " " + entry["summary"] + " " + entry["link"]).lower()


def hit(text, word):
    """Treffer mit Wortgrenze bei kurzen Begriffen (sonst matcht 'nat' in 'National')."""
    if len(word) <= 4:
        return re.search(r"(?<![a-zäöüß])" + re.escape(word) + r"(?![a-zäöüß])", text) is not None
    return word in text


def count_hits(text, words):
    return sum(1 for w in words if hit(text, w))


def is_security(entry):
    text = text_of(entry)
    if "/security/" in entry["link"]:
        return True
    if re.search(r"cve-\d{4}-\d{3,}", text):
        return True
    return count_hits(text, SECURITY_WORDS) >= 1


def is_linux(entry):
    return count_hits(text_of(entry), LINUX_WORDS) >= 1


def themen_tags(entry):
    text = text_of(entry)
    tags = [name for name, words in THEMEN if count_hits(text, words) >= 1]
    return tags


def affected(entry):
    """Welche Komponenten aus dem eigenen Stack nennt der Artikel?"""
    text = text_of(entry)
    hits = []
    # Wer Linux betreibt, ist auch von Luecken im Kernel oder TCP/IP-Stack betroffen.
    if CFG.get("linux_kernel", True) and "linux" in text and count_hits(text, ["bug", "lücke", "schwachstelle", "verwundbar",
                                             "patch", "sicherheitsupdate", "kernel", "tcp/ip"]) >= 1:
        hits.append("Linux-Kernel")
    for keyword, display in MY_STACK.items():
        if hit(text, keyword) and display not in hits:
            hits.append(display)
    return hits


TOPIC_PREFIX = {
    "vmware": "vmware", "vsphere": "vmware", "broadcom": "vmware",
    "microsoft": "microsoft", "windows": "microsoft", "azure": "microsoft",
    "google": "google", "apple": "apple", "amazon": "amazon", "aws": "amazon",
    "linux": "linux", "kernel": "linux", "debian": "linux", "ubuntu": "linux",
    "openai": "ki", "ki-": "ki", "anthropic": "ki", "chatgpt": "ki",
    "telekom": "telekom", "t-mobile": "telekom", "vodafone": "telekom",
    "eu-": "eu", "eu ": "eu", "franz": "eu", "bundes": "de-politik",
}


def topic_key(entry):
    slug = entry["link"].rsplit("/", 1)[-1].lower()
    for pref, topic in TOPIC_PREFIX.items():
        if slug.startswith(pref):
            return topic
    return slug[:12]


def score(entry, comments):
    s = 0
    if is_security(entry):
        s += 40
    if entry.get("affected"):
        # Ein Treffer zaehlt nur mit Sicherheitsbezug voll
        s += 30 if is_security(entry) else 8
    if comments >= MIN_COMMENTS:
        s += min(30, comments // 10)
    if is_linux(entry):
        s += 12
    s += 3 * len(themen_tags(entry))
    # Ohne Datum gibt es keinen Frische-Bonus.
    published = entry.get("published")
    if isinstance(published, datetime):
        age_h = (datetime.now(timezone.utc) - published).total_seconds() / 3600
        if age_h < 6:
            s += 6
    return s


# --- Dedup-Datenbank ------------------------------------------------------
def db():
    os.makedirs(os.path.dirname(os.path.abspath(DB_PATH)), exist_ok=True)
    con = sqlite3.connect(DB_PATH)
    con.execute("""CREATE TABLE IF NOT EXISTS seen (
        url_hash   TEXT PRIMARY KEY,
        title_hash TEXT,
        title      TEXT,
        link       TEXT,
        first_seen TEXT
    )""")
    con.execute("CREATE TABLE IF NOT EXISTS runs (day TEXT PRIMARY KEY, sent INTEGER, ts TEXT)")
    con.execute("CREATE TABLE IF NOT EXISTS eil_sent (url_hash TEXT PRIMARY KEY, title TEXT, "
                "link TEXT, components TEXT, ts TEXT)")
    con.execute("CREATE INDEX IF NOT EXISTS idx_title ON seen(title_hash)")
    con.execute("DELETE FROM seen WHERE first_seen < ?",
                ((datetime.now(timezone.utc) - timedelta(days=DEDUP_DAYS)).isoformat(),))
    con.commit()
    return con


def h(text):
    return hashlib.sha256(text.strip().lower().encode("utf-8")).hexdigest()[:32]


def already_sent(con, entry):
    uh, th = h(entry["link"]), h(norm_title(entry["title"]))
    cur = con.execute("SELECT 1 FROM seen WHERE url_hash=? OR title_hash=?", (uh, th))
    return cur.fetchone() is not None


def norm_title(title):
    return re.sub(r"[^a-z0-9äöüß ]+", "", title.lower())


def eil_sent(con, entry):
    return con.execute("SELECT 1 FROM eil_sent WHERE url_hash=?",
                       (h(entry["link"]),)).fetchone() is not None


# --- Eine Zeile Inhalt ------------------------------------------------------
def teaser(entry, limit=170):
    """Erster Satz des Feed-Teasers, gekuerzt, ohne Markdown-Steuerzeichen."""
    s = (entry.get("summary") or "").strip()
    if not s:
        return ""
    s = re.sub(r"[*_`\[\]]", "", s)
    m = re.match(r"(.+?[.!?])(\s|$)", s)
    if m and len(m.group(1)) <= limit:
        return m.group(1)
    if len(s) <= limit:
        return s
    return s[:limit].rsplit(" ", 1)[0] + " …"


# --- Eilmeldung -------------------------------------------------------------
def eil_components(entry):
    text = text_of(entry)
    out = []
    for kw, name in EIL_STACK.items():
        if hit(text, kw) and name not in out:
            out.append(name)
    return out


def is_kritisch(entry):
    text = text_of(entry)
    if any(w in text for w in KRITISCH_WORDS):
        return True
    return re.search(r"cvss[^0-9]{0,15}(9(\.\d)?|10(\.0)?)\b", text) is not None


def eil_main():
    con = db()
    entries = collect_entries()
    if not entries:
        log("  ! keine Feed-Eintraege geladen")
        return 1
    cutoff = datetime.now(timezone.utc) - timedelta(hours=EIL_LOOKBACK_HOURS)
    treffer = []
    for e in entries:
        if e["published"] < cutoff or is_paywalled(e) or is_promo(e):
            continue
        if not is_security(e) or not is_kritisch(e):
            continue
        comps = eil_components(e)
        if not comps or eil_sent(con, e):
            continue
        e["components"] = comps
        treffer.append(e)

    if treffer:
        parts = ["🚨 **heise Eilmeldung – betrifft dich**"]
        for e in treffer:
            line = f"\n• [{e['title']}]({e['link']})"
            t = teaser(e, 220)
            if t:
                line += f"\n   {t}"
            line += "\n   _betrifft: " + ", ".join(e["components"][:3]) + "_"
            parts.append(line)
        print("\n".join(parts))
        for e in treffer:
            con.execute("INSERT OR IGNORE INTO eil_sent (url_hash,title,link,components,ts) "
                        "VALUES (?,?,?,?,?)",
                        (h(e["link"]), e["title"], e["link"], ", ".join(e["components"]),
                         datetime.now(timezone.utc).isoformat()))
        con.commit()
    con.close()
    log(f"  eil: geprueft={len(entries)} gesendet={len(treffer)}")
    return 0


# --- Ausgabe --------------------------------------------------------------
def fmt_num(n):
    return f"{n} Kommentare" if n else ""


def datum_text(now):
    return ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"][now.weekday()] + now.strftime(", %d.%m.%Y")


def render(buckets, total_candidates):
    now = datetime.now(BERLIN)
    head = f"📰 **heise Ticker — {datum_text(now)}**\n"
    head += f"_{total_candidates} neue Artikel geprüft · heise+ aussortiert_\n"

    order = [
        ("affected", "🔴 **BETRIFFT DICH**"),
        ("security", "🛡 **Sicherheit**"),
        ("discussion", "💬 **Rege Diskussion**"),
        ("linux", "🐧 **Linux & Open Source**"),
        ("other", "📌 **Wichtig**"),
    ]
    shown = 0
    parts = [head]
    for key, label in order:
        items = buckets.get(key) or []
        if not items:
            continue
        block = [f"\n{label}"]
        for a in items:
            line = f"• [{a['title']}]({a['link']})"
            t = teaser(a)
            if t:
                line += f"\n   {t}"
            meta = []
            if a.get("eil"):
                meta.append("⚡ schon als Eilmeldung gemeldet")
            # "betrifft" nur bei Sicherheitsmeldungen, sonst neutral "Stack".
            if a["affected"]:
                art = "betrifft" if a.get("security") else "Stack"
                meta.append(f"{art}: " + ", ".join(a["affected"][:3]))
            if a["comments"]:
                meta.append(fmt_num(a["comments"]))
            if a["tags"]:
                meta.append(" · ".join(a["tags"][:3]))
            if meta:
                line += "\n   _" + " | ".join(meta) + "_"
            block.append(line)
            shown += 1
        parts.append("\n".join(block))
    if shown == 0:
        return ""

    parts.append(f"\n_{shown} Artikel · Quelle: heise.de RSS · heise+ nicht enthalten_")
    return "\n".join(parts)


def main():
    if "-h" in sys.argv or "--help" in sys.argv:
        print(__doc__)
        return 0
    if "--eil" in sys.argv:
        return eil_main()
    force = os.environ.get("HEISE_TEST") == "1"
    now = datetime.now(BERLIN)
    if not force and TARGET_HOUR is not None and now.hour != TARGET_HOUR:
        return 0                                    # stiller Ausstieg, kein Netz

    con = db()
    day = now.strftime("%Y-%m-%d")
    if not force and con.execute("SELECT 1 FROM runs WHERE day=?", (day,)).fetchone():
        log(f"  {day} wurde schon gesendet – Abbruch")
        return 0

    entries = collect_entries()
    if not entries:
        log("  ! keine Feed-Eintraege geladen")
        return 1

    cutoff = datetime.now(timezone.utc) - timedelta(hours=LOOKBACK_HOURS)
    recent = [e for e in entries if e["published"] >= cutoff]
    fresh = [e for e in recent if not is_paywalled(e) and not is_promo(e)]
    paywalled = len(recent) - len(fresh)

    comments = comment_map()

    # Heisse Diskussionen stehen oft laenger als 26 h in den Rubrik-Leisten.
    # Sie kommen zusaetzlich rein, damit 'rege Beteiligung' nicht durchfaellt.
    known = {e["link"] for e in entries}
    for link, info in comments.items():
        if link in known or is_paywalled({"title": info["title"], "link": link}):
            continue
        entries.append({
            "title": info["title"],
            "link": link,
            "published": datetime.now(timezone.utc) - timedelta(hours=LOOKBACK_HOURS / 2),
            "summary": "",
            "source": "listing",
        })

    cutoff = datetime.now(timezone.utc) - timedelta(hours=LOOKBACK_HOURS)
    recent = [e for e in entries if e["published"] >= cutoff]
    fresh = [e for e in recent if not is_paywalled(e) and not is_promo(e)]
    paywalled = len(recent) - len(fresh)

    candidates = []
    for e in fresh:
        if already_sent(con, e):
            continue
        info = comments.get(e["link"])
        e["comments"] = info["count"] if info else 0
        e["affected"] = affected(e)
        e["tags"] = themen_tags(e)
        e["score"] = score(e, e["comments"])
        e["security"] = is_security(e)
        e["linux"] = is_linux(e)
        e["eil"] = eil_sent(con, e)
        candidates.append(e)

    candidates.sort(key=lambda x: x["score"], reverse=True)
    picked = candidates[:MAX_ARTICLES]

    caps = {"affected": 6, "security": 6, "discussion": 5, "linux": 3, "other": 4}
    buckets = {k: [] for k in caps}
    shown_items = []
    for e in picked:
        if e["affected"] and e["security"]:
            key = "affected"
        elif e["security"]:
            key = "security"
        elif e["comments"] >= MIN_COMMENTS:
            key = "discussion"
        elif e["linux"]:
            key = "linux"
        elif len(e["tags"]) >= 1 or e["score"] >= 15:
            key = "other"
        else:
            continue
        if len(buckets[key]) >= caps[key]:
            continue
        if key in ("other", "security"):
            if any(topic_key(x) == topic_key(e) for x in buckets[key]):
                continue
        buckets[key].append(e)
        shown_items.append(e)

    msg = render(buckets, len(fresh))
    if not msg:
        msg = (f"📰 **heise Ticker — {datum_text(now)}**\n"
               f"Keine neuen Artikel seit dem letzten Lauf (heise+ aussortiert).")

    print(msg)

    for e in shown_items:
        con.execute("INSERT OR IGNORE INTO seen (url_hash,title_hash,title,link,first_seen) "
                    "VALUES (?,?,?,?,?)",
                    (h(e["link"]), h(norm_title(e["title"])), e["title"], e["link"],
                     datetime.now(timezone.utc).isoformat()))
    con.execute("INSERT OR REPLACE INTO runs (day,sent,ts) VALUES (?,?,?)",
                (day, len(shown_items), datetime.now(timezone.utc).isoformat()))
    con.commit()
    con.close()

    log(f"  geprueft={len(fresh)} paywall_raus={paywalled} neu={len(candidates)} "
        f"gesendet={len(shown_items)}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:                        # noqa: BLE001
        print(f"HEISE-TICKER FEHLER: {type(exc).__name__}: {exc}", file=sys.stderr)
        sys.exit(1)
