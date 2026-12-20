"""Erzeugt Badminton-Turnierkalender (ICS-Feeds + JSON für die Website) aus den DBV-Turnierdaten.

Ablauf:
  1. Turnierliste (CSV) und ICS-Export von turniere.badminton.de für dieses und nächstes Jahr laden
  2. Hallenadressen suchen: turnier.de-Seite -> PDF-Ausschreibung -> PLZ/Ort aus der Liste
     (Ergebnisse landen in data/adressen.json, damit nicht jedes Mal neu gesucht wird)
  3. Pro Feed eine ICS-Datei schreiben (public/<feed>.ics) plus public/events.json für die Kalenderseite

Aufruf:  python build_feeds.py            (normal)
         python build_feeds.py --refresh  (alle Adressen neu suchen, Cache ignorieren)
"""
import datetime as dt
import hashlib
import io
import json
import re
import sys
import time
from pathlib import Path
from urllib.parse import quote, urlencode

import pandas as pd
import requests
from bs4 import BeautifulSoup
from icalendar import Alarm, Calendar, Event

# ==========================================
# 1. KONFIGURATION
# ==========================================
# Veranstalter-Kürzel aus der DBV-Liste:
#   SAC = Sachsen, THÜ = Thüringen, SAH = Sachsen-Anhalt, BAY = Bayern,
#   GRSO = Gruppe Süd-Ost, DBV = Deutscher Badminton-Verband
# "group" + "prio": Feeds derselben Gruppe werden auf Überschneidungen geprüft.
# Ein Turnier in einem Feed mit höherer prio-Zahl bekommt einen ⚠️-Hinweis,
# wenn es sich mit einem Turnier aus einem wichtigeren Feed (kleinere Zahl) überschneidet.
FEEDS = [
    {"id": "mein-sachsen", "name": "Mein Kalender – Sachsen (Prio)",
     "orgs": ["SAC"], "ages": ["O19"], "group": "mein", "prio": 1},
    {"id": "mein-thueringen", "name": "Mein Kalender – Thüringen",
     "orgs": ["THÜ"], "ages": ["O19"], "group": "mein", "prio": 2},
    {"id": "mein-info", "name": "Mein Kalender – Info (Süd-Ost, SAH, BAY, DBV)",
     "orgs": ["GRSO", "SAH", "BAY", "DBV"], "ages": ["O19"], "group": "mein", "prio": 3},
    {"id": "verein-erwachsene", "name": "Verein – Erwachsene (Thüringen)",
     "orgs": ["THÜ"], "ages": ["U22", "O19", "O35"]},
    {"id": "verein-jugend", "name": "Verein – Jugend (Thüringen)",
     "orgs": ["THÜ"], "ages": ["U9", "U11", "U13", "U15", "U17", "U19"]},
]

# Eigene Kalender nur mit den Meldeschlüssen. "sources" = aus welchen Turnier-Kalendern sie gesammelt werden.
# Jeder Termin liegt auf dem Tag des Meldeschlusses und hat eine Erinnerung REMINDER_DAYS vorher.
DEADLINE_FEEDS = [
    {"id": "meldeschluss-mein", "name": "Meldeschlüsse – Mein Kalender",
     "sources": ["mein-sachsen", "mein-thueringen", "mein-info"]},
    {"id": "meldeschluss-verein-erwachsene", "name": "Meldeschlüsse – Verein Erwachsene",
     "sources": ["verein-erwachsene"]},
    {"id": "meldeschluss-verein-jugend", "name": "Meldeschlüsse – Verein Jugend",
     "sources": ["verein-jugend"]},
]
REMINDER_DAYS = 5
REMINDER_TIME = dt.time(9, 0)   # Uhrzeit der Erinnerung

# Welche Landesverbände beim DBV abgefragt werden (IDs aus dem Filter auf turniere.badminton.de)
FEDERATION_IDS = {"DBV": 70, "Gruppe Süd-Ost": 92, "Bayern": 79,
                  "Sachsen": 86, "Sachsen-Anhalt": 87, "Thüringen": 88}
# A- bis E-Level + Freizeitturniere
CATEGORY_IDS = [79, 80, 81, 82, 83, 108]

AGE_COLS = ["U9", "U11", "U13", "U15", "U17", "U19", "U22", "O19", "O35"]

BASE = Path(__file__).parent
OUT_DIR = BASE / "public"
CACHE_FILE = BASE / "data" / "adressen.json"
RETRY_FAILED_AFTER_DAYS = 7   # Turniere ohne gefundene Adresse nach so vielen Tagen erneut versuchen
RECHECK_FOUND_AFTER_DAYS = 30 # gefundene Adressen kommender Turniere so oft auffrischen (Halle kann sich ändern)
KEEP_PAST_DAYS = 60           # vergangene Turniere so lange im Kalender behalten

HTTP = requests.Session()
HTTP.headers["User-Agent"] = "Mozilla/5.0 (badminton-kalender; Vereinskalender)"
TIMEOUT = 30


# ==========================================
# 2. DATEN LADEN
# ==========================================
def query_string(year):
    params = [("name", ""), ("year", str(year)), ("remaining", "all"), ("colortype", ""),
              ("jws", "0"), ("form[search]", "1")]
    params += [("federation[]", str(i)) for i in FEDERATION_IDS.values()]
    params += [("agegroup[]", a) for a in ["U9", "U11", "U13", "U15", "U17", "U19", "U22", "O19", "O35ff."]]
    params += [("category[]", str(c)) for c in CATEGORY_IDS]
    params += [("discipline[]", d) for d in ["Einzel", "Doppel", "Mixed"]]
    return urlencode(params)


def load_year(year):
    qs = query_string(year)
    r = HTTP.get(f"https://turniere.badminton.de/download?{qs}", timeout=TIMEOUT)
    r.raise_for_status()
    df = pd.read_csv(io.StringIO(r.content.decode("utf-8")), sep=";", dtype=str)

    # Der ICS-Export ist der einzige Ort, an dem die PDF-Links stehen.
    r = HTTP.get(f"https://turniere.badminton.de/downloadIcs?{qs}", timeout=TIMEOUT)
    r.raise_for_status()
    pdf_links = {}
    for ev in Calendar.from_ical(r.content).walk("VEVENT"):
        key = (str(ev.get("SUMMARY", "")).strip(), ev.decoded("DTSTART").strftime("%d.%m.%Y"))
        m = re.search(r"Ausschreibung \(PDF\): (\S+)", str(ev.get("DESCRIPTION", "")))
        if m:
            pdf_links[key] = m.group(1)
    df["Name"] = df["Name"].str.strip()
    df["PDF-Link"] = [pdf_links.get((n, s)) for n, s in zip(df["Name"], df["Start-Datum"])]
    return df


def clean(v):
    if v is None or (isinstance(v, float) and pd.isna(v)) or pd.isna(v):
        return ""
    return str(v).strip()


def city_or_empty(city):
    city = re.sub(r"\s*\[.*?\]", "", city).strip()   # "Herrenberg [05-0020]" -> "Herrenberg"
    return "" if re.fullmatch(r"(?i)n\.?\s?n\.?|tba|tbd|offen|-+|\?+", city) else city


def load_tournaments():
    year = dt.date.today().year
    frames = []
    for y in (year, year + 1):
        df = load_year(y)
        print(f"📥 {y}: {len(df)} Turniere")
        frames.append(df)
    df = pd.concat(frames).drop_duplicates(subset=["Name", "Start-Datum"])
    if df.empty:
        raise SystemExit("❌ Keine Turniere geladen – stimmt die Abfrage noch?")

    tournaments = []
    for _, r in df.iterrows():
        ages = {a for a in AGE_COLS if clean(r.get(f"AK_{a}"))}
        # Die Spalte AK_O35 ist beim DBV leer, deshalb O35 am Namen erkennen.
        if re.search(r"O ?35", r["Name"]):
            ages.add("O35")
        link = clean(r.get("Turnier-Link"))
        guid = re.search(r"[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}", link)
        tournaments.append({
            "name": r["Name"],
            "start": dt.datetime.strptime(r["Start-Datum"], "%d.%m.%Y").date(),
            "end": dt.datetime.strptime(r["End-Datum"], "%d.%m.%Y").date(),
            "org": clean(r.get("Veranstalter")),
            "type": clean(r.get("Turnierart")),
            "category": clean(r.get("Kategorie")),
            "deadline": clean(r.get("Meldeschluss")),
            "plz": clean(r.get("Postleitzahl")).split(".")[0],
            "city": city_or_empty(clean(r.get("Ort"))),
            "ages": ages,
            "disciplines": {a: clean(r.get(f"AK_{a}")) for a in AGE_COLS if clean(r.get(f"AK_{a}"))},
            "turnier_guid": guid.group(0).upper() if guid else "",
            "turnier_link": link,
            "info_link": clean(r.get("Ausschreibung-Link")),
            "pdf_link": clean(r.get("PDF-Link")),
            "also": [],
        })
    return merge_same_event(tournaments)


def merge_same_event(tournaments):
    """Manche Turniere stehen doppelt in der Liste (z. B. Rangliste + Freizeitturnier,
    gleicher turnier.de-Link, gleicher Tag). Die werden zu einem Termin zusammengefasst."""
    merged, by_key = [], {}
    # Ranglisten/Meisterschaften zuerst, damit sie den Titel bestimmen
    for t in sorted(tournaments, key=lambda t: t["category"] == "Freizeitturnier"):
        key = (t["turnier_guid"], t["start"]) if t["turnier_guid"] else None
        main = by_key.get(key) if key else None
        if main is None:
            merged.append(t)
            if key:
                by_key[key] = t
            continue
        main["also"].append(t["name"])
        main["ages"] |= t["ages"]
        for ak, d in t["disciplines"].items():
            main["disciplines"].setdefault(ak, d)
        for f in ("pdf_link", "info_link", "deadline"):
            main[f] = main[f] or t[f]
    return merged


# ==========================================
# 3. HALLENADRESSEN
# ==========================================
HALL_WORDS = re.compile(r"(?i)halle|sph\b|arena|zentrum|gymnasium|schule|sportpark|llz|sportforum|dome")
STOP_WORDS = re.compile(r"(?i)disziplinen|austragungszeit|termin|datum|meldeschluss|altersklassen|auslosung|"
                        r"tel\.|telefon|anfahrt|spielfelder:|beginn|startzeit|meldeberechtigt|ausrichter")
PLZ_CITY = re.compile(r"\b(\d{5})\s+([A-ZÄÖÜ][A-Za-zÄÖÜäöüß.\- ]*(?:\([^)]{1,25}\))?)")
STREET = re.compile(r"([A-ZÄÖÜ][A-Za-zÄÖÜäöüß.\-]*(?:[ \-][A-Za-zÄÖÜäöüß.\-]+){0,4}\s?\d{1,4}\s?[a-zA-Z]?"
                    r"(?:\s?[-/]\s?\d{1,4}[a-zA-Z]?)?)\s*$")
_turnier_de_ready = False


def turnier_de_address(guid):
    """Liest Halle und Adresse von der turnier.de-Turnierseite (Cookie-Banner per Formular bestätigen)."""
    global _turnier_de_ready
    path = f"/tournament/{guid}"
    if not _turnier_de_ready:
        HTTP.post("https://dbv.turnier.de/cookiewall/Save",
                  data={"ReturnUrl": path, "SettingsOpen": "false"}, timeout=TIMEOUT)
        _turnier_de_ready = True
    r = HTTP.get("https://dbv.turnier.de" + path, timeout=TIMEOUT)
    if r.status_code != 200:
        return None
    soup = BeautifulSoup(r.text, "html.parser")
    card = soup.select_one(".h-card")
    if not card:
        return None

    def part(cls):
        el = card.select_one(cls)
        return el.get_text(" ", strip=True) if el else ""

    hall = ""
    for block in soup.select(".media__content"):
        if block.select_one(".h-card") and block.select_one(".media__title"):
            hall = block.select_one(".media__title").get_text(" ", strip=True)
            break
    street, plz = part(".p-street-address"), part(".p-postal-code")
    city = re.sub(r"\s*\[.*?\]", "", part(".p-locality"))
    if not hall and HALL_WORDS.search(street):   # Halle steht manchmal im Straßenfeld
        hall, street = street, ""
    if not (street or plz):
        return None
    return {"hall": hall, "street": street, "plz": plz, "city": city}


def pdf_text(url):
    from pypdf import PdfReader
    import logging
    logging.getLogger("pypdf").setLevel(logging.ERROR)
    r = HTTP.get(url, timeout=TIMEOUT)
    r.raise_for_status()
    reader = PdfReader(io.BytesIO(r.content))
    return "\n".join((p.extract_text() or "") for p in reader.pages[:4])


def tidy_hall(s):
    s = re.sub(r"(?i)^(spielort|austragungsort|spielstätte|ort|halle|adresse|anschrift)\s*:?\s*", "", s.strip(" :|,;-"))
    s = re.sub(r"(?i)[/(,]?\s*\d+\s*(spiel)?felder\)?.*$", "", s)   # "/ 6 Felder", "(9 Spielfelder)"
    s = re.sub(r"\s+", " ", s).strip(" ,;:-/")
    return s if 3 <= len(s) <= 70 and not re.search(r"(?i)adresse, plz", s) else ""


def pdf_address(text, plz_hint, city_hint):
    """Sucht in der Ausschreibung eine Adresse. Bevorzugt die PLZ aus der DBV-Liste,
    damit bei Turnierserien mit mehreren Spielorten der richtige gewählt wird."""
    flat = re.sub(r"[ \t]+", " ", text)
    candidates = []
    for m in PLZ_CITY.finditer(flat):
        plz, city = m.group(1), m.group(2).strip()
        city = re.split(r"\s{2,}| \| |\s(?:Tel|Telefon|Mobil|Erreichbar|Disziplinen|Termin)\b", city)[0].strip(" .-")
        before = flat[max(0, m.start() - 160):m.start()]
        after = flat[m.end():m.end() + 60]
        # Straße steht meist direkt vor der PLZ ("Thomaestraße 1, 01307 Dresden") ...
        segs = re.split(r"[,;|\n]|\s{2,}|\d\.\s(?=[A-ZÄÖÜ])", before)
        segs = [s.strip() for s in segs if s.strip()]
        street = ""
        if segs:
            sm = STREET.search(segs[-1])
            if sm and not re.fullmatch(r"[\d\s./-]+", sm.group(1)):
                street = sm.group(1).strip()
        # ... oder direkt danach ("02763 Zittau; Am Ottokarplatz 4")
        if not street:
            am = re.match(r"\s*[;,]\s*([A-ZÄÖÜ][^,;|\n]{2,40}?\d{1,4}\s?[a-zA-Z]?)\b", after)
            if am:
                street = am.group(1).strip()
        hall = ""
        for s in reversed(segs[:-1] if street else segs):
            if HALL_WORDS.search(s) and not STOP_WORDS.search(s):
                hall = tidy_hall(s)
                if hall:
                    break
        score = 0
        if plz_hint and plz == plz_hint:
            score += 4
        if city_hint and city_hint.split()[0].lower() in city.lower():
            score += 2
        if re.search(r"(?i)spielort|austragungsort|spielstätte|halle", flat[max(0, m.start() - 250):m.start()]):
            score += 1
        if street:
            score += 1
        candidates.append((score, {"hall": hall, "street": street, "plz": plz, "city": city}))
    if not candidates:
        return None
    score, best = max(candidates, key=lambda c: c[0])
    # Ohne Bezug zum Turnier (andere PLZ, anderer Ort, kein Label) lieber nichts nehmen
    if (plz_hint or city_hint) and score < 2:
        return None
    if not best["street"]:
        return None
    return best


def cache_key(t):
    return t["turnier_guid"] or t["pdf_link"] or f'{t["name"]}|{t["start"]}'


def find_address(t, cache, refresh):
    key = cache_key(t)
    hit = cache.get(key)
    if hit and not refresh:
        age = (dt.date.today() - dt.date.fromisoformat(hit.get("checked", "2000-01-01"))).days
        if hit.get("source") == "none":
            if age < RETRY_FAILED_AFTER_DAYS:
                return hit
        elif age < RECHECK_FOUND_AFTER_DAYS or t["end"] < dt.date.today():
            return hit

    result, source = None, "none"
    if t["turnier_guid"]:
        try:
            result = turnier_de_address(t["turnier_guid"])
            source = "turnier.de"
            time.sleep(0.5)
        except requests.RequestException as e:
            print(f"   ⚠️ turnier.de nicht erreichbar ({t['name']}): {e}")
    if not result and t["pdf_link"]:
        try:
            result = pdf_address(pdf_text(t["pdf_link"]), t["plz"], t["city"])
            source = "pdf"
        except Exception as e:  # kaputte PDFs kommen vor
            print(f"   ⚠️ PDF nicht lesbar ({t['name']}): {e}")
    entry = dict(result or {}, source=source if result else "none", checked=dt.date.today().isoformat())
    cache[key] = entry
    return entry


# ==========================================
# 4. KALENDER BAUEN
# ==========================================
def format_location(t, with_hall=True):
    a = t["address"]
    if a.get("source") != "none":
        plz, city = a.get("plz") or t["plz"], a.get("city") or t["city"]
        parts = [a.get("hall", "") if with_hall else "", a.get("street", ""), f"{plz} {city}".strip()]
    else:
        parts = [f'{t["plz"]} {t["city"]}'.strip()]
    seen, out = set(), []
    for p in parts:
        p = re.sub(r"\s*\[[^\]]*\]", "", p).strip(" ,")   # Hallen-Codes wie "[08-0035]" entfernen
        if p and p.lower() not in seen:
            seen.add(p.lower())
            out.append(p)
    return ", ".join(out) or "Ort noch offen"


def overlaps(a, b):
    return a["start"] <= b["end"] and b["start"] <= a["end"]


def assign_feeds(tournaments):
    feed_events = {f["id"]: [] for f in FEEDS}
    for f in FEEDS:
        for t in tournaments:
            if t["org"] in f["orgs"] and t["ages"] & set(f["ages"]):
                feed_events[f["id"]].append(t)
    # Überschneidungen innerhalb einer Gruppe (z. B. "mein") markieren
    for f in FEEDS:
        if "group" not in f:
            continue
        higher = [g for g in FEEDS if g.get("group") == f["group"] and g["prio"] < f["prio"]]
        for t in feed_events[f["id"]]:
            clashes = [o for g in higher for o in feed_events[g["id"]] if overlaps(t, o) and o is not t]
            t.setdefault("clashes", {})[f["id"]] = [o["name"] for o in clashes]
    return feed_events


def title_for(t, feed):
    ages = [a for a in AGE_COLS if a in t["ages"] and a in feed["ages"]]
    icon = ("🏸" if t["category"] == "Freizeitturnier" else
            "🥇" if "Meisterschaft" in t["type"] else "📋" if "Rangliste" in t["type"] else "🏸")
    warn = "⚠️ " if t.get("clashes", {}).get(feed["id"]) else ""
    return f'{warn}{icon} [{"/".join(ages)}] {t["name"]}'


def description_for(t, feed):
    a = t["address"]
    lines = []
    clashes = t.get("clashes", {}).get(feed["id"])
    if clashes:
        lines += ["⚠️ Überschneidung mit:"] + [f"• {c}" for c in clashes] + [""]
    if a.get("hall"):
        lines.append(f'Halle: {a["hall"]}')
    lines.append(f"Adresse: {format_location(t, with_hall=False)}")
    if a.get("source") == "none":
        lines.append("(Keine genaue Hallenadresse gefunden – bitte Ausschreibung prüfen.)")
    lines.append("")
    if t["also"]:
        lines += ["Gleichzeitig ausgeschrieben als:"] + [f"• {n}" for n in t["also"]] + [""]
    if t["deadline"]:
        lines.append(f'Meldeschluss: {t["deadline"]}')
    lines.append(f'{t["type"]} · {t["category"]} · Veranstalter {t["org"]}')
    lines.append("")
    lines.append("Disziplinen:")
    lines += [f"  {ak}: {d}" for ak, d in t["disciplines"].items()]
    lines.append("")
    lines.append("⏰ Startzeit bitte der Ausschreibung entnehmen.")
    if t["turnier_link"]:
        lines.append(f'turnier.de: {t["turnier_link"]}')
    if t["pdf_link"]:
        lines.append(f'Ausschreibung (PDF): {t["pdf_link"]}')
    if t["info_link"]:
        lines.append(f'Ausschreibung: {t["info_link"]}')
    return "\n".join(lines)


def uid_for(t):
    base = t["turnier_guid"] or hashlib.md5(f'{t["name"]}|{t["start"]}'.encode()).hexdigest()
    return f"{base.lower()}@badminton-kalender"


def new_calendar(name):
    cal = Calendar()
    cal.add("prodid", "-//badminton-kalender//DE")
    cal.add("version", "2.0")
    cal.add("calscale", "GREGORIAN")
    cal.add("x-wr-calname", name)
    cal.add("x-wr-timezone", "Europe/Berlin")
    cal.add("refresh-interval", dt.timedelta(hours=12), parameters={"VALUE": "DURATION"})
    cal.add("x-published-ttl", "PT12H")
    return cal


def parse_date(s):
    try:
        return dt.datetime.strptime(s, "%d.%m.%Y").date()
    except ValueError:
        return None


def date_span(t):
    wd = ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"]
    s, e = t["start"], t["end"]
    if s == e:
        return f"{wd[s.weekday()]} {s:%d.%m.%Y}"
    return f"{wd[s.weekday()]} {s:%d.%m.} – {wd[e.weekday()]} {e:%d.%m.%Y}"


def write_deadline_ics(dfeed, feed_events, now):
    """Ein Termin pro Turnier am Tag des Meldeschlusses, mit Erinnerung REMINDER_DAYS vorher."""
    feeds_by_id = {f["id"]: f for f in FEEDS}
    seen, items = set(), []
    for src in dfeed["sources"]:
        for t in feed_events[src]:
            if id(t) not in seen and parse_date(t["deadline"]):
                seen.add(id(t))
                items.append((t, feeds_by_id[src]))
    cal = new_calendar(dfeed["name"])
    wd = ["Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag", "Sonntag"]
    for t, src in sorted(items, key=lambda x: parse_date(x[0]["deadline"])):
        deadline = parse_date(t["deadline"])
        ages = [a for a in AGE_COLS if a in t["ages"] and a in src["ages"]]
        lines = [
            f"📝 Meldeschluss: {wd[deadline.weekday()]}, {deadline:%d.%m.%Y}",
            "",
            f'Turnier: {t["name"]}',
            f"Termin: {date_span(t)}",
            f'Altersklassen: {"/".join(ages)}',
        ]
        if t["address"].get("hall"):
            lines.append(f'Halle: {t["address"]["hall"]}')
        lines.append(f"Adresse: {format_location(t, with_hall=False)}")
        lines.append(f'Kalender: {src["name"]}')
        lines.append("")
        if t["turnier_link"]:
            lines.append(f'Melden auf turnier.de: {t["turnier_link"]}')
        if t["pdf_link"]:
            lines.append(f'Ausschreibung (PDF): {t["pdf_link"]}')
        if t["info_link"]:
            lines.append(f'Ausschreibung: {t["info_link"]}')

        ev = Event()
        ev.add("uid", "meldeschluss-" + uid_for(t))
        ev.add("dtstamp", now)
        ev.add("dtstart", deadline)
        ev.add("dtend", deadline + dt.timedelta(days=1))
        ev.add("summary", f'📝 Meldeschluss: [{"/".join(ages)}] {t["name"]}')
        ev.add("location", format_location(t))
        ev.add("description", "\n".join(lines))
        if t["turnier_link"] or t["pdf_link"]:
            ev.add("url", t["turnier_link"] or t["pdf_link"])
        ev.add("transp", "TRANSPARENT")
        # Ganztagstermine beginnen um 0:00 -> 5 Tage vorher um 9:00 = -(4 Tage + 15 Stunden)
        alarm = Alarm()
        alarm.add("action", "DISPLAY")
        alarm.add("description", f'Meldeschluss in {REMINDER_DAYS} Tagen ({deadline:%d.%m.}): {t["name"]}')
        alarm.add("trigger", dt.datetime.combine(dt.date(2000, 1, 1), REMINDER_TIME)
                  - dt.datetime(2000, 1, 1) - dt.timedelta(days=REMINDER_DAYS))
        ev.add_component(alarm)
        cal.add_component(ev)
    (OUT_DIR / f'{dfeed["id"]}.ics').write_bytes(cal.to_ical())
    return len(items)


def write_ics(feed, events, now):
    cal = new_calendar(feed["name"])
    for t in sorted(events, key=lambda e: e["start"]):
        ev = Event()
        ev.add("uid", uid_for(t))
        ev.add("dtstamp", now)
        ev.add("dtstart", t["start"])                         # Ganztags (VALUE=DATE)
        ev.add("dtend", t["end"] + dt.timedelta(days=1))      # Ende ist bei Ganztagsterminen exklusiv
        ev.add("summary", title_for(t, feed))
        ev.add("location", format_location(t))
        ev.add("description", description_for(t, feed))
        if t["turnier_link"] or t["pdf_link"]:
            ev.add("url", t["turnier_link"] or t["pdf_link"])
        ev.add("transp", "TRANSPARENT")                       # blockiert keine Zeit im Kalender
        cal.add_component(ev)
    (OUT_DIR / f'{feed["id"]}.ics').write_bytes(cal.to_ical())


def write_json(feed_events, now):
    by_uid = {}
    for f in FEEDS:
        for t in feed_events[f["id"]]:
            uid = uid_for(t)
            e = by_uid.setdefault(uid, {
                "id": uid, "name": t["name"], "start": t["start"].isoformat(),
                "end": (t["end"] + dt.timedelta(days=1)).isoformat(),
                "type": t["type"], "category": t["category"], "org": t["org"],
                "deadline": t["deadline"], "ages": [a for a in AGE_COLS if a in t["ages"]],
                "disciplines": t["disciplines"], "also": t["also"],
                "hall": re.sub(r"\s*\[[^\]]*\]", "", t["address"].get("hall", "")),
                "address": format_location(t, with_hall=False),
                "location": format_location(t),
                "address_exact": t["address"].get("source") != "none",
                "maps": "https://www.google.com/maps/search/?api=1&query=" + quote(format_location(t)),
                "links": {k: v for k, v in [("turnier.de", t["turnier_link"]), ("PDF", t["pdf_link"]),
                                            ("Ausschreibung", t["info_link"])] if v},
                "feeds": {},
            })
            e["feeds"][f["id"]] = {"title": title_for(t, f), "clashes": t.get("clashes", {}).get(f["id"], [])}
    data = {"generated": now.isoformat(timespec="minutes"),
            "feeds": [{"id": f["id"], "name": f["name"]} for f in FEEDS],
            "deadline_feeds": [{"id": d["id"], "name": d["name"], "sources": d["sources"]} for d in DEADLINE_FEEDS],
            "events": sorted(by_uid.values(), key=lambda e: e["start"])}
    (OUT_DIR / "events.json").write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


# ==========================================
# 5. HAUPTPROGRAMM
# ==========================================
def main():
    refresh = "--refresh" in sys.argv
    tournaments = load_tournaments()
    wanted_orgs = {o for f in FEEDS for o in f["orgs"]}
    cutoff = dt.date.today() - dt.timedelta(days=KEEP_PAST_DAYS)
    tournaments = [t for t in tournaments if t["org"] in wanted_orgs and t["end"] >= cutoff]
    print(f"🔍 {len(tournaments)} Turniere bei {', '.join(sorted(wanted_orgs))}")

    cache = json.loads(CACHE_FILE.read_text(encoding="utf-8")) if CACHE_FILE.exists() else {}
    print("🏠 Suche Hallenadressen ...")
    for i, t in enumerate(tournaments, 1):
        t["address"] = find_address(t, cache, refresh)
        if i % 25 == 0:
            print(f"   {i}/{len(tournaments)}")
    CACHE_FILE.parent.mkdir(exist_ok=True)
    CACHE_FILE.write_text(json.dumps(cache, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")

    sources = pd.Series([t["address"]["source"] for t in tournaments]).value_counts().to_dict()
    print(f"   Adressquellen: {sources}")

    feed_events = assign_feeds(tournaments)
    OUT_DIR.mkdir(exist_ok=True)
    now = dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
    for f in FEEDS:
        write_ics(f, feed_events[f["id"]], now)
        n_clash = sum(bool(t.get("clashes", {}).get(f["id"])) for t in feed_events[f["id"]])
        extra = f", davon {n_clash} mit Überschneidung" if "group" in f and f["prio"] > 1 else ""
        print(f'📅 {f["id"]}.ics: {len(feed_events[f["id"]])} Termine{extra}')
    for d in DEADLINE_FEEDS:
        print(f'📝 {d["id"]}.ics: {write_deadline_ics(d, feed_events, now)} Meldeschlüsse')
    write_json(feed_events, now)
    print("✅ Fertig. Ausgabe in public/")


if __name__ == "__main__":
    main()
