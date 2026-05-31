# src/casigua_scraper/turso_client.py
"""
Cliente de Turso para Casigua Market.
Compatible con sqlite3 — solo cambia la conexión.
"""

import os
from dotenv import load_dotenv

load_dotenv()

# ═══════════════════════════════════════════════════════════
# DETECTAR MODO
# ═══════════════════════════════════════════════════════════

def is_turso_configured() -> bool:
    return bool(os.getenv("TURSO_URL")) \
        and bool(os.getenv("TURSO_AUTH_TOKEN"))


# ═══════════════════════════════════════════════════════════
# CONEXIÓN
# ═══════════════════════════════════════════════════════════

def get_conn():
    if is_turso_configured():
        return _get_turso_conn()
    else:
        return _get_local_conn()


def _get_turso_conn():
    import libsql_experimental as libsql

    url = os.getenv("TURSO_URL")
    token = os.getenv("TURSO_AUTH_TOKEN")

    conn = libsql.connect(
        "data/casigua_local.db",
        sync_url=url,
        auth_token=token,
    )

    conn.sync()
    return conn


def _get_local_conn():
    import sqlite3

    os.makedirs("data", exist_ok=True)
    conn = sqlite3.connect("data/casigua.db")
    conn.row_factory = sqlite3.Row
    return conn


# ═══════════════════════════════════════════════════════════
# HELPER: Obtener valor de un row por nombre o índice
# ═══════════════════════════════════════════════════════════

def row_get(row, key: str, index: int = 0, default=None):
    """
    Obtiene un valor de un row de resultado.
    Funciona con sqlite3.Row (dict-like) y con
    tuplas de libsql.
    """
    try:
        # sqlite3.Row soporta acceso por nombre
        return row[key]
    except (KeyError, TypeError):
        try:
            # Tupla: acceso por índice
            return row[index]
        except (IndexError, TypeError):
            return default


# ═══════════════════════════════════════════════════════════
# SINCRONIZAR
# ═══════════════════════════════════════════════════════════

def sync_to_cloud():
    if not is_turso_configured():
        return False

    try:
        import libsql_experimental as libsql

        url = os.getenv("TURSO_URL")
        token = os.getenv("TURSO_AUTH_TOKEN")

        conn = libsql.connect(
            "data/casigua_local.db",
            sync_url=url,
            auth_token=token,
        )
        conn.sync()
        conn.close()
        return True
    except Exception:
        return False


# ═══════════════════════════════════════════════════════════
# TEST
# ═══════════════════════════════════════════════════════════

def test_connection():
    if is_turso_configured():
        print("  🔗 Modo: Turso (cloud)")
    else:
        print("  💾 Modo: SQLite local")

    try:
        conn = get_conn()
        row = conn.execute(
            "SELECT COUNT(*) as n FROM posts"
        ).fetchone()
        count = row_get(row, "n", 0)
        mode = "Turso" if is_turso_configured() else "SQLite"
        print(f"  ✅ {mode} conectado — {count} posts")
        conn.close()
        return True
    except Exception as e:
        print(f"  ❌ Error: {e}")
        return False


if __name__ == "__main__":
    print(f"\n  🧪 Test Base de Datos:")
    test_connection()
