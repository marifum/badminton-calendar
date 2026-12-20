# 🏸 Badminton-Turnierkalender

Erzeugt aus den offiziellen DBV-Turnierdaten ([turniere.badminton.de](https://turniere.badminton.de)) abonnierbare Kalender mit **Hallenadressen** und **Meldeschluss-Erinnerungen**, dazu eine Kalenderseite zum Einbetten in die Vereinswebsite.

Alles läuft automatisch über GitHub Actions und wird über GitHub Pages veröffentlicht:
**https://marifum.github.io/badminton-calendar/**

## 📅 Die Kalender

| Kalender | Datei | Inhalt |
|---|---|---|
| Mein Kalender – Sachsen (Prio) | `mein-sachsen.ics` | O19, Veranstalter Sachsen |
| Mein Kalender – Thüringen | `mein-thueringen.ics` | O19, Veranstalter Thüringen |
| Mein Kalender – Info | `mein-info.ics` | O19, Gruppe Süd-Ost, Sachsen-Anhalt, Bayern, DBV |
| Verein – Erwachsene | `verein-erwachsene.ics` | Thüringen, U22 / O19 / O35 |
| Verein – Jugend | `verein-jugend.ics` | Thüringen, U9 – U19 |
| Meldeschlüsse – Mein Kalender | `meldeschluss-mein.ics` | Meldeschlüsse aller drei „Mein“-Kalender |
| Meldeschlüsse – Verein Erwachsene | `meldeschluss-verein-erwachsene.ics` | Meldeschlüsse Verein Erwachsene |
| Meldeschlüsse – Verein Jugend | `meldeschluss-verein-jugend.ics` | Meldeschlüsse Verein Jugend |

**Abonnieren:** Adresse `https://marifum.github.io/badminton-calendar/<Datei>` in der Kalender-App als *Kalender-Abo* hinzufügen (nicht importieren), dann aktualisiert er sich automatisch. Die Kalenderseite hat dafür auch fertige Links.

**Was in den Terminen steht**
- Ganztagstermine, Titel mit Turnierart (📋 Rangliste, 🥇 Meisterschaft, 🏸 Freizeitturnier) und Altersklassen
- Ort = Halle + Adresse (direkt für die Navigation nutzbar), dazu Meldeschluss, Disziplinen und Links zu turnier.de und zur Ausschreibung
- ⚠️ in „Mein – Thüringen“ und „Mein – Info“: das Turnier überschneidet sich mit einem Turnier aus einem wichtigeren Kalender (Sachsen vor Thüringen vor Info)
- Meldeschluss-Kalender: ein Termin am Tag des Meldeschlusses, mit Erinnerung **5 Tage vorher um 9:00**

> **Hinweis zu Erinnerungen:** Google Kalender ignoriert Erinnerungen aus abonnierten Kalendern. Dort beim Meldeschluss-Kalender eine Standard-Benachrichtigung für ganztägige Termine einstellen. Auf dem iPhone in den Abo-Einstellungen „Erinnerungen entfernen“ ausschalten.

## 🌐 Einbinden in die Vereinswebsite (WordPress)

In WordPress einen Block **„Individuelles HTML“** einfügen und den Code aus [`wordpress-block.html`](wordpress-block.html) hineinkopieren. Dafür reicht die Rolle *Redakteur*, ein Plugin ist nicht nötig.

Welche Kalender angezeigt werden, steht in der Adresse hinter `feeds=`:

| Parameter | Wirkung |
|---|---|
| `feeds=verein-erwachsene,verein-jugend` | Kalender auswählen (Standard: alle Turnier-Kalender) |
| `feeds=…,meldeschluss-verein-jugend` | Meldeschlüsse zusätzlich als eigene Einträge anzeigen (nur wenn angegeben) |
| `view=month` | mit Monatsansicht starten (Standard: Liste) |
| `embed=1` | ohne Überschrift, für das Einbetten |

Die Kalenderseite lädt nichts von fremden Servern (keine Schriften, kein CDN, kein Google) und braucht daher keine Cookie-Einwilligung. Sie hat Liste, Monatsansicht, Suche, Route-Links, Abo-Links und eine **Druckansicht** (3 / 6 / 12 Monate als A4-Tabelle).

## ⚙️ So funktioniert es

[`build_feeds.py`](build_feeds.py):
1. Lädt die Turnierliste (CSV) und den ICS-Export von turniere.badminton.de für dieses und nächstes Jahr. Der ICS-Export wird nur gebraucht, weil nur dort die PDF-Links stehen.
2. Sucht für jedes Turnier die Halle:
   1. auf der turnier.de-Seite des Turniers,
   2. sonst in der PDF-Ausschreibung (Abschnitt „Spielort“ / „Austragungsort“),
   3. sonst PLZ und Ort aus der DBV-Liste.

   Ergebnisse werden in [`data/adressen.json`](data/adressen.json) gespeichert. Nicht gefundene Adressen werden nach 7 Tagen neu gesucht, gefundene alle 30 Tage aufgefrischt.
3. Schreibt die ICS-Dateien und `events.json` (für die Kalenderseite) nach [`public/`](public/).

Der Workflow [`.github/workflows/feeds.yml`](.github/workflows/feeds.yml) läuft **montags und donnerstags um 4:00 Uhr (UTC)**, außerdem bei Änderungen am Skript und von Hand über *Actions → Turnierkalender aktualisieren → Run workflow*. Er speichert Adressen und Kalender zurück ins Repo und veröffentlicht `public/` über GitHub Pages. Er braucht keine Secrets.

### Kalender anpassen

Oben in `build_feeds.py`:
- `FEEDS`: welche Kalender es gibt, welche Veranstalter (`SAC`, `THÜ`, `SAH`, `BAY`, `GRSO`, `DBV`) und welche Altersklassen hineinkommen
- `DEADLINE_FEEDS`: die Meldeschluss-Kalender und aus welchen Kalendern sie sich zusammensetzen
- `REMINDER_DAYS`, `REMINDER_TIME`: wann erinnert wird
- `FEDERATION_IDS`, `CATEGORY_IDS`: welche Landesverbände und Turnier-Level beim DBV abgefragt werden
- `KEEP_PAST_DAYS`: wie lange vergangene Turniere im Kalender bleiben

### Lokal ausführen

```bash
pip install -r requirements.txt
python build_feeds.py             # --refresh sucht alle Adressen neu
python -m http.server 8765 --directory public
```

Danach http://localhost:8765 öffnen. `public/einbettung-test.html` zeigt die Einbettung wie auf der Vereinsseite.

### Bekannte Eigenheiten der DBV-Daten
- Die Spalte für O35 ist in der DBV-Liste immer leer, O35 wird deshalb am Turniernamen erkannt.
- Manche Turniere stehen doppelt in der Liste (z. B. als Rangliste und als Freizeitturnier mit demselben turnier.de-Link). Sie werden zu einem Termin zusammengefasst.
- Berlin-Brandenburg trägt kaum Turniere beim DBV ein und ist deshalb nicht dabei.

## 🗄️ Altes System (Google Kalender)

[`sync.py`](sync.py) und [`.github/workflows/main.yml`](.github/workflows/main.yml) sind die frühere Lösung, die Turniere per Google Calendar API und Playwright in einen Google Kalender schreibt. Die Zugangsdaten dafür (`GOOGLE_CREDENTIALS`, `COOKIE_STATE`) liegen als verschlüsselte *Repository Secrets* in den GitHub-Einstellungen und sind nie im Repository gelandet. Das alte System wird durch die ICS-Kalender ersetzt.
