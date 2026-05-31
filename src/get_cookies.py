# src/casigua_scraper/get_cookies.py
"""
Abre un navegador REAL para que te loguees en Facebook.
Guarda las cookies para que el scraper las use después.
"""

from playwright.sync_api import sync_playwright
import json
import os

import sys

account_name = sys.argv[1] if len(sys.argv) > 1 else "default"
output_file = f"data/cookies/{account_name}.json"
os.makedirs("data/cookies", exist_ok=True)


os.makedirs("data", exist_ok=True)

print("""
╔══════════════════════════════════════════════════════════╗
║  OBTENER COOKIES DE FACEBOOK                            ║
╠══════════════════════════════════════════════════════════╣
║                                                          ║
║  Se abrirá un navegador.                                 ║
║  1. Logueate en Facebook normalmente                     ║
║  2. Asegúrate de ser MIEMBRO del grupo que quieres       ║
║  3. Cuando estés logueado, volvé a esta terminal         ║
║  4. Presioná ENTER                                       ║
║                                                          ║
╚══════════════════════════════════════════════════════════╝
""")

with sync_playwright() as p:
    browser = p.chromium.launch(headless=False)
    context = browser.new_context(
        viewport={"width": 1280, "height": 800},
        locale='es-VE',
        timezone_id='America/Caracas',
    )
    page = context.new_page()
    page.goto("https://www.facebook.com")

    input("\n✅ ¿Ya te logueaste? Presioná ENTER para guardar cookies...")

    cookies = context.cookies()

    with open("data/fb_cookies.json", "w") as f:
        json.dump(cookies, f, indent=2)

    print(f"\n🍪 {len(cookies)} cookies guardadas en data/fb_cookies.json")
    print("🔒 Cerrando navegador...")

    browser.close()

print("\n✅ Listo. Ahora podés correr el scraper.")
