# src/casigua_scraper/dedup.py
"""
Sistema de deduplicación para evitar re-scrapear posts.
Guarda IDs ya scrapeados y los verifica antes de visitar.
"""

import json
import os
import hashlib
from datetime import datetime, timedelta
from pathlib import Path


DEDUP_FILE = "data/scraped_index.json"


def load_index() -> dict:
    """Carga el índice de posts ya scrapeados"""
    if os.path.exists(DEDUP_FILE):
        with open(DEDUP_FILE, 'r') as f:
            return json.load(f)
    return {
        "post_ids": {},       # {post_id: timestamp}
        "content_hashes": {}, # {hash_del_texto: timestamp}
        "stats": {
            "total_scraped": 0,
            "total_skipped": 0,
            "last_cleanup": None,
        }
    }


def save_index(index: dict):
    """Guarda el índice"""
    os.makedirs("data", exist_ok=True)
    with open(DEDUP_FILE, 'w') as f:
        json.dump(index, f, indent=2, default=str)


def is_scraped(post_id: str, index: dict) -> bool:
    """¿Ya fue scrapeado este post_id?"""
    return post_id in index.get("post_ids", {})


def is_duplicate_content(text: str, index: dict) -> bool:
    """
    ¿Ya existe un post con el mismo contenido?
    Útil cuando el mismo post aparece con IDs diferentes
    (compartidos, cross-posted, etc.)
    """
    if not text or len(text) < 20:
        return False

    # Hash de los primeros 200 chars del texto limpio
    content_hash = hashlib.md5(
        text[:200].lower().strip().encode()
    ).hexdigest()[:16]

    return content_hash in index.get("content_hashes", {})


def mark_scraped(post_id: str, text: str, index: dict):
    """Marca un post como scrapeado"""
    now = datetime.now().isoformat()

    # Por ID
    index.setdefault("post_ids", {})[post_id] = now

    # Por contenido
    if text and len(text) >= 20:
        content_hash = hashlib.md5(
            text[:200].lower().strip().encode()
        ).hexdigest()[:16]
        index.setdefault("content_hashes", {})[content_hash] = now

    # Stats
    index.setdefault("stats", {})["total_scraped"] = \
        index["stats"].get("total_scraped", 0) + 1


def mark_skipped(index: dict):
    """Registra que se saltó un post duplicado"""
    index.setdefault("stats", {})["total_skipped"] = \
        index["stats"].get("total_skipped", 0) + 1


def cleanup_old(index: dict, days: int = 30):
    """
    Limpia entradas más viejas que N días.
    Así el archivo no crece infinitamente.
    Facebook recicla posts viejos muy raramente,
    así que 30 días es seguro.
    """
    cutoff = (datetime.now() - timedelta(days=days)).isoformat()

    before_ids = len(index.get("post_ids", {}))
    before_hashes = len(index.get("content_hashes", {}))

    index["post_ids"] = {
        k: v for k, v in index.get("post_ids", {}).items()
        if v > cutoff
    }
    index["content_hashes"] = {
        k: v for k, v in index.get("content_hashes", {}).items()
        if v > cutoff
    }

    after_ids = len(index["post_ids"])
    after_hashes = len(index["content_hashes"])

    removed = (before_ids - after_ids) + (before_hashes - after_hashes)

    if removed > 0:
        index.setdefault("stats", {})["last_cleanup"] = \
            datetime.now().isoformat()

    return removed


def get_stats(index: dict) -> dict:
    """Estadísticas del índice"""
    return {
        "posts_indexed": len(index.get("post_ids", {})),
        "contents_indexed": len(index.get("content_hashes", {})),
        "total_scraped": index.get("stats", {}).get("total_scraped", 0),
        "total_skipped": index.get("stats", {}).get("total_skipped", 0),
        "last_cleanup": index.get("stats", {}).get("last_cleanup"),
    }
