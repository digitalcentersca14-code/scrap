# src/casigua_scraper/cloudinary_upload.py
"""
Sube imágenes a Cloudinary.
Retorna URL permanente + datos de la imagen.
"""

import os
import re
import time
import random
import requests
import cloudinary
import cloudinary.uploader
from dotenv import load_dotenv

load_dotenv() 

# ═══════════════════════════════════════════════════════════
# CONFIGURACIÓN
# ═══════════════════════════════════════════════════════════

cloudinary.config(
    cloud_name=os.getenv("CLOUDINARY_CLOUD_NAME"),
    api_key=os.getenv("CLOUDINARY_API_KEY"),
    api_secret=os.getenv("CLOUDINARY_API_SECRET"),
    secure=True,
)


def is_configured() -> bool:
    """¿Están las credenciales de Cloudinary configuradas?"""
    return all([
        os.getenv("CLOUDINARY_CLOUD_NAME"),
        os.getenv("CLOUDINARY_API_KEY"),
        os.getenv("CLOUDINARY_API_SECRET"),
    ])


# ═══════════════════════════════════════════════════════════
# SUBIR IMAGEN DESDE URL
# ═══════════════════════════════════════════════════════════

def upload_from_url(
    image_url: str,
    post_id: str,
    index: int,
) -> dict | None:
    """
    Sube una imagen de Facebook CDN a Cloudinary.

    Retorna:
    {
        "public_id": "casigua/151585648.../0",
        "url": "https://res.cloudinary.com/.../0.jpg",
        "width": 1080,
        "height": 1350,
        "format": "jpg",
        "bytes": 85432,
    }
    o None si falla.
    """
    folder = f"casigua/{post_id}"
    public_id = f"{folder}/{index}"

    try:
        result = cloudinary.uploader.upload(
            image_url,
            public_id=public_id,
            folder=None,  # ya incluido en public_id
            overwrite=False,
            resource_type="image",
            # Transformaciones automáticas
            quality="auto",
            fetch_format="auto",
        )

        return {
            "public_id": result.get("public_id"),
            "url": result.get("secure_url"),
            "width": result.get("width"),
            "height": result.get("height"),
            "format": result.get("format"),
            "bytes": result.get("bytes"),
        }

    except Exception as e:
        print(f"      ⚠️ Cloudinary error: {e}")
        return None


# ═══════════════════════════════════════════════════════════
# SUBIR IMAGEN DESDE ARCHIVO LOCAL
# ═══════════════════════════════════════════════════════════

def upload_from_file(
    local_path: str,
    post_id: str,
    index: int,
) -> dict | None:
    """
    Sube una imagen local a Cloudinary.
    """
    folder = f"casigua/{post_id}"
    public_id = f"{folder}/{index}"

    try:
        result = cloudinary.uploader.upload(
            local_path,
            public_id=public_id,
            folder=None,
            overwrite=False,
            resource_type="image",
            quality="auto",
            fetch_format="auto",
        )

        return {
            "public_id": result.get("public_id"),
            "url": result.get("secure_url"),
            "width": result.get("width"),
            "height": result.get("height"),
            "format": result.get("format"),
            "bytes": result.get("bytes"),
        }

    except Exception as e:
        print(f"      ⚠️ Cloudinary error: {e}")
        return None


# ═══════════════════════════════════════════════════════════
# SUBIR TODAS LAS IMÁGENES DE UN POST
# ═══════════════════════════════════════════════════════════

def upload_post_images(
    post_id: str,
    image_urls: list[str],
) -> list[dict]:
    """
    Sube todas las imágenes de un post.
    Retorna lista de dicts con URLs de Cloudinary.
    """
    if not image_urls:
        return []

    results = []

    for i, url in enumerate(image_urls):
        # Subir directamente desde la URL de Facebook
        data = upload_from_url(url, post_id, i)

        if data:
            results.append(data)
        else:
            # Fallback: si falla subir desde URL,
            # intentar desde archivo local
            import glob
            local_files = glob.glob(
                f"data/images/{post_id}/{i}.*"
            )
            if local_files:
                data = upload_from_file(
                    local_files[0], post_id, i
                )
                if data:
                    results.append(data)

        # Delay anti-rate-limit
        if i < len(image_urls) - 1:
            time.sleep(random.uniform(0.5, 1.5))

    return results


# ═══════════════════════════════════════════════════════════
# GENERAR THUMBNAIL URL
# ═══════════════════════════════════════════════════════════

def get_thumbnail_url(cloudinary_url: str,
                      width: int = 400) -> str:
    """
    Genera URL de thumbnail usando transformaciones
    de Cloudinary.
    Ejemplo:
      https://res.cloudinary.com/.../image/upload/...
      → https://res.cloudinary.com/.../image/upload/w_400,c_fill/...
    """
    if not cloudinary_url or "res.cloudinary.com" not in \
            cloudinary_url:
        return cloudinary_url

    return cloudinary_url.replace(
        "/image/upload/",
        f"/image/upload/w_{width},c_fill,q_auto,f_auto/",
    )


# ═══════════════════════════════════════════════════════════
# ESTADÍSTICAS
# ═══════════════════════════════════════════════════════════

def get_usage() -> dict:
    """Obtiene uso de Cloudinary"""
    try:
        result = cloudinary.api.usage()
        return {
            "credits_used": result.get("credits", {}).get(
                "usage", 0
            ),
            "credits_limit": result.get("credits", {}).get(
                "limit", 0
            ),
            "storage_used_mb": round(
                result.get("storage", {}).get("usage", 0)
                / 1024 / 1024, 2
            ),
            "storage_limit_mb": round(
                result.get("storage", {}).get("limit", 0)
                / 1024 / 1024, 2
            ),
            "bandwidth_used_mb": round(
                result.get("bandwidth", {}).get("usage", 0)
                / 1024 / 1024, 2
            ),
        }
    except Exception:
        return {"error": "No se pudo obtener uso"}


# ═══════════════════════════════════════════════════════════
# TEST
# ═══════════════════════════════════════════════════════════

def test_connection():
    """Prueba la conexión a Cloudinary"""
    if not is_configured():
        print("  ❌ Cloudinary no configurado")
        print("  Agregá estas variables a .env:")
        print("    CLOUDINARY_CLOUD_NAME=xxx")
        print("    CLOUDINARY_API_KEY=xxx")
        print("    CLOUDINARY_API_SECRET=xxx")
        return False

    try:
        usage = get_usage()
        if "error" in usage:
            print(f"  ❌ {usage['error']}")
            return False

        print(f"  ✅ Cloudinary conectado")
        print(f"     Storage: {usage['storage_used_mb']} MB "
              f"/ {usage['storage_limit_mb']} MB")
        print(f"     Bandwidth: {usage['bandwidth_used_mb']} MB")
        return True
    except Exception as e:
        print(f"  ❌ Error: {e}")
        return False


if __name__ == "__main__":
    print(f"\n  🧪 Test Cloudinary:")
    test_connection()
