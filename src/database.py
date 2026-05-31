# src/casigua_scraper/database.py
"""
Base de datos para Casigua Market.
Usa Turso si está configurado, si no SQLite local.
Sube imágenes a Cloudinary si está configurado.
"""

import json
import os
import sqlite3
import time
import random
from datetime import datetime
from typing import Optional
from dotenv import load_dotenv

load_dotenv()

JSON_FILE = "data/all_posts.json"

# Importar clientes
from turso_client import get_conn, is_turso_configured, sync_to_cloud
from cloudinary_upload import (
    is_configured as is_cloudinary_configured,
    upload_post_images,
    get_thumbnail_url,
)


# ═══════════════════════════════════════════════════════════
# CREAR TABLAS
# ═══════════════════════════════════════════════════════════

def init_db():
    conn = get_conn()
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS groups (
            group_id    TEXT PRIMARY KEY,
            name        TEXT NOT NULL,
            url         TEXT,
            created_at  TEXT DEFAULT (datetime('now'))
        );

        CREATE TABLE IF NOT EXISTS posts (
            post_id     TEXT PRIMARY KEY,
            group_id    TEXT NOT NULL,
            author      TEXT,
            text        TEXT,
            price       REAL,
            currency    TEXT,
            price_raw   TEXT,
            phone       TEXT,
            phone_raw   TEXT,
            timestamp   TEXT,
            likes       INTEGER DEFAULT 0,
            url         TEXT,
            scraped_at  TEXT DEFAULT (datetime('now')),
            FOREIGN KEY (group_id) REFERENCES groups(group_id)
        );

        CREATE TABLE IF NOT EXISTS images (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            post_id         TEXT NOT NULL,
            url             TEXT NOT NULL,
            local_path      TEXT DEFAULT '',
            cloudinary_url  TEXT DEFAULT '',
            cloudinary_id   TEXT DEFAULT '',
            width           INTEGER DEFAULT 0,
            height          INTEGER DEFAULT 0,
            bytes_size      INTEGER DEFAULT 0,
            position        INTEGER DEFAULT 0,
            FOREIGN KEY (post_id) REFERENCES posts(post_id)
        );

        CREATE INDEX IF NOT EXISTS idx_posts_group
            ON posts(group_id);
        CREATE INDEX IF NOT EXISTS idx_posts_price
            ON posts(price);
        CREATE INDEX IF NOT EXISTS idx_posts_scraped
            ON posts(scraped_at);
        CREATE INDEX IF NOT EXISTS idx_images_post
            ON images(post_id);
    """)

    # Verificar si la columna cloudinary_url existe
    # (para migrar DB existente)
    try:
        conn.execute(
            "SELECT cloudinary_url FROM images LIMIT 1"
        )
    except Exception:
        # La columna no existe, agregarla
        try:
            conn.execute(
                "ALTER TABLE images "
                "ADD COLUMN cloudinary_url TEXT DEFAULT ''"
            )
            conn.execute(
                "ALTER TABLE images "
                "ADD COLUMN cloudinary_id TEXT DEFAULT ''"
            )
            conn.execute(
                "ALTER TABLE images "
                "ADD COLUMN width INTEGER DEFAULT 0"
            )
            conn.execute(
                "ALTER TABLE images "
                "ADD COLUMN height INTEGER DEFAULT 0"
            )
            conn.execute(
                "ALTER TABLE images "
                "ADD COLUMN bytes_size INTEGER DEFAULT 0"
            )
            print("  🔄 Columnas de Cloudinary agregadas")
        except Exception:
            pass  # Ya existen

    conn.commit()
    conn.close()

    mode = "Turso" if is_turso_configured() else "SQLite"
    print(f"  ✅ Tablas creadas ({mode})")


# ═══════════════════════════════════════════════════════════
# INSERTAR
# ═══════════════════════════════════════════════════════════

def insert_group(conn, group_id, name, url=""):
    conn.execute("""
        INSERT OR IGNORE INTO groups (group_id, name, url)
        VALUES (?, ?, ?)
    """, (group_id, name, url))


def insert_post(conn, post: dict):
    group_id = post.get("group_id", "")
    group_name = post.get("group_name", "")

    insert_group(
        conn, group_id, group_name,
        f"https://www.facebook.com/groups/{group_id}"
    )

    conn.execute("""
        INSERT OR IGNORE INTO posts (
            post_id, group_id, author, text, price, currency,
            price_raw, phone, phone_raw, timestamp, likes,
            url, scraped_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        post.get("post_id"),
        group_id,
        post.get("author"),
        post.get("text"),
        post.get("price"),
        post.get("currency"),
        post.get("price_raw"),
        post.get("phone"),
        post.get("phone_raw"),
        post.get("timestamp"),
        post.get("likes", 0),
        post.get("url"),
        post.get("scraped_at", datetime.now().isoformat()),
    ))

    for i, img_url in enumerate(post.get("images", [])):
        conn.execute("""
            INSERT OR IGNORE INTO images (post_id, url, position)
            SELECT ?, ?, ?
            WHERE NOT EXISTS (
                SELECT 1 FROM images
                WHERE post_id = ? AND url = ?
            )
        """, (post.get("post_id"), img_url, i,
              post.get("post_id"), img_url))


def update_cloudinary_path(
    conn, post_id: str, url: str,
    cloudinary_url: str, cloudinary_id: str,
    width: int, height: int, bytes_size: int,
):
    """Actualiza datos de Cloudinary para una imagen"""
    conn.execute("""
        UPDATE images
        SET cloudinary_url = ?,
            cloudinary_id = ?,
            width = ?,
            height = ?,
            bytes_size = ?
        WHERE post_id = ? AND url = ?
    """, (
        cloudinary_url, cloudinary_id,
        width, height, bytes_size,
        post_id, url,
    ))


# ═══════════════════════════════════════════════════════════
# MIGRAR JSON → DB
# ═══════════════════════════════════════════════════════════

def migrate_json() -> tuple[int, int]:
    if not os.path.exists(JSON_FILE):
        print(f"  ℹ️ No existe {JSON_FILE}")
        return 0, 0

    with open(JSON_FILE, 'r', encoding='utf-8') as f:
        data = json.load(f)

    posts = data.get("posts", [])
    if not posts:
        return 0, 0

    conn = get_conn()
    inserted = 0
    skipped = 0

    for post in posts:
        exists = conn.execute(
            "SELECT 1 FROM posts WHERE post_id = ?",
            (post.get("post_id"),)
        ).fetchone()

        if exists:
            skipped += 1
            continue

        insert_post(conn, post)
        inserted += 1

    conn.commit()
    conn.close()

    print(f"  📦 JSON → DB:")
    print(f"     Insertados:   {inserted}")
    print(f"     Ya existían:  {skipped}")

    return inserted, len(posts)


# ═══════════════════════════════════════════════════════════
# SUBIR IMÁGENES A CLOUDINARY
# ═══════════════════════════════════════════════════════════

def upload_images_to_cloudinary():
    """
    Sube a Cloudinary todas las imágenes que aún no están.
    Actualiza cloudinary_url en la DB.
    """
    if not is_cloudinary_configured():
        print("  ℹ️ Cloudinary no configurado, saltando subida")
        return

    conn = get_conn()
    rows = conn.execute("""
        SELECT id, post_id, url, cloudinary_url, position
        FROM images
        WHERE cloudinary_url = '' OR cloudinary_url IS NULL
        ORDER BY post_id, position
    """).fetchall()

    if not rows:
        print("  ☁️ Todas las imágenes ya están en Cloudinary")
        conn.close()
        return

    print(f"\n  ☁️ Subiendo {len(rows)} imágenes a Cloudinary...")

    uploaded = 0
    failed = 0

    # Agrupar por post_id para eficiencia
    posts_images = {}
    for row in rows:
        pid = row["post_id"]
        if pid not in posts_images:
            posts_images[pid] = []
        posts_images[pid].append(row)

    for post_id, images in posts_images.items():
        urls = [img["url"] for img in images]

        results = upload_post_images(post_id, urls)

        # Actualizar DB con URLs de Cloudinary
        for img_row, result in zip(images, results):
            if result:
                update_cloudinary_path(
                    conn,
                    post_id,
                    img_row["url"],
                    result["url"],
                    result["public_id"],
                    result.get("width", 0),
                    result.get("height", 0),
                    result.get("bytes", 0),
                )
                uploaded += 1
            else:
                failed += 1

        # Progreso
        total = uploaded + failed
        if total % 5 == 0 or total == len(rows):
            conn.commit()
            print(f"     Progreso: {total}/{len(rows)} "
                  f"(✅{uploaded} ❌{failed})")

    conn.commit()
    conn.close()

    print(f"\n  ☁️ Resumen Cloudinary:")
    print(f"     Subidas:    {uploaded}")
    print(f"     Fallidas:   {failed}")


# ═══════════════════════════════════════════════════════════
# CONSULTAS
# ═══════════════════════════════════════════════════════════

def get_best_image_url(img_row) -> str:
    """
    Elige la mejor URL de imagen disponible:
    1. Cloudinary (permanente, optimizada)
    2. Local (si existe en disco)
    3. Facebook CDN (fallback, puede expirar)
    """
    cw = img_row.get("cloudinary_url", "") \
        if isinstance(img_row, dict) else ""
    lp = img_row.get("local_path", "") \
        if isinstance(img_row, dict) else ""
    url = img_row.get("url", "") \
        if isinstance(img_row, dict) else ""

    # Prioridad: Cloudinary > Local > Facebook
    if cw:
        return cw
    if lp and os.path.exists(lp):
        return lp
    return url


def get_all_posts(
    group_id: Optional[str] = None,
    has_price: bool = False,
    search: Optional[str] = None,
    limit: int = 50,
    offset: int = 0,
) -> list[dict]:
    conn = get_conn()
    query = """
        SELECT p.*, g.name as group_name
        FROM posts p
        JOIN groups g ON p.group_id = g.group_id
        WHERE 1=1
    """
    params = []

    if group_id:
        query += " AND p.group_id = ?"
        params.append(group_id)
    if has_price:
        query += " AND p.price IS NOT NULL AND p.price > 0"
    if search:
        query += " AND (p.text LIKE ? OR p.author LIKE ?)"
        params.extend([f"%{search}%", f"%{search}%"])

    query += " ORDER BY p.scraped_at DESC LIMIT ? OFFSET ?"
    params.extend([limit, offset])

    rows = conn.execute(query, params).fetchall()

    results = []
    for row in rows:
        post = dict(row)

        images = conn.execute("""
            SELECT url, local_path, cloudinary_url,
                   width, height, position
            FROM images
            WHERE post_id = ?
            ORDER BY position
        """, (post["post_id"],)).fetchall()

        post["images"] = []
        for img in images:
            img_dict = dict(img)
            post["images"].append({
                "url": get_best_image_url(img_dict),
                "thumbnail": get_thumbnail_url(
                    get_best_image_url(img_dict), 400
                ),
                "width": img_dict.get("width", 0),
                "height": img_dict.get("height", 0),
                "position": img_dict.get("position", 0),
            })

        results.append(post)

    conn.close()
    return results


def get_stats() -> dict:
    conn = get_conn()

    total = conn.execute(
        "SELECT COUNT(*) as n FROM posts"
    ).fetchone()["n"]

    with_price = conn.execute(
        "SELECT COUNT(*) as n FROM posts "
        "WHERE price IS NOT NULL AND price > 0"
    ).fetchone()["n"]

    with_phone = conn.execute(
        "SELECT COUNT(*) as n FROM posts "
        "WHERE phone IS NOT NULL AND phone != ''"
    ).fetchone()["n"]

    with_cloudinary = conn.execute(
        "SELECT COUNT(DISTINCT post_id) as n FROM images "
        "WHERE cloudinary_url != '' AND cloudinary_url IS NOT NULL"
    ).fetchone()["n"]

    groups = conn.execute("""
        SELECT g.group_id, g.name,
               COUNT(p.post_id) as post_count
        FROM groups g
        LEFT JOIN posts p ON g.group_id = p.group_id
        GROUP BY g.group_id
        ORDER BY post_count DESC
    """).fetchall()

    avg_prices = conn.execute("""
        SELECT currency,
               ROUND(AVG(price)) as avg_price,
               MIN(price) as min_price,
               MAX(price) as max_price,
               COUNT(*) as count
        FROM posts
        WHERE price IS NOT NULL AND price > 0
        GROUP BY currency
    """).fetchall()

    latest = conn.execute(
        "SELECT scraped_at FROM posts "
        "ORDER BY scraped_at DESC LIMIT 1"
    ).fetchone()

    conn.close()

    return {
        "total_posts": total,
        "with_price": with_price,
        "with_phone": with_phone,
        "with_cloudinary": with_cloudinary,
        "groups": [dict(g) for g in groups],
        "price_stats": [dict(p) for p in avg_prices],
        "last_update": latest["scraped_at"] if latest else None,
        "storage": "Turso" if is_turso_configured() else "SQLite",
    }


# ═══════════════════════════════════════════════════════════
# SETUP COMPLETO
# ═══════════════════════════════════════════════════════════

def setup():
    print(f"\n{'═' * 62}")
    print(f"  CASIGUA MARKET — Setup")
    print(f"{'═' * 62}")

    # Test conexiones
    print(f"\n  🔌 Conexiones:")
    from turso_client import test_connection as test_turso
    from cloudinary_upload import test_connection as test_cloud
    test_turso()
    test_cloud()

    # Crear tablas
    print(f"\n  📐 Creando tablas...")
    init_db()

    # Migrar JSON
    print(f"\n  📦 Migrando JSON...")
    migrate_json()

    # Subir a Cloudinary
    upload_images_to_cloudinary()

    # Sync a Turso
    sync_to_cloud()

    # Stats
    stats = get_stats()
    print(f"\n  📊 Estado:")
    print(f"     Storage:        {stats['storage']}")
    print(f"     Posts:          {stats['total_posts']}")
    print(f"     Con precio:     {stats['with_price']}")
    print(f"     Con teléfono:   {stats['with_phone']}")
    print(f"     Con Cloudinary: {stats['with_cloudinary']}")
    print(f"     Grupos:         {len(stats['groups'])}")

    for g in stats["groups"]:
        print(f"       • {g['name']}: {g['post_count']}")

    print(f"\n{'═' * 62}")
    print(f"  ✅ Setup completo")
    print(f"{'═' * 62}")


if __name__ == "__main__":
    setup()
