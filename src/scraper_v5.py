# src/casigua_scraper/scraper_v5.py
"""
Casigua Market — Scraper v5 OPTIMIZADO
Scrapea múltiples grupos de Facebook con máxima velocidad.
"""

import json
import re
import os
import sys
import time
import random
import hashlib
from datetime import datetime, timedelta
from dataclasses import dataclass, field, asdict
from typing import Optional
from dotenv import load_dotenv
from config import (
    GROUPS, MAX_POSTS_PER_GROUP, MAX_GROUPS_PER_SESSION,
    SCROLLS_PER_FEED, COOKIES_FILE, OUTPUT_FILE,
)
from post_filter import validate_post
from db_insert_service import insert_post

load_dotenv()
sys.path.insert(0, os.path.dirname(__file__))

# ═══════════════════════════════════════════════════════════
# ANTI-DETECCIÓN: timing humano, fingerprint, mouse
# ═══════════════════════════════════════════════════════════

_LAST_MOUSE_X = 300
_LAST_MOUSE_Y = 300


def human_pause(mean: float = 2.0, min_p: float = 0.8, max_p: float = 8.0) -> float:
    """Pausa con distribución lognormal (imita tiempos humanos reales)."""
    sigma = 0.5
    pause = random.lognormvariate(sigma, sigma) * mean * 0.4
    return max(min_p, min(pause, max_p))


def random_mouse_move(page, x_range=(200, 1000), y_range=(200, 700)):
    """Mueve el ratón a una posición aleatoria con trayectoria natural."""
    global _LAST_MOUSE_X, _LAST_MOUSE_Y
    tx = random.randint(*x_range)
    ty = random.randint(*y_range)
    steps = random.randint(5, 15)
    for s in range(steps):
        t = (s + 1) / steps
        cx = int(_LAST_MOUSE_X + (tx - _LAST_MOUSE_X) * t + random.randint(-10, 10))
        cy = int(_LAST_MOUSE_Y + (ty - _LAST_MOUSE_Y) * t + random.randint(-10, 10))
        try:
            page.mouse.move(cx, cy)
        except Exception:
            pass
        time.sleep(random.uniform(0.01, 0.03))
    _LAST_MOUSE_X, _LAST_MOUSE_Y = tx, ty


STEALTH_INIT_SCRIPT = """
// ── Anti-detection navigator.webdriver ──
Object.defineProperty(navigator, 'webdriver', { get: () => undefined });

// ── Chrome runtime ──
window.chrome = {
    runtime: { onMessage: { addListener: () => {} } },
    loadTimes: () => {},
    csi: () => {},
    app: { isInstalled: false, InstallState: { DISABLED: 'disabled' }, RunningState: { RUNNING: 'running' } },
};

// ── Plugins ──
Object.defineProperty(navigator, 'plugins', {
    get: () => [
        { name: 'Chrome PDF Plugin', filename: 'internal-pdf-viewer' },
        { name: 'Chrome PDF Viewer', filename: 'mhjfbmdgcfjbbpaeojofohoefgiehjai' },
        { name: 'Native Client', filename: 'internal-nacl-plugin' },
    ],
});

// ── Lenguajes ──
Object.defineProperty(navigator, 'languages', { get: () => ['es-CO', 'es', 'en-US', 'en'] });

// ── WebGL vendor (evita fingerprinting por GPU) ──
const getParameter = WebGLRenderingContext.prototype.getParameter;
WebGLRenderingContext.prototype.getParameter = function(p) {
    if (p === 37445) return 'Intel Inc.';
    if (p === 37446) return 'Intel Iris OpenGL Engine';
    return getParameter.call(this, p);
};

// ── Canvas fingerprint (ruido mínimo) ──
const origToDataURL = HTMLCanvasElement.prototype.toDataURL;
HTMLCanvasElement.prototype.toDataURL = function(type) {
    const img = origToDataURL.call(this, type);
    if (this.width < 32 || this.height < 32) return img;
    return img.replace(/[a-zA-Z0-9+/]{100,}/, m => {
        if (m.length < 200) return m;
        const pos = Math.floor(Math.random() * m.length);
        return m.slice(0, pos) + (m[pos] === 'A' ? 'B' : 'A') + m.slice(pos + 1);
    });
};
"""


@dataclass
class Post:
    post_id: str = ""
    group_id: str = ""
    group_name: str = ""
    author: str = ""
    text: str = ""
    price: Optional[float] = None
    currency: str = ""
    price_raw: str = ""
    phone: str = ""
    phone_raw: str = ""
    images: list = field(default_factory=list)
    timestamp: str = ""
    scraped_at: str = ""
    likes: int = 0
    url: str = ""


# ═══════════════════════════════════════════════════════════
# DEDUPLICACIÓN
# ═══════════════════════════════════════════════════════════

DEDUP_FILE = "data/scraped_index.json"


def load_index() -> dict:
    if os.path.exists(DEDUP_FILE):
        with open(DEDUP_FILE, 'r') as f:
            return json.load(f)
    return {"post_ids": {}, "content_hashes": {},
            "stats": {"total_scraped": 0, "total_skipped": 0}}


def save_index(index: dict):
    os.makedirs("data", exist_ok=True)
    with open(DEDUP_FILE, 'w') as f:
        json.dump(index, f, indent=2, default=str)


def is_scraped(post_id: str, index: dict) -> bool:
    return post_id in index.get("post_ids", {})


def is_duplicate_content(text: str, index: dict) -> bool:
    if not text or len(text) < 20:
        return False
    h = hashlib.md5(text[:200].lower().strip().encode()).hexdigest()[:16]
    return h in index.get("content_hashes", {})


def mark_scraped(post_id: str, text: str, index: dict):
    now = datetime.now().isoformat()
    index.setdefault("post_ids", {})[post_id] = now
    if text and len(text) >= 20:
        h = hashlib.md5(text[:200].lower().strip().encode()).hexdigest()[:16]
        index.setdefault("content_hashes", {})[h] = now
    index.setdefault("stats", {})["total_scraped"] = \
        index["stats"].get("total_scraped", 0) + 1


def cleanup_old(index: dict, days: int = 30):
    cutoff = (datetime.now() - timedelta(days=days)).isoformat()
    b1 = len(index.get("post_ids", {}))
    b2 = len(index.get("content_hashes", {}))
    index["post_ids"] = {
        k: v for k, v in index.get("post_ids", {}).items() if v > cutoff
    }
    index["content_hashes"] = {
        k: v for k, v in index.get("content_hashes", {}).items() if v > cutoff
    }
    return (b1 - len(index["post_ids"])) + (b2 - len(index["content_hashes"]))


# ═══════════════════════════════════════════════════════════
# DETECTORES
# ═══════════════════════════════════════════════════════════

def detect_price(text: str) -> dict:
    if not text:
        return {"price": None, "currency": "", "raw": ""}
    m = re.search(r'\$\s?(\d{1,3}(?:\.\d{3})+)', text)
    if m:
        return {"price": float(m.group(1).replace('.', '')), "currency": "COP", "raw": m.group(0)}
    m = re.search(r'(\d+)\s*(millones?|mil)\s*[. ]?\s*(?:de\s*)?pesos?', text, re.IGNORECASE)
    if m:
        num = float(m.group(1))
        if 'millon' in m.group(2).lower():
            num *= 1_000_000
        elif 'mil' in m.group(2).lower():
            num *= 1_000
        return {"price": num, "currency": "COP", "raw": m.group(0)}
    m = re.search(r'(\d{4,})\s*pesos?', text, re.IGNORECASE)
    if m:
        return {"price": float(m.group(1)), "currency": "COP", "raw": m.group(0)}
    m = re.search(r'(\d+)\s*(?:lukas?|lucas?)', text, re.IGNORECASE)
    if m:
        return {"price": float(m.group(1)) * 1000, "currency": "COP", "raw": m.group(0)}
    m = re.search(r'(?:US\$|USD)\s?(\d+(?:[.,]\d{2})?)|(\d+(?:[.,]\d{2})?)\s*(?:d[oó]lares?|usd)', text, re.IGNORECASE)
    if m:
        num = m.group(1) or m.group(2)
        return {"price": float(num.replace(',', '.')), "currency": "USD", "raw": m.group(0)}
    m = re.search(r'\$\s?(\d+(?:[.,]\d{2})?)', text)
    if m:
        num = float(m.group(1).replace(',', '.'))
        return {"price": num, "currency": "USD" if num <= 500 else "COP", "raw": m.group(0)}
    m = re.search(r'(?:precio|valor|costo)\s*[:=]?\s*\$?\s?(\d[\d.,]*)', text, re.IGNORECASE)
    if m:
        num = float(m.group(1).replace('.', '').replace(',', ''))
        return {"price": num, "currency": "COP" if num >= 1000 else "USD", "raw": m.group(0)}
    return {"price": None, "currency": "", "raw": ""}


def detect_phone(text: str) -> dict:
    if not text:
        return {"phone": "", "raw": ""}
    patterns = [
        (r'(04(?:12|14|16|24|26)[-\s]?\d{3}[-\s]?\d{4})', 'VE'),
        (r'(\+58\s?4(?:12|14|16|24|26)[-\s]?\d{3}[-\s]?\d{4})', 'VE'),
        (r'(\+57\s?3\d{2}[-\s]?\d{3}[-\s]?\d{4})', 'CO'),
        (r'(?:^|\s)(3\d{2}[-\s]?\d{3}[-\s]?\d{4})(?:\s|$|\.)', 'CO'),
    ]
    for pattern, country in patterns:
        m = re.search(pattern, text)
        if m:
            raw = m.group(1).strip()
            clean = re.sub(r'[\s\-]', '', raw)
            if country == 'VE' and not clean.startswith('0'):
                clean = '0' + clean
            if country == 'CO' and not clean.startswith('+'):
                clean = '+57' + clean.lstrip('0')
            return {"phone": clean, "raw": raw}
    return {"phone": "", "raw": ""}


UI_STRINGS = {
    'Amigos', 'Recuerdos', 'Guardado', 'Grupos', 'Reels',
    'Marketplace', 'Feeds', 'Tus accesos directos',
    'Menú de Facebook', 'Ver todo', 'Notificaciones',
    'Foto de portada del grupo', 'Invitar',
    'Crear publicación', 'Escribe algo público...',
    'Fotos/vídeo', 'Sentimiento/actividad',
    'Escribe algo...', 'Publicación anónima',
    'Comentar como', 'Comentar', 'Me gusta', 'Compartir',
    'Guardar', 'Ocultar', 'Reportar', 'Ver más', 'Ver menos',
    'Responder', 'Escribe un comentario', 'Enviar', 'Publicar',
    'Like', 'Share', 'Comment', 'See more', 'See less',
    'Reply', 'Most relevant',
    'Me encanta', 'Me entristece', 'Me enoja', 'Me divierte',
    'Me asombra', 'Me importa',
    'Más relevantes', 'Todos los comentarios',
    'Cargando...', 'Grupo público',
    'Recordar contraseña', 'Crear chat en grupo',
    'La próxima vez que inicies sesión',
    'Tu publicación se compartió',
    'Este contenido no está disponible',
    'Haz clic en la foto de perfil',
    'comentaron esta foto', 'comentó esta foto',
    'compartió esta foto', 'reaccionó a tu publicación',
    'Los Mejores Servidores Dedicados',
    'Comienza gratis a vender en Shopify',
    'Install ChatGPT Desktop', 'ChatGPT Desktop',
}


def clean_text(text: str) -> str:
    lines = text.split('\n')
    clean = []
    for line in lines:
        s = line.strip()
        if not s or len(s) < 3:
            continue
        if s in UI_STRINGS:
            continue
        if s.startswith('https://') or s.startswith('http://'):
            continue
        if re.match(r'^\d+$', s):
            continue
        if re.match(r'^\d+\s*(min|hora|h|d|día|días|s|seg|m)\w*$', s, re.IGNORECASE):
            continue
        if re.search(r'\w+\s+y\s+\w+\s+comentaron', s):
            continue
        if re.search(r'\w+\s+comentó\s+esta\s+foto', s):
            continue
        s = re.sub(r'^No le[ií]da', '', s).strip()
        if s:
            clean.append(s)
    return '\n'.join(clean).strip()


# ═══════════════════════════════════════════════════════════
# EXTRAER IDs DEL FEED (optimizado: cada scroll extrae)
# ═══════════════════════════════════════════════════════════

def extract_all_post_ids(page) -> list[str]:
    return page.evaluate("""
        () => {
            const ids = new Set();
            const html = document.documentElement.innerHTML;
            const regex = /\\/posts\\/(\\d{10,})/g;
            let match;
            while ((match = regex.exec(html)) !== null) {
                ids.add(match[1]);
            }
            return Array.from(ids);
        }
    """)


# ═══════════════════════════════════════════════════════════
# EXTRAER POST — JAVASCRIPT (optimizado)
# ═══════════════════════════════════════════════════════════

def make_extract_js(post_id: str) -> str:
    return f"""
    () => {{
        const POST_ID = '{post_id}';
        const result = {{ author: '', post_text: '', images: [], timestamp: '', likes: 0 }};

        const postImages = new Set();
        for (const link of document.querySelectorAll('a[href*="set=pcb.' + POST_ID + '"], a[href*="set=gm.' + POST_ID + '"]')) {{
            const img = link.querySelector('img');
            if (img && img.src && (img.src.includes('scontent') || img.src.includes('fbcdn')) && !img.src.includes('rsrc.php'))
                postImages.add(img.src);
        }}
        if (postImages.size === 0) {{
            for (const img of document.querySelectorAll('img')) {{
                const src = img.src || '';
                if (!src.includes('scontent') && !src.includes('fbcdn')) continue;
                if (src.includes('rsrc.php') || src.includes('emoji') || src.includes('icon')) continue;
                const rect = img.getBoundingClientRect();
                if (rect.left < 150) continue;
                const w = img.naturalWidth || img.width || rect.width;
                if (w >= 200) postImages.add(src);
            }}
        }}
        result.images = Array.from(postImages).slice(0, 10);

        const imgEls = document.querySelectorAll('img');
        let firstPhotoTop = 9999;
        for (const img of imgEls) {{
            if (result.images.includes(img.src || '')) {{
                const rect = img.getBoundingClientRect();
                if (rect.top > 0 && rect.top < firstPhotoTop) firstPhotoTop = rect.top;
            }}
        }}

        const skipNames = new Set(['Casigua vende todo', 'Ver todo', 'Cargando...', 'Notificaciones', 'Invitar', 'Juan Lopez', 'Amigos', 'Recuerdos', 'Guardado', 'Grupos', 'Reels', 'Marketplace', 'Feeds']);
        let bestAuthor = '';
        let bestDist = 9999;
        for (const link of document.querySelectorAll('a')) {{
            const href = link.href || '';
            const text = link.textContent.trim();
            if (!(href.includes('/user/') || href.includes('profile.php'))) continue;
            if (text.length < 2 || text.length > 50 || /^\\d+$/.test(text) || skipNames.has(text)) continue;
            const rect = link.getBoundingClientRect();
            if (rect.left < 200 || rect.top < 0) continue;
            const dist = Math.abs(rect.top - firstPhotoTop);
            if (dist > 150) continue;
            if (rect.top <= firstPhotoTop && dist < bestDist) {{ bestDist = dist; bestAuthor = text; }}
        }}
        result.author = bestAuthor;

        const searchTop = bestDist < 9999 ? firstPhotoTop - bestDist - 10 : firstPhotoTop - 200;
        const searchBottom = firstPhotoTop;

        const uiPats = ['Recordar contraseña', 'Crear chat en grupo', 'Menú de Facebook', 'Escribe un comentario', 'Más relevantes', 'Todos los comentarios', 'Escribe algo...', 'Cargando...', 'Grupo público', 'Ver todo', 'Notificaciones', 'Crear publicación', 'Escribe algo público...', 'Fotos/vídeo', 'Sentimiento/actividad', 'Publicación anónima', 'La próxima vez', 'Tu publicación se compartió', 'Este contenido no está disponible', 'Haz clic en la foto de perfil', 'comentaron esta foto', 'comentó esta foto', 'compartió esta foto', 'reaccionó a tu publicación', 'Los Mejores Servidores Dedicados', 'Comienza gratis a vender en Shopify', 'Install ChatGPT Desktop', 'ChatGPT Desktop', 'Patrocinado', 'Sponsored'];
        const isAdOrUI = (t) => uiPats.some(p => t.startsWith(p) || t.includes(p)) || /\\w+\\s+y\\s+\\w+\\s+comentaron/.test(t) || /\\w+\\s+comentó\\s+esta\\s+foto/.test(t) || t.startsWith('http') || t.match(/^www\\./) || t.startsWith('[Puesto de Trabajo]') || t.startsWith('[Job') || t.match(/es el cumpleaños de/) || t.match(/^\\d+ personas? más$/) || t.startsWith('Tus sugerencias') || t.match(/\\|\\s*(Samsung|Apple|Nike|Coca|McDonald|Amazon|Google|Meta|Xiaomi|Huawei|LG|Sony|Toyota|Ford)/i);

        let bestText = '';
        let bestLen = 0;
        for (const el of document.querySelectorAll('div[dir="auto"], span[dir="auto"]')) {{
            const text = el.textContent.trim();
            if (text.length < 10 || isAdOrUI(text)) continue;
            const parentArt = el.closest('div[role="article"]');
            if (parentArt) {{
                const label = (parentArt.getAttribute('aria-label') || '').toLowerCase();
                if (label.includes('comentario') || label.includes('comment')) continue;
            }}
            const rect = el.getBoundingClientRect();
            if (rect.left < 150 || rect.top < 0) continue;
            if (rect.top >= searchTop && rect.top <= searchBottom && text.length > bestLen) {{
                bestLen = text.length;
                bestText = text;
            }}
        }}
        result.post_text = bestText;

        for (const link of document.querySelectorAll('a')) {{
            const text = link.textContent.trim();
            const rect = link.getBoundingClientRect();
            if (rect.left < 200 || rect.top < 0 || rect.top > firstPhotoTop + 200) continue;
            if (/^\\d+[mhd]$/i.test(text) || /^hace\\s+\\d+/i.test(text)) {{ result.timestamp = text; break; }}
        }}

        for (const span of document.querySelectorAll('span')) {{
            const aria = span.getAttribute('aria-label') || '';
            if (aria.includes('reaccion') || aria.includes('reaction')) {{
                const nm = aria.match(/(\\d+)/);
                if (nm) {{ result.likes = parseInt(nm[1]); break; }}
            }}
        }}

        return result;
    }}
    """


# ═══════════════════════════════════════════════════════════
# VISITAR POST (optimizado: sleeps reducidos, filtro una vez)
# ═══════════════════════════════════════════════════════════

def scrape_post(context, group_id: str, post_id: str) -> Optional[Post]:
    url = f"https://www.facebook.com/groups/{group_id}/posts/{post_id}"
    page = None

    for attempt in range(2):
        try:
            page = context.new_page()

            # Movimiento de ratón humano antes de cargar
            random_mouse_move(page)

            page.goto(url, wait_until='domcontentloaded', timeout=20000)
            time.sleep(human_pause(3.0, 1.5, 5.0))

            # Scroll ligero natural como si leyera
            random_mouse_move(page, (400, 800), (300, 500))
            page.mouse.wheel(0, random.randint(80, 250))
            time.sleep(human_pause(0.8, 0.3, 1.5))
            random_mouse_move(page, (500, 900), (200, 600))

            if 'login' in page.url.lower() and 'next=' in page.url:
                return None

            data = page.evaluate(make_extract_js(post_id))
            if not data:
                return None

            post_text = data.get('post_text', '')
            clean = clean_text(post_text)

            price = detect_price(clean)
            phone = detect_phone(clean)

            author = data.get('author', '') or ''
            if not author or len(author) < 2:
                author = 'Desconocido'

            if len(clean) < 3:
                clean = "(solo foto, sin texto)"

            images = data.get('images', [])

            return Post(
                post_id=post_id, group_id=group_id, author=author,
                text=clean, price=price["price"], currency=price["currency"],
                price_raw=price["raw"], phone=phone["phone"],
                phone_raw=phone["raw"], images=images,
                timestamp=data.get('timestamp', ''),
                scraped_at=datetime.now().isoformat(),
                likes=data.get('likes', 0), url=url,
            )

        except Exception as e:
            if attempt < 1:
                time.sleep(human_pause(2.0, 1.0, 3.0))
                continue
            print(f"      ⚠️ Error: {e}")
            return None
        finally:
            if page:
                try:
                    page.close()
                except Exception:
                    pass
    return None
# ═══════════════════════════════════════════════════════════
# SCRAPEAR UN GRUPO COMPLETO (optimizado)
# ═══════════════════════════════════════════════════════════

def scrape_group(context, group: dict, dedup_index: dict) -> list[Post]:
    group_id = group["id"]
    group_name = group["name"]
    max_posts = group.get("posts_per_run", MAX_POSTS_PER_GROUP)

    print(f"\n{'─' * 62}")
    print(f"  📋 GRUPO: {group_name}  🔗 {group_id}  🎯 {max_posts}")
    print(f"{'─' * 62}")

    # Cargar feed con mouse movement humano
    feed_page = context.new_page()
    random_mouse_move(feed_page)
    print(f"  🌐 Cargando feed...")
    feed_page.goto(
        f"https://www.facebook.com/groups/{group_id}",
        wait_until='domcontentloaded', timeout=30000,
    )
    time.sleep(human_pause(3.5, 2.0, 6.0))

    if 'login' in feed_page.url.lower():
        print(f"  ❌ Facebook pide login. Cookies expiradas.")
        feed_page.close()
        return []

    print(f"  📜 Scrolleando ({SCROLLS_PER_FEED} scrolls)...")
    all_ids = set()
    consecutive_no_new = 0

    for i in range(SCROLLS_PER_FEED):
        # Scroll natural: cantidad variable, a veces pausa de "lectura"
        scroll_amount = random.randint(300, 800) if i % 7 != 3 else random.randint(100, 250)
        feed_page.mouse.wheel(0, scroll_amount)
        time.sleep(human_pause(1.0, 0.5, 2.0))

        # A veces mover el ratón como leyendo
        if i % 4 == 0:
            random_mouse_move(feed_page, (200, 900), (150, 600))

        # Cada ~3 scrolls, extraer IDs
        if i % 3 == 0 or i == SCROLLS_PER_FEED - 1:
            new = extract_all_post_ids(feed_page)
            before = len(all_ids)
            all_ids.update(new)
            after = len(all_ids)

            if after > before:
                print(f"     Scroll {i+1}/{SCROLLS_PER_FEED} → {after} IDs (+{after - before})", end="\r")
                consecutive_no_new = 0
            else:
                consecutive_no_new += 1

        # Pausa más larga cada 15 scrolls (como si revisara algo)
        if i > 0 and i % 15 == 0:
            time.sleep(human_pause(3.0, 1.5, 5.0))

        # Si ya no hay IDs nuevos por varios intentos, salir antes
        if consecutive_no_new >= 6 and i > 20:
            break

    all_ids.update(extract_all_post_ids(feed_page))
    feed_page.close()
    print()

    post_ids = sorted(all_ids)
    print(f"  📋 {len(post_ids)} IDs encontrados")

    new_ids = [pid for pid in post_ids if not is_scraped(pid, dedup_index)]
    skipped = len(post_ids) - len(new_ids)

    print(f"  🆕 {len(new_ids)} nuevos  ⏭️ {skipped} ya vistos")

    if not new_ids:
        print(f"  ℹ️ Sin posts nuevos")
        return []

    ids_to_visit = new_ids[:max_posts]
    posts = []
    seen = set()

    for i, pid in enumerate(ids_to_visit):
        if len(posts) >= max_posts:
            break
        if pid in seen:
            continue
        seen.add(pid)

        print(f"\n  📄 [{i+1}/{len(ids_to_visit)}] {pid}", end="")

        # Pausa humana antes de cada post
        time.sleep(human_pause(1.5, 0.5, 3.0))

        post = scrape_post(context, group_id, pid)

        if post:
            post.group_name = group_name

            if post.text != "(solo foto, sin texto)" and is_duplicate_content(post.text, dedup_index):
                print(f"     ⏭️ Duplicado")
                mark_scraped(pid, "", dedup_index)
                continue

            post_dict = {
                "author": post.author,
                "images": post.images,
                "text": post.text,
            }
            filt = validate_post(post_dict)

            if not filt.accepted:
                print(f"     ⏭️ {filt.reason}")
                mark_scraped(pid, "", dedup_index)
                continue

            db_result = insert_post(asdict(post), category=filt.category)

            if db_result["success"]:
                posts.append(post)
                mark_scraped(pid, post.text, dedup_index)

                price_str = f"${post.price:,.0f} {post.currency}" if post.price else "—"
                phone_str = post.phone or "—"
                print(f"     ✅ {post.author} | 💰 {price_str} 📱 {phone_str} 🖼️ {len(post.images)}f ☁️ {db_result['images_uploaded']}")
                print(f"     📄 {post.text[:80]}")
            else:
                print(f"     ⚠️ Error DB: {db_result['error']}")
        else:
            mark_scraped(pid, "", dedup_index)
            print(f"     ❌ Sin contenido")

    return posts


# ═══════════════════════════════════════════════════════════
# MAIN (optimizado)
# ═══════════════════════════════════════════════════════════

def scrape():
    if not os.path.exists(COOKIES_FILE):
        print("❌ No hay cookies. Ejecutá get_cookies.py.")
        sys.exit(1)

    from playwright.sync_api import sync_playwright

    ua = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
          "AppleWebKit/537.36 (KHTML, like Gecko) "
          "Chrome/121.0.0.0 Safari/537.36")

    dedup_index = load_index()
    removed = cleanup_old(dedup_index, days=30)
    if removed > 0:
        print(f"🧹 Limpieza: {removed} entradas viejas")

    indexed = len(dedup_index.get("post_ids", {}))
    groups_to_scrape = GROUPS[:MAX_GROUPS_PER_SESSION]

    print(f"\n╔══ CASIGUA MARKET — Scraper OPTIMIZADO ══╗")
    print(f"║  Grupos: {len(groups_to_scrape)}  │  Posts/grupo: {MAX_POSTS_PER_GROUP}  │  Indexados: {indexed}")
    print(f"╚{'═' * 48}╝\n")

    for i, g in enumerate(groups_to_scrape, 1):
        print(f"  {i}. {g['name']} → {g.get('posts_per_run', MAX_POSTS_PER_GROUP)} posts")

    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=True,
            args=[
                '--disable-blink-features=AutomationControlled',
                '--no-sandbox',
                '--disable-features=IsolateOrigins,site-per-process',
                '--disable-web-security',
            ],
        )

        # Viewport variable por sesión (human-like)
        vp_width = random.choice([1280, 1366, 1440, 1536, 1600])
        vp_height = random.choice([720, 768, 800, 864, 900])
        context = browser.new_context(
            user_agent=ua,
            viewport={"width": vp_width, "height": vp_height},
            locale='es-CO',
            timezone_id='America/Bogota',
            device_scale_factor=random.choice([1, 1.25, 1.5, 2]),
            is_mobile=False,
            has_touch=False,
        )

        context.add_init_script(STEALTH_INIT_SCRIPT)

        with open(COOKIES_FILE, 'r') as f:
            cookies = json.load(f)
        context.add_cookies(cookies)
        print(f"\n🍪 {len(cookies)} cookies")

        all_posts = []

        for gi, group in enumerate(groups_to_scrape):
            print(f"\n{'═' * 48}")
            print(f"  GRUPO {gi + 1}/{len(groups_to_scrape)}")
            print(f"{'═' * 48}")

            posts = scrape_group(context, group, dedup_index)
            all_posts.extend(posts)

            if gi < len(groups_to_scrape) - 1:
                delay = random.uniform(30, 90)
                print(f"\n  ⏳ Pausa entre grupos: {delay:.0f}s")
                time.sleep(delay)

        browser.close()

    save_index(dedup_index)

    if all_posts:
        os.makedirs("data", exist_ok=True)

        existing = []
        if os.path.exists(OUTPUT_FILE):
            with open(OUTPUT_FILE, 'r') as f:
                data = json.load(f)
                existing = data.get("posts", [])

        existing_ids = {p.get("post_id") for p in existing}
        new_posts = [asdict(p) for p in all_posts if p.post_id not in existing_ids]
        combined = existing + new_posts

        with open(OUTPUT_FILE, 'w', encoding='utf-8') as f:
            json.dump({
                "total": len(combined),
                "last_update": datetime.now().isoformat(),
                "groups": [g["name"] for g in groups_to_scrape],
                "posts": combined,
            }, f, indent=2, ensure_ascii=False, default=str)

        print(f"\n  💾 {len(new_posts)} nuevos guardados  📊 Total: {len(combined)}")

    print(f"\n{'═' * 48}")
    print(f"  RESUMEN")
    print(f"{'═' * 48}")

    stats = {"precio": 0, "telefono": 0, "foto": 0}
    for post in all_posts:
        if post.price: stats["precio"] += 1
        if post.phone: stats["telefono"] += 1
        if post.images: stats["foto"] += 1

    total = len(all_posts)
    if total > 0:
        pct = lambda n: f"{n*100//total}%"
        print(f"  Posts: {total}  |  Con precio: {stats['precio']} ({pct(stats['precio'])})  |  Teléfono: {stats['telefono']} ({pct(stats['telefono'])})  |  Fotos: {stats['foto']} ({pct(stats['foto'])})")
    else:
        print(f"  0 posts nuevos")

    group_counts = {}
    for post in all_posts:
        name = post.group_name or "Desconocido"
        group_counts[name] = group_counts.get(name, 0) + 1

    if group_counts:
        print(f"\n  Por grupo:")
        for name, count in group_counts.items():
            print(f"    {name}: {count}")

    print(f"{'═' * 48}")
    return all_posts


if __name__ == "__main__":
    scrape()
