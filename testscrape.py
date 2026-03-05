from playwright.sync_api import sync_playwright

def save_cookie_state():
    print("🚀 Starte das einmalige Cookie-Setup...")
    print("Es öffnet sich gleich ein Browser. Bitte klicke einfach auf 'Akzeptieren'!")
    
    with sync_playwright() as p:
        # Browser SICHTBAR starten
        browser = p.chromium.launch(headless=False)
        context = browser.new_context()
        page = context.new_page()

        # Wir gehen auf die Hauptseite
        page.goto("https://dbv.turnier.de/", timeout=20000)
        
        print("\n👉 DU BIST DRAN: Klicke jetzt im Browser auf das Cookie-Banner!")
        print("⏳ Du hast 15 Sekunden Zeit...")
        
        # Das Skript wartet 15 Sekunden, damit du in Ruhe klicken kannst
        page.wait_for_timeout(15000)
        
        # WICHTIG: Hier speichert Playwright alles (Cookies, Banner-Zustimmung etc.) in eine Datei!
        context.storage_state(path="cookie_state.json")
        
        print("\n✅ PERFEKT! Deine Zustimmung wurde in 'cookie_state.json' gespeichert.")
        print("Das Hauptskript wird ab jetzt nie wieder ein Banner sehen!")
        browser.close()

if __name__ == "__main__":
    save_cookie_state()
