# src/casigua_scraper/scheduler.py
"""
Orquestador de scraping masivo.
Controla timing, rotación de cookies y anti-detección.
"""

import json
import os
import sys
import time
import random
import logging
from datetime import datetime, timedelta
from pathlib import Path

from config import ScrapingConfig, GROUPS, ACCOUNTS

# Importar el scraper que ya tenemos
sys.path.insert(0, os.path.dirname(__file__))
from scraper_v5 import scrape_post, extract_all_post_ids
from config import ScrapingConfig

# ═══════════════════════════════════════════════════════════
# LOGGING
# ═══════════════════════════════════════════════════════════

os.makedirs("data/logs", exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(message)s',
    handlers=[
        logging.FileHandler('data/logs/scraper.log'),
        logging.StreamHandler(),
    ]
)
log = logging.getLogger(__name__)


# ═══════════════════════════════════════════════════════════
# ESTADO PERSISTENTE
# ═══════════════════════════════════════════════════════════

STATE_FILE = "data/scraper_state.json"


def load_state() -> dict:
    """Carga el estado persistente del scraper"""
    if os.path.exists(STATE_FILE):
        with open(STATE_FILE, 'r') as f:
            return json.load(f)
    return {
        "last_run": None,
        "consecutive_days": 0,
        "total_posts_scraped": 0,
        "accounts": {},
        "cookies_created": {},
        "scraped_post_ids": [],
    }


def save_state(state: dict):
    """Guarda el estado persistente"""
    os.makedirs("data", exist_ok=True)
    with open(STATE_FILE, 'w') as f:
        json.dump(state, f, indent=2, default=str)


# ═══════════════════════════════════════════════════════════
# ANTI-DETECCIÓN
# ═══════════════════════════════════════════════════════════

def is_active_hours(config: ScrapingConfig) -> bool:
    """¿Estamos en horario de actividad humana?"""
    hour = datetime.now().hour
    return config.active_hours_start <= hour < config.active_hours_end


def should_rest(state: dict, config: ScrapingConfig) -> bool:
    """¿Necesitamos un día de descanso?"""
    return state.get("consecutive_days", 0) >= config.days_before_rest


def get_human_delay(min_s: int, max_s: int) -> float:
    """
    Genera un delay que parece humano.
    No es uniforme — usa distribución con cola larga.
    La mayoría de las pausas son cortas, pero a veces son largas.
    """
    # 70% del tiempo: delay normal
    if random.random() < 0.7:
        return random.uniform(min_s, max_s)
    # 20% del tiempo: delay más largo (leyendo)
    elif random.random() < 0.85:
        return random.uniform(max_s, max_s * 2)
    # 10% del tiempo: delay muy largo (se fue a hacer algo)
    else:
        return random.uniform(max_s * 2, max_s * 4)


def randomize_viewport() -> dict:
    """Genera un viewport ligeramente diferente cada vez"""
    w = random.randint(1200, 1400)
    h = random.randint(800, 1000)
    return {"width": w, "height": h}


def get_random_user_agent() -> str:
    """User agents rotativos de navegadores reales"""
    agents = [
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/121.0.0.0 Safari/537.36",
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0.0.0 Safari/537.36",
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/121.0.0.0 Safari/537.36",
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/119.0.0.0 Safari/537.36",
        "Mozilla/5.0 (X11; Linux x86_64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/121.0.0.0 Safari/537.36",
    ]
    return random.choice(agents)


# ═══════════════════════════════════════════════════════════
# GESTIÓN DE COOKIES
# ═══════════════════════════════════════════════════════════

def get_best_account(
    accounts: list[dict],
    state: dict,
    config: ScrapingConfig,
) -> dict | None:
    """
    Elige la mejor cuenta para usar.
    Criterios:
    1. No estar en cooldown
    2. No haber excedido max_uses
    3. Cookies no expiradas
    """
    now = datetime.now()

    for account in accounts:
        name = account["name"]
        acc_state = state.get("accounts", {}).get(name, {})

        # ¿Está en cooldown?
        last_used = acc_state.get("last_used")
        if last_used:
            last_dt = datetime.fromisoformat(last_used)
            cooldown = account.get("cooldown_hours", 4)
            if now - last_dt < timedelta(hours=cooldown):
                remaining = timedelta(hours=cooldown) - (now - last_dt)
                log.info(f"  ⏳ {name}: en cooldown "
                         f"({remaining.seconds // 60}min restantes)")
                continue

        # ¿Excedió usos?
        uses = acc_state.get("uses_today", 0)
        if uses >= account.get("max_uses", 20):
            log.info(f"  ⚠️ {name}: {uses} usos hoy (max)")
            continue

        # ¿Existen las cookies?
        if not os.path.exists(account["cookies_file"]):
            log.info(f"  ❌ {name}: no hay cookies")
            continue

        # ¿Cookies muy viejas?
        created = state.get("cookies_created", {}).get(name)
        if created:
            created_dt = datetime.fromisoformat(created)
            age_days = (now - created_dt).days
            if age_days >= config.cookie_rotation_days:
                log.warning(f"  🔄 {name}: cookies tienen "
                            f"{age_days} días → necesitan rotación")
                continue

        log.info(f"  ✅ {name}: disponible ({uses} usos hoy)")
        return account

    return None


def record_account_use(state: dict, account_name: str):
    """Registra el uso de una cuenta"""
    now = datetime.now().isoformat()

    if account_name not in state.get("accounts", {}):
        state.setdefault("accounts", {})[account_name] = {
            "last_used": now,
            "uses_today": 1,
            "uses_total": 0,
        }
    else:
        acc = state["accounts"][account_name]
        acc["last_used"] = now
        acc["uses_today"] = acc.get("uses_today", 0) + 1
        acc["uses_total"] = acc.get("uses_total", 0) + 1


# ═══════════════════════════════════════════════════════════
# SCRAPING DE UN GRUPO
# ═══════════════════════════════════════════════════════════

def scrape_group(
    context,
    group: dict,
    config: ScrapingConfig,
    state: dict,
) -> list[dict]:
    """Scrapea un grupo con anti-detección"""

    from playwright.sync_api import sync_playwright

    group_id = group["id"]
    group_name = group["name"]
    max_posts = group.get("posts_per_run", 5)

    log.info(f"\n  📋 Grupo: {group_name} ({group_id})")
    log.info(f"     Objetivo: {max_posts} posts")

    # ── Cargar feed ─────────────────────────────────────
    feed_page = context.new_page()

    log.info(f"  🌐 Cargando feed...")
    feed_page.goto(
        f"https://www.facebook.com/groups/{group_id}",
        wait_until='domcontentloaded',
        timeout=30000,
    )

    # Espera inicial variable
    time.sleep(get_human_delay(5, 10))

    # ── Scroll humano ───────────────────────────────────
    log.info(f"  📜 Scrolleando ({config.scrolls_per_feed})...")
    all_ids = set()

    for i in range(config.scrolls_per_feed):
        # Scroll con variación
        feed_page.mouse.wheel(0, random.randint(300, 900))

        # Delay humano
        time.sleep(get_human_delay(
            int(config.min_scroll_delay),
            int(config.max_scroll_delay),
        ))

        # Cada 5 scrolls: recolectar IDs + pausa larga
        if i % 5 == 4:
            new = extract_all_post_ids(feed_page)
            all_ids.update(new)
            log.info(f"     Scroll {i+1}/{config.scrolls_per_feed} "
                     f"→ {len(all_ids)} IDs")
            # Simular "lectura" de un post
            time.sleep(get_human_delay(5, 12))

    all_ids.update(extract_all_post_ids(feed_page))
    feed_page.close()

    post_ids = sorted(all_ids)
    log.info(f"  📋 {len(post_ids)} IDs encontrados")

    if not post_ids:
        return []

    # Filtrar posts ya scrapeados
    scraped_ids = set(state.get("scraped_post_ids", []))
    new_ids = [pid for pid in post_ids if pid not in scraped_ids]
    log.info(f"  🆕 {len(new_ids)} posts nuevos "
             f"({len(post_ids) - len(new_ids)} ya scrapeados)")

    if not new_ids:
        log.info(f"  ℹ️ No hay posts nuevos en este grupo")
        return []

    # ── Visitar posts ───────────────────────────────────
    ids_to_visit = new_ids[:max_posts]
    posts = []

    for i, pid in enumerate(ids_to_visit):
        log.info(f"\n  📄 [{i+1}/{len(ids_to_visit)}] Post {pid}")

        post = scrape_post(context, group_id, pid)

        if post:
            posts.append(post)
            log.info(f"    ✅ {post.author} | {post.text[:50]}")

            # Marcar como scrapeado
            state.setdefault("scraped_post_ids", []).append(pid)
        else:
            log.info(f"    ❌ Sin contenido")

        # ── Delay humano entre posts ────────────────────
        if i < len(ids_to_visit) - 1:
            delay = get_human_delay(
                config.min_delay_between_posts,
                config.max_delay_between_posts,
            )
            log.info(f"    ⏳ Pausa: {delay:.0f}s")
            time.sleep(delay)

        # ── Pausa larga cada N posts ────────────────────
        if (i + 1) % config.posts_before_long_pause == 0 \
                and i < len(ids_to_visit) - 1:
            delay = get_human_delay(
                config.min_long_pause,
                config.max_long_pause,
            )
            log.info(f"    😴 Pausa larga: {delay:.0f}s")
            time.sleep(delay)

    return posts


# ═══════════════════════════════════════════════════════════
# MAIN SCHEDULER
# ═══════════════════════════════════════════════════════════

def run():
    """Ejecuta una sesión de scraping"""

    config = ScrapingConfig()
    state = load_state()

    log.info("=" * 62)
    log.info("  CASIGUA MARKET — Scheduler de Scraping Masivo")
    log.info("=" * 62)

    # ── Verificaciones de seguridad ─────────────────────

    # Horario activo
    if not is_active_hours(config):
        log.warning(f"  🌙 Fuera de horario activo "
                    f"({config.active_hours_start}:00 - "
                    f"{config.active_hours_end}:00)")
        log.warning(f"  Hora actual: {datetime.now().strftime('%H:%M')}")
        log.warning(f"  ❌ Abortando.")
        return

    # Día de descanso
    if should_rest(state, config):
        log.warning(f"  😴 Día de descanso "
                    f"({state.get('consecutive_days', 0)} días "
                    f"consecutivos)")
        state["consecutive_days"] = 0
        save_state(state)
        log.warning(f"  ❌ Abortando. Reiniciando conteo.")
        return

    # ── Elegir cuenta ───────────────────────────────────
    log.info("\n  🔑 Buscando cuenta disponible...")
    account = get_best_account(ACCOUNTS, state, config)

    if not account:
        log.error("  ❌ No hay cuentas disponibles.")
        log.error("  Opciones:")
        log.error("    1. Esperar a que termine el cooldown")
        log.error("    2. Agregar otra cuenta")
        log.error("    3. Renovar cookies")
        return

    log.info(f"  ✅ Usando: {account['name']}")

    # ── Cargar cookies ──────────────────────────────────
    log.info(f"  🍪 Cargando cookies de {account['cookies_file']}...")

    with open(account['cookies_file'], 'r') as f:
        cookies = json.load(f)

    if not cookies:
        log.error(f"  ❌ Cookies vacías")
        return

    # ── Lanzar navegador ────────────────────────────────
    from playwright.sync_api import sync_playwright

    ua = get_random_user_agent()
    viewport = randomize_viewport()

    log.info(f"  🖥️ Viewport: {viewport['width']}x{viewport['height']}")
    log.info(f"  📱 UA: {ua[:60]}...")

    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=True,
            args=[
                '--disable-blink-features=AutomationControlled',
                '--no-sandbox',
                '--disable-dev-shm-usage',
            ]
        )

        context = browser.new_context(
            user_agent=ua,
            viewport=viewport,
            locale=random.choice(['es-CO', 'es-VE']),
            timezone_id=random.choice([
                'America/Bogota', 'America/Caracas'
            ]),
        )

        context.add_init_script("""
            Object.defineProperty(navigator, 'webdriver', {
                get: () => undefined
            });
            window.chrome = { runtime: {} };
        """)

        context.add_cookies(cookies)
        log.info(f"  🍪 {len(cookies)} cookies cargadas")

        # ── Scrapear cada grupo ─────────────────────────
        all_posts = []
        total_groups = min(
            len(GROUPS),
            config.max_groups_per_session,
        )

        for gi, group in enumerate(GROUPS[:total_groups]):
            log.info(f"\n{'─' * 62}")
            log.info(f"  GRUPO {gi+1}/{total_groups}: "
                     f"{group['name']}")

            posts = scrape_group(context, group, config, state)
            all_posts.extend(posts)

            # Delay entre grupos
            if gi < total_groups - 1:
                delay = get_human_delay(
                    config.min_delay_between_groups,
                    config.max_delay_between_groups,
                )
                log.info(f"\n  ⏳ Pausa entre grupos: {delay:.0f}s")
                time.sleep(delay)

        browser.close()

    # ── Guardar resultados ──────────────────────────────
    if all_posts:
        output_file = (
            f"data/batch_{datetime.now().strftime('%Y%m%d_%H%M')}.json"
        )
        os.makedirs("data", exist_ok=True)

        # Cargar resultados existentes
        all_output_file = "data/all_posts.json"
        existing = []
        if os.path.exists(all_output_file):
            with open(all_output_file, 'r') as f:
                data = json.load(f)
                existing = data.get("posts", [])

        # Agregar nuevos (evitar duplicados)
        existing_ids = {p.get("post_id") for p in existing}
        from dataclasses import asdict
        new_posts = [
            asdict(p) for p in all_posts
            if p.post_id not in existing_ids
        ]

        combined = existing + new_posts

        with open(all_output_file, 'w', encoding='utf-8') as f:
            json.dump(
                {
                    "total": len(combined),
                    "last_update": datetime.now().isoformat(),
                    "posts": combined,
                },
                f, indent=2, ensure_ascii=False, default=str,
            )

        log.info(f"\n  💾 {len(new_posts)} posts nuevos guardados")
        log.info(f"  📊 Total acumulado: {len(combined)} posts")

    # ── Actualizar estado ───────────────────────────────
    record_account_use(state, account["name"])
    state["last_run"] = datetime.now().isoformat()
    state["consecutive_days"] = state.get("consecutive_days", 0) + 1
    state["total_posts_scraped"] = (
        state.get("total_posts_scraped", 0) + len(all_posts)
    )
    save_state(state)

    # ── Resumen ─────────────────────────────────────────
    log.info(f"\n{'═' * 62}")
    log.info(f"  SESIÓN COMPLETADA")
    log.info(f"{'═' * 62}")
    log.info(f"  Posts nuevos:     {len(all_posts)}")
    log.info(f"  Total acumulado:  {state['total_posts_scraped']}")
    log.info(f"  Día consecutivo:  {state['consecutive_days']}")
    log.info(f"  Cuenta usada:     {account['name']}")
    log.info(f"  Próxima ejecución: "
             f"esperar {account.get('cooldown_hours', 4)}h")
    log.info(f"{'═' * 62}")


if __name__ == "__main__":
    run()
