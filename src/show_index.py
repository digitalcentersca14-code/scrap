# src/casigua_scraper/show_index.py
"""
Muestra el estado del índice de deduplicación.
"""

import json
import os
from datetime import datetime
from debug import load_index, get_stats


def show():
    index = load_index()
    stats = get_stats(index)

    print(f"""
╔══════════════════════════════════════════════════════════╗
║  ESTADO DEL ÍNDICE DE DEDUPLICACIÓN                    ║
╠══════════════════════════════════════════════════════════╣
║                                                          ║
║  Posts indexados:     {stats['posts_indexed']:<33}║
║  Contenidos únicos:  {stats['contents_indexed']:<33}║
║  Total scrapeados:   {stats['total_scraped']:<33}║
║  Duplicados saltados:{stats['total_skipped']:<33}║
║  Última limpieza:    {str(stats['last_cleanup'] or 'Nunca'):<33}║
║                                                          ║
╚══════════════════════════════════════════════════════════╝
    """)

    # Mostrar los últimos 10 posts scrapeados
    post_ids = index.get("post_ids", {})
    if post_ids:
        sorted_ids = sorted(
            post_ids.items(),
            key=lambda x: x[1],
            reverse=True,
        )

        print("  Últimos posts scrapeados:")
        print(f"  {'Post ID':<22} {'Fecha':<22}")
        print(f"  {'─'*22} {'─'*22}")

        for pid, ts in sorted_ids[:10]:
            dt = datetime.fromisoformat(ts)
            print(f"  {pid:<22} {dt.strftime('%Y-%m-%d %H:%M'):<22}")

        if len(sorted_ids) > 10:
            print(f"  ... y {len(sorted_ids) - 10} más")


if __name__ == "__main__":
    show()
