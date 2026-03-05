import io
import time
import hashlib
import requests
import pandas as pd
from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from playwright.sync_api import sync_playwright
import os

# ==========================================
# 1. KONFIGURATION
# ==========================================
CSV_URL = "https://turniere.badminton.de/download?name=&year=2026&remaining=remaining&colortype=&jws=0&form%5Bsearch%5D=1&federation%5B%5D=70&federation%5B%5D=91&federation%5B%5D=86&federation%5B%5D=87&federation%5B%5D=88&agegroup%5B%5D=U9&agegroup%5B%5D=U11&agegroup%5B%5D=U13&agegroup%5B%5D=U15&agegroup%5B%5D=U17&agegroup%5B%5D=U19&agegroup%5B%5D=U22&agegroup%5B%5D=O19&category%5B%5D=79&category%5B%5D=80&category%5B%5D=81&category%5B%5D=82&category%5B%5D=83&category%5B%5D=108&category%5B%5D=107&category%5B%5D=106&category%5B%5D=104&category%5B%5D=97&category%5B%5D=102&category%5B%5D=92&category%5B%5D=98&category%5B%5D=93&category%5B%5D=87&category%5B%5D=95&category%5B%5D=91&category%5B%5D=88&category%5B%5D=103&category%5B%5D=94&category%5B%5D=84&category%5B%5D=86&category%5B%5D=100&category%5B%5D=89&category%5B%5D=85&discipline%5B%5D=Einzel&discipline%5B%5D=Doppel&discipline%5B%5D=Mixed" # Hier deine komplette CSV-URL einfügen
CALENDAR_ID = "018e97dc2b7e7735dccf157d8fdb1a0b04f67939240620bd111ca5639ec0fd16@group.calendar.google.com"
CREDENTIALS_FILE = "credentials.json"

# ==========================================
# 2. HILFSFUNKTIONEN
# ==========================================
def get_ej_type(row):
    """Prüft anhand der Altersklassen, ob es sich um E (Erwachsene) und/oder J (Jugend) handelt."""
    e_cols = ['AK_U22', 'AK_O19', 'AK_O35']
    j_cols = ['AK_U9', 'AK_U11', 'AK_U13', 'AK_U15', 'AK_U17', 'AK_U19']
    
    has_e = any(pd.notna(row[col]) and str(row[col]).strip() for col in e_cols if col in row)
    has_j = any(pd.notna(row[col]) and str(row[col]).strip() for col in j_cols if col in row)
    return has_e, has_j

def scrape_address_playwright(page, url, plz_raw, ort_raw):
    """Sucht nach Adresse und Halle, klickt automatisch US/DE-Cookie-Banner weg."""
    
    # 1. Fallback-Adresse bereinigen
    plz = str(plz_raw).split('.')[0].strip() if pd.notna(plz_raw) else ""
    if plz.lower() == 'nan' or plz == 'none': plz = ""
    ort = str(ort_raw).strip() if pd.notna(ort_raw) else ""
    if ort.lower() == 'nan' or ort == 'none': ort = ""
    fallback_addr = f"{plz} {ort}".strip() if f"{plz} {ort}".strip() else "Ort unbekannt"
    
    if pd.isna(url) or not str(url).startswith('http'):
        return fallback_addr, ""
    
    try:
        # Dem Server 30 Sekunden Zeit geben, die Grundseite zu laden
        page.goto(url, wait_until="domcontentloaded", timeout=30000)
        
        # --- DER SERVER-COOKIE-KLICKER ---
        try:
            # Nutzt jetzt die exakte HTML-Klasse (.js-accept-basic) für den US-Server
            # plus unsere alten Fallbacks für deutsche Text-Versionen
            cookie_btn = page.locator(".js-accept-basic, button:has-text('Zustimmen'), button:has-text('Akzeptieren'), button:has-text('Alle akzeptieren'), button:has-text('Accept')").first
            cookie_btn.click(timeout=3000)
            time.sleep(1.5) # Etwas mehr Zeit für den Server zum Nachladen geben
        except Exception:
            pass # Kein Banner da, alles bestens!
        
        # --- ADRESSE SUCHEN ---
        # Wir geben dem Server maximal 15 Sekunden Zeit, das Adressfeld zu laden
        page.wait_for_selector('.h-card', timeout=15000)
        
        hall_name = ""
        block = page.locator('.media__content').filter(has=page.locator('.h-card'))
        if block.count() > 0 and block.locator('.media__title').count() > 0:
            hall_name = block.locator('.media__title').first.inner_text().strip()

        card = page.locator('.h-card').first
        street = card.locator('.p-street-address').first.inner_text().strip() if card.locator('.p-street-address').count() > 0 else ""
        zip_code = card.locator('.p-postal-code').first.inner_text().strip() if card.locator('.p-postal-code').count() > 0 else ""
        city = card.locator('.p-locality').first.inner_text().strip() if card.locator('.p-locality').count() > 0 else ""
        
        # Schneidet hässliche Zusätze wie "[01-0551]" ab
        if "[" in city and "]" in city:
            city = city.split("[")[0].strip()
                
        # Prüfen auf typische Hallen-Wörter im Straßenfeld (Faulheit der Veranstalter abfangen)
        if not hall_name and street:
            if any(kw in street.lower() for kw in ['halle', 'schule', 'sph', 'arena', 'gymnasium']):
                hall_name = street 
                street = ""        
                
        # Puzzleteile intelligent zusammenfügen
        adress_teile = []
        if street and street.lower() != hall_name.lower():
            adress_teile.append(street)
            
        plz_ort = f"{zip_code} {city}".strip()
        if plz_ort:
            adress_teile.append(plz_ort)
            
        location_str = ", ".join(adress_teile) if adress_teile else fallback_addr
            
        return location_str, hall_name
            
    except Exception:
        # Wenn auch nach 15 Sekunden keine Adresse gefunden wurde (weil der Veranstalter 
        # keine auf der Webseite eingetragen hat), nutzen wir lautlos den CSV-Fallback.
        return fallback_addr, ""


# ==========================================
# 3. HAUPTLOGIK & GOOGLE UPLOAD
# ==========================================
def main():
    print("📥 Lade CSV herunter...")
    response = requests.get(CSV_URL)
    response.encoding = 'utf-8'
    
    # CSV einlesen
    df = pd.read_csv(io.StringIO(response.text), sep=';')
    
    # Datumsformat für den Kalender (YYYY-MM-DD) vorbereiten
    df['Start-Datum'] = pd.to_datetime(df['Start-Datum'], format='%d.%m.%Y').dt.strftime('%Y-%m-%d')
    df['End-Datum'] = pd.to_datetime(df['End-Datum'], format='%d.%m.%Y').dt.strftime('%Y-%m-%d')

    print("🔍 Filtere und prüfe Überschneidungen...")
    prio_orgs = ['THÜ', 'GRM', 'DBV']
    sec_orgs = ['SAC', 'SAH']
    
    prio_df = df[df['Veranstalter'].isin(prio_orgs)]
    sec_df = df[df['Veranstalter'].isin(sec_orgs)]
    
    valid_sec_events = []
    
    # Check Überschneidungen für SAC/SAH Turniere
    for _, sec_row in sec_df.iterrows():
        if str(sec_row.get('Kategorie', '')) not in ['C1-Level', 'C2-Level']:
            continue
            
        sec_e, sec_j = get_ej_type(sec_row)
        conflict = False
        
        for _, prio_row in prio_df.iterrows():
            if sec_row['Start-Datum'] == prio_row['Start-Datum'] and sec_row['End-Datum'] == prio_row['End-Datum']:
                prio_e, prio_j = get_ej_type(prio_row)
                if (sec_e and prio_e) or (sec_j and prio_j):
                    conflict = True
                    break
                    
        if not conflict:
            valid_sec_events.append(sec_row)

    # Zusammenführen
    if valid_sec_events:
        final_df = pd.concat([prio_df, pd.DataFrame(valid_sec_events)]).drop_duplicates()
    else:
        final_df = prio_df.copy()
    
    print(f"✅ {len(final_df)} Turniere stehen auf dem Plan. Verbinde mit Google Calendar...")

    # Google Calendar API Init
    creds = service_account.Credentials.from_service_account_file(
        CREDENTIALS_FILE, scopes=['https://www.googleapis.com/auth/calendar']
    )
    service = build('calendar', 'v3', credentials=creds)

    all_ak_cols = ['AK_U9', 'AK_U11', 'AK_U13', 'AK_U15', 'AK_U17', 'AK_U19', 'AK_U22', 'AK_O19', 'AK_O35']
    
    # ==========================================
    # START PLAYWRIGHT SCRAPING & UPLOAD LOOP
    # ==========================================
    print("🌐 Starte unsichtbaren Browser für den Adress-Download...")
    
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True) # Läuft wieder unsichtbar!
        
        # 🍪 WICHTIG: Wir laden die gespeicherten Cookies!
        if os.path.exists("badminton_cal\\cookie_state.json"):
            context = browser.new_context(storage_state="badminton_cal\\cookie_state.json")
        else:
            print("⚠️ Warnung: 'cookie_state.json' fehlt! Das Banner könnte blockieren.")
            context = browser.new_context()
            
        page = context.new_page()

        for idx, row in final_df.iterrows():
            # 1. Adresse scrapen (Entpackt location und hall_name)
            location, hall_name = scrape_address_playwright(page, row.get('Turnier-Link'), row.get('Postleitzahl'), row.get('Ort'))
            
                        # 2. Farb-Logik & Emoji-Punkte für die öffentliche Ansicht
            has_e, has_j = get_ej_type(row)
            if has_e and has_j:
                color_id = "8"   # Gelb im privaten Google Kalender
                color_emoji = "⚪" # Gelber Punkt für die Website
            elif has_e:
                color_id = "3"   # Lila im privaten Google Kalender
                color_emoji = "🟣" # Lila Punkt für die Website
            elif has_j:
                color_id = "10"  # Grün im privaten Google Kalender
                color_emoji = "🟢" # Grüner Punkt für die Website
            else:
                color_id = "8"
                color_emoji = "⚪"
            
            # 3. Neuer Titel (Mit Farb-Punkt ganz vorne!)
            turnierart = str(row.get('Turnierart', ''))
            emoji = "📋" if "Rangliste" in turnierart else "🥇" if "Meisterschaft" in turnierart else "🏸"
            
            active_aks = [col.replace('AK_', '') for col in all_ak_cols if pd.notna(row.get(col)) and str(row.get(col)).strip()]
            ak_str = "/".join(active_aks)
            ak_part = f"[{ak_str}] " if ak_str else ""
            
            # Der Titel beginnt jetzt immer mit dem farbigen Punkt!
            title = f"{color_emoji} {ak_part}{emoji} {row.get('Name', 'Unbekanntes Turnier')}".strip()


            # 4. Description (Details) zusammenbauen
            desc = ""
            
            # NEU: Startzeit-Hinweis einfügen, wenn Link vorhanden ist
            if pd.notna(row.get('Turnier-Link')) or pd.notna(row.get('Ausschreibung-Link')):
                desc += "⚠️ Startzeit bitte der Turnier Website oder der Ausschreibung entnehmen!\n\n"
            
            if hall_name:
                desc += f"Halle:\n{hall_name}\n\n"
                
            if pd.notna(row.get('Turnier-Link')):
                desc += f"Turnierlink:\n{row['Turnier-Link']}\n\n"
            if pd.notna(row.get('Ausschreibung-Link')):
                desc += f"Ausschreibung:\n{row['Ausschreibung-Link']}\n\n"
                
            desc += "Disziplinen:\n"
            for col in all_ak_cols:
                if pd.notna(row.get(col)) and str(row.get(col)).strip():
                    desc += f"{col.replace('AK_', '')}: {str(row[col]).strip()}\n"

            # 5. Google Event-ID generieren 
            unique_string = f"{row.get('Name', '')}_{row['Start-Datum']}"
            safe_id = hashlib.md5(unique_string.encode('utf-8')).hexdigest()
            event_id = f"turnier{safe_id}"

            # NEU: Ganztagstermine berechnen (Enddatum + 1 Tag für Google API)
            start_str = row['Start-Datum']
            end_date_obj = pd.to_datetime(row['End-Datum']) + pd.Timedelta(days=1)
            end_str = end_date_obj.strftime('%Y-%m-%d')

            # 6. Event Objekt (Mit 'date' statt 'dateTime' für Ganztag)
            event_body = {
                'id': event_id,
                'summary': title,
                'colorId': color_id,
                'location': location,
                'description': desc.strip(),
                'start': {
                    'date': start_str,
                },
                'end': {
                    'date': end_str,
                }
            }

            # 6. Upsert an die API senden (Update, falls vorhanden; Insert, falls neu)
            try:
                service.events().update(calendarId=CALENDAR_ID, eventId=event_id, body=event_body).execute()
                print(f"🔄 Aktualisiert: {title}")
            except Exception:
                try:
                    service.events().insert(calendarId=CALENDAR_ID, body=event_body).execute()
                    print(f"➕ Hinzugefügt: {title}")
                except Exception as insert_e:
                    print(f"❌ Fehler beim Eintragen von {title}: {insert_e}")

        # Browser am Ende wieder sauber schließen
        browser.close()

    print("\n🎉 Fertig! Alle Turniere sind vollständig mit Adressen synchronisiert.")

if __name__ == '__main__':
    main()




