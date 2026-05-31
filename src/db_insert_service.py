# src/casigua_scraper/db_insert_service.py
"""
Servicio de inserción: Scraper → Cloudinary + Turso.
"""

import os
import time
import random
import threading
from datetime import datetime
from typing import Optional

from dotenv import load_dotenv
load_dotenv()

from turso_client import (
    get_conn, is_turso_configured,
    sync_to_cloud, row_get,
)
from cloudinary_upload import (
    is_configured as is_cloudinary_configured,
    upload_from_url,
    get_thumbnail_url,
)

_pending_cloudinary = []
_pending_lock = threading.Lock()
_cloudinary_thread = None


# ═══════════════════════════════════════════════════════════
# TABLAS
# ═══════════════════════════════════════════════════════════

_tables_created = False


def ensure_tables():
    global _tables_created
    if _tables_created:
        return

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
            category    TEXT DEFAULT '',
            scraped_at  TEXT DEFAULT (datetime('now')),
            FOREIGN KEY (group_id)
                REFERENCES groups(group_id)
        );

        CREATE TABLE IF NOT EXISTS images (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            post_id         TEXT NOT NULL,
            url             TEXT NOT NULL,
            local_path      TEXT DEFAULT '',
            cloudinary_url  TEXT DEFAULT '',
            cloudinary_id   TEXT DEFAULT '',
            thumb_url       TEXT DEFAULT '',
            width           INTEGER DEFAULT 0,
            height          INTEGER DEFAULT 0,
            bytes_size      INTEGER DEFAULT 0,
            position        INTEGER DEFAULT 0,
            FOREIGN KEY (post_id)
                REFERENCES posts(post_id)
        );

        CREATE INDEX IF NOT EXISTS idx_posts_group
            ON posts(group_id);
        CREATE INDEX IF NOT EXISTS idx_posts_price
            ON posts(price);
        CREATE INDEX IF NOT EXISTS idx_posts_scraped
            ON posts(scraped_at);
        CREATE INDEX IF NOT EXISTS idx_posts_category
            ON posts(category);
        CREATE INDEX IF NOT EXISTS idx_images_post
            ON images(post_id);
        CREATE INDEX IF NOT EXISTS idx_images_cloudinary
            ON images(cloudinary_url);
    """)
    conn.commit()
    conn.close()
    _tables_created = True


# ═══════════════════════════════════════════════════════════
# WORKER DE CLOUDINARY EN BACKGROUND
# ═══════════════════════════════════════════════════════════

def _cloudinary_worker():
    """Procesa subidas de Cloudinary en segundo plano."""
    while True:
        time.sleep(0.5)
        with _pending_lock:
            if not _pending_cloudinary:
                continue
            batch = _pending_cloudinary[:3]
            _pending_cloudinary[:3] = []

        for post_id, img_url, idx in batch:
            try:
                cloud_data = upload_from_url(img_url, post_id, idx)
                if cloud_data:
                    conn = get_conn()
                    conn.execute("""
                        UPDATE images SET
                            cloudinary_url = ?,
                            cloudinary_id = ?,
                            thumb_url = ?,
                            width = ?,
                            height = ?,
                            bytes_size = ?
                        WHERE post_id = ? AND position = ?
                    """, (
                        cloud_data.get("url", ""),
                        cloud_data.get("public_id", ""),
                        get_thumbnail_url(cloud_data.get("url", ""), 400),
                        cloud_data.get("width", 0),
                        cloud_data.get("height", 0),
                        cloud_data.get("bytes", 0),
                        post_id, idx,
                    ))
                    conn.commit()
                    conn.close()
            except Exception:
                pass


def _ensure_cloudinary_thread():
    global _cloudinary_thread
    if _cloudinary_thread is None or not _cloudinary_thread.is_alive():
        _cloudinary_thread = threading.Thread(target=_cloudinary_worker, daemon=True)
        _cloudinary_thread.start()


# ═══════════════════════════════════════════════════════════
# INSERTAR UN POST (optimizado: Cloudinary en background)
# ═══════════════════════════════════════════════════════════

def insert_post(post: dict, category: str = "") -> dict:
    ensure_tables()

    result = {
        "success": False,
        "post_id": post.get("post_id", ""),
        "images_uploaded": 0,
        "images_failed": 0,
        "storage": "turso" if is_turso_configured() else "sqlite",
        "error": None,
    }

    post_id = post.get("post_id")
    if not post_id:
        result["error"] = "Sin post_id"
        return result

    try:
        conn = get_conn()

        group_id = post.get("group_id", "")
        group_name = post.get("group_name", "")

        conn.execute("""
            INSERT OR IGNORE INTO groups (group_id, name, url)
            VALUES (?, ?, ?)
        """, (group_id, group_name, f"https://www.facebook.com/groups/{group_id}"))

        conn.execute("""
            INSERT OR IGNORE INTO posts (
                post_id, group_id, author, text,
                price, currency, price_raw,
                phone, phone_raw,
                timestamp, likes, url,
                category, scraped_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            post_id, group_id,
            post.get("author", ""),
            post.get("text", ""),
            post.get("price"),
            post.get("currency", ""),
            post.get("price_raw", ""),
            post.get("phone", ""),
            post.get("phone_raw", ""),
            post.get("timestamp", ""),
            post.get("likes", 0),
            post.get("url", ""),
            category,
            post.get("scraped_at", datetime.now().isoformat()),
        ))

        images = post.get("images", [])
        cloud_enabled = is_cloudinary_configured()

        if cloud_enabled:
            _ensure_cloudinary_thread()

        for i, img_url in enumerate(images):
            conn.execute("""
                INSERT OR IGNORE INTO images (
                    post_id, url, local_path,
                    cloudinary_url, cloudinary_id,
                    thumb_url,
                    width, height, bytes_size,
                    position
                ) VALUES (?, ?, ?, '', '', '', 0, 0, 0, ?)
            """, (post_id, img_url, "", i))

            if cloud_enabled and img_url:
                with _pending_lock:
                    _pending_cloudinary.append((post_id, img_url, i))
                result["images_uploaded"] += 1

        conn.commit()
        conn.close()

        if is_turso_configured():
            sync_to_cloud()

        result["success"] = True

    except Exception as e:
        result["error"] = str(e)

    return result


# ═══════════════════════════════════════════════════════════
# VERIFICAR SI EXISTE
# ═══════════════════════════════════════════════════════════

def post_exists(post_id: str) -> bool:
    ensure_tables()
    conn = get_conn()
    row = conn.execute(
        "SELECT COUNT(*) FROM posts WHERE post_id = ?",
        (post_id,)
    ).fetchone()
    conn.close()
    return row_get(row, "n", 0, 0) > 0


# ═══════════════════════════════════════════════════════════
# INSERTAR LOTE
# ═══════════════════════════════════════════════════════════

def insert_batch(posts: list[dict],
                 categories: dict = None) -> dict:
    if categories is None:
        categories = {}

    ensure_tables()

    stats = {
        "total": len(posts),
        "inserted": 0,
        "skipped": 0,
        "images_uploaded": 0,
        "images_failed": 0,
        "errors": [],
    }

    for post in posts:
        post_id = post.get("post_id", "")

        if post_exists(post_id):
            stats["skipped"] += 1
            continue

        cat = categories.get(post_id, "")
        result = insert_post(post, category=cat)

        if result["success"]:
            stats["inserted"] += 1
            stats["images_uploaded"] += \
                result["images_uploaded"]
            stats["images_failed"] += \
                result["images_failed"]
        else:
            stats["errors"].append({
                "post_id": post_id,
                "error": result["error"],
            })

    return stats


# ═══════════════════════════════════════════════════════════
# OBTENER MEJOR URL DE IMAGEN
# ═══════════════════════════════════════════════════════════

def get_image_url(img_row, size: str = "full") -> str:
    if size == "thumbnail":
        thumb = row_get(img_row, "thumb_url", 6, "")
        if thumb:
            return thumb

    cloud = row_get(img_row, "cloudinary_url", 3, "")
    if cloud:
        return cloud

    local = row_get(img_row, "local_path", 2, "")
    if local and os.path.exists(local):
        return local

    return row_get(img_row, "url", 1, "")


# ═══════════════════════════════════════════════════════════
# CONSULTAS
# ═══════════════════════════════════════════════════════════

def get_recent_posts(limit: int = 20) -> list[dict]:
    ensure_tables()
    conn = get_conn()

    rows = conn.execute("""
        SELECT p.*, g.name as group_name
        FROM posts p
        JOIN groups g ON p.group_id = g.group_id
        ORDER BY p.scraped_at DESC
        LIMIT ?
    """, (limit,)).fetchall()

    results = []
    for row in rows:
        post = {
            "post_id": row_get(row, "post_id", 0),
            "group_id": row_get(row, "group_id", 1),
            "author": row_get(row, "author", 2),
            "text": row_get(row, "text", 3),
            "price": row_get(row, "price", 4),
            "currency": row_get(row, "currency", 5),
            "price_raw": row_get(row, "price_raw", 6),
            "phone": row_get(row, "phone", 7),
            "phone_raw": row_get(row, "phone_raw", 8),
            "timestamp": row_get(row, "timestamp", 9),
            "likes": row_get(row, "likes", 10, 0),
            "url": row_get(row, "url", 11),
            "category": row_get(row, "category", 12),
            "scraped_at": row_get(row, "scraped_at", 13),
            "group_name": row_get(row, "group_name", 14),
        }

        pid = post["post_id"]
        img_rows = conn.execute("""
            SELECT post_id, url, local_path,
                   cloudinary_url, cloudinary_id,
                   thumb_url, width, height,
                   bytes_size, position
            FROM images
            WHERE post_id = ?
            ORDER BY position
        """, (pid,)).fetchall()

        post["images"] = []
        for img in img_rows:
            post["images"].append({
                "url": get_image_url(img, "full"),
                "thumbnail": get_image_url(
                    img, "thumbnail"
                ),
                "width": row_get(img, "width", 6, 0),
                "height": row_get(img, "height", 7, 0),
            })

        results.append(post)

    conn.close()
    return results


def get_insert_stats() -> dict:
    ensure_tables()
    conn = get_conn()

    row = conn.execute(
        "SELECT COUNT(*) FROM posts"
    ).fetchone()
    total_posts = row_get(row, "n", 0, 0)

    row = conn.execute(
        "SELECT COUNT(*) FROM images"
    ).fetchone()
    total_images = row_get(row, "n", 0, 0)

    row = conn.execute(
        "SELECT COUNT(*) FROM images "
        "WHERE cloudinary_url != '' "
        "AND cloudinary_url IS NOT NULL"
    ).fetchone()
    with_cloudinary = row_get(row, "n", 0, 0)

    group_rows = conn.execute("""
        SELECT g.group_id, g.name,
               COUNT(p.post_id) as post_count
        FROM groups g
        LEFT JOIN posts p ON g.group_id = p.group_id
        GROUP BY g.group_id
        ORDER BY post_count DESC
    """).fetchall()

    groups = []
    for g in group_rows:
        groups.append({
            "group_id": row_get(g, "group_id", 0),
            "name": row_get(g, "name", 1),
            "post_count": row_get(g, "post_count", 2, 0),
        })

    cat_rows = conn.execute("""
        SELECT category, COUNT(*) as count
        FROM posts
        WHERE category != ''
        GROUP BY category
        ORDER BY count DESC
    """).fetchall()

    categories = []
    for c in cat_rows:
        categories.append({
            "category": row_get(c, "category", 0),
            "count": row_get(c, "count", 1, 0),
        })

    conn.close()

    return {
        "total_posts": total_posts,
        "total_images": total_images,
        "with_cloudinary": with_cloudinary,
        "storage": "Turso" if is_turso_configured()
                   else "SQLite",
        "cloudinary": "habilitado"
                      if is_cloudinary_configured()
                      else "deshabilitado",
        "groups": groups,
        "categories": categories,
    }


# ═══════════════════════════════════════════════════════════
# TEST
# ═══════════════════════════════════════════════════════════

def test():
    print(f"\n{'═' * 62}")
    print(f"  TEST — db_insert_service")
    print(f"{'═' * 62}")

    from turso_client import test_connection as test_db
    from cloudinary_upload import test_connection as test_cloud

    print(f"\n  Conexiones:")
    db_ok = test_db()
    cloud_ok = test_cloud()

    print(f"\n  Tablas:")
    ensure_tables()
    print(f"  ✅ Tablas listas")

    print(f"\n  Test inserción:")
    test_post = {
        "post_id": "test_00000000001",
        "group_id": "test_group",
        "group_name": "Grupo de Prueba",
        "author": "Test User",
        "text": "Se vende celular de prueba "
                "precio 100 mil pesos",
        "price": 100000,
        "currency": "COP",
        "price_raw": "100 mil pesos",
        "phone": "",
        "phone_raw": "",
        "images": [],
        "timestamp": "1h",
        "likes": 0,
        "url": "https://facebook.com/test",
        "scraped_at": datetime.now().isoformat(),
    }

    result = insert_post(test_post, category="venta")
    print(f"  Insertado: {result['success']}")
    print(f"  Storage:   {result['storage']}")
    print(f"  Error:     {result['error']}")

    exists = post_exists("test_00000000001")
    print(f"  Existe:    {exists}")

    print(f"\n  Estadísticas:")
    stats = get_insert_stats()
    print(f"  Posts:        {stats['total_posts']}")
    print(f"  Imágenes:     {stats['total_images']}")
    print(f"  Cloudinary:   {stats['with_cloudinary']}")
    print(f"  Storage:      {stats['storage']}")

    for g in stats["groups"]:
        print(f"    • {g['name']}: {g['post_count']}")

    if stats["categories"]:
        for c in stats["categories"]:
            print(f"    • {c['category']}: {c['count']}")

    # Limpiar test
    conn = get_conn()
    conn.execute(
        "DELETE FROM posts WHERE post_id = ?",
        ("test_00000000001",)
    )
    conn.execute(
        "DELETE FROM groups WHERE group_id = ?",
        ("test_group",)
    )
    conn.commit()
    conn.close()

    if is_turso_configured():
        sync_to_cloud()

    print(f"\n  🧹 Post de prueba eliminado")

    print(f"\n{'═' * 62}")
    print(f"  ✅ Test completo")
    print(f"{'═' * 62}")


if __name__ == "__main__":
    test()
