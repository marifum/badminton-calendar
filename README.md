# 🏸 Badminton Turnier-Kalender Sync

Dieses Repository enthält ein Python-Skript, das vollautomatisch Badminton-Turniere für ausgewählte Landesverbände (THÜ, GRM, DBV) ausliest, filtert, aufbereitet und in einen öffentlichen Google Kalender hochlädt. 

## ✨ Features
- **CSV-Parsing & Filterung:** Lädt die offiziellen Turnierdaten herunter, filtert nach Relevanz (Ranglisten/Meisterschaften) und prüft auf E/J-Überschneidungen auf den Tag genau.
- **Smartes Web-Scraping (Playwright):** Umgeht automatisiert Cookie-Banner und sucht auf den Webseiten der Veranstalter nach dem exakten Hallennamen und der Adresse, um sie sauber für Google Maps aufzubereiten.
- **Kalender-Formatierung:** Legt die Events als übersichtliche Ganztagstermine an. Altersklassen und Disziplinen werden im Titel und in der Beschreibung mit Farbcodes/Emojis (🟢 Jugend, 🟣 Erwachsene) dargestellt.
- **Vollautomatisch (CI/CD):** Das Skript läuft völlig autonom jeden 1. des Monats um 04:00 Uhr via GitHub Actions.

## 🛠️ Verwendete Technologien
- **Python 3.10**
- **Playwright:** Für das Ausführen von JavaScript und Extrahieren dynamischer Webseiten-Inhalte.
- **Google Calendar API v3:** Zum Anlegen und Aktualisieren der Termine.
- **Pandas:** Für die Datenverarbeitung der CSV-Listen.
- **GitHub Actions:** Für das serverseitige, monatliche Ausführen des Skripts.

## 🔒 Wichtiger Hinweis zu Zugangsdaten
Damit das Skript funktioniert, benötigt es zwei Dateien, die aus Sicherheitsgründen **nicht** in diesem Repository hochgeladen wurden (via `.gitignore`):
1. `credentials.json` (Der Google Service Account Key)
2. `cookie_state.json` (Der gespeicherte Browser-State zur Umgehung von Captchas/Cookie-Bannern)

*Diese Dateien sind sicher als "Repository Secrets" in den GitHub Settings hinterlegt und werden während des Action-Workflows dynamisch generiert.*
