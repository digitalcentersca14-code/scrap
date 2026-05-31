# src/casigua_scraper/config.py
"""
Configuración de grupos y límites.
"""

import os
from dotenv import load_dotenv

load_dotenv()

# ═══════════════════════════════════════════════════════════
# LÍMITES
# ═══════════════════════════════════════════════════════════

MAX_POSTS_PER_GROUP = 150
MAX_GROUPS_PER_SESSION = 10
SCROLLS_PER_FEED = 80
COOKIES_FILE = "data/fb_cookies.json"
OUTPUT_FILE = "data/all_posts.json"


# ═══════════════════════════════════════════════════════════
# LEER GRUPOS DESDE .ENV
# ═══════════════════════════════════════════════════════════

# Nombres de los grupos (mismo orden que FB_GROUP_IDS en .env)
GROUP_NAMES = [
    "Casigua vende todo",
    "Casigua vende todo (2)",
    "Ventas Casigua El Cubo",
]

# Leer IDs desde .env y emparejar con nombres
_ids = os.getenv("FB_GROUP_IDS", "").split(",")
_ids = [gid.strip() for gid in _ids if gid.strip()]

GROUPS = []
for i, gid in enumerate(_ids):
    name = GROUP_NAMES[i] if i < len(GROUP_NAMES) \
        else f"Grupo {gid}"
    GROUPS.append({
        "id": gid,
        "name": name,
        "posts_per_run": MAX_POSTS_PER_GROUP,
    })


