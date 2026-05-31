# src/casigua_scraper/post_filter.py
"""
Filtro de publicaciones para Casigua Market.
Solo permite posts que sean ventas reales o servicios.
Rechaza consultas, anuncios comunitarios, spam, etc.
"""

import re


# ═══════════════════════════════════════════════════════════
# RESULTADO DEL FILTRO
# ═══════════════════════════════════════════════════════════

class FilterResult:
    def __init__(self, accepted: bool, reason: str = "",
                 category: str = ""):
        self.accepted = accepted
        self.reason = reason
        self.category = category  # tipo de publicación

    def __repr__(self):
        status = "✅" if self.accepted else "❌"
        return f"{status} {self.category}: {self.reason}"


# ═══════════════════════════════════════════════════════════
# CONDICIONES MÍNIMAS (sin estas → rechazo automático)
# ═══════════════════════════════════════════════════════════

def check_author(author: str) -> bool:
    """¿Tiene autor? (incluye participante anónimo)"""
    if not author:
        return False
    if len(author.strip()) < 2:
        return False
    # Aceptar "participante anónimo" y variantes
    anon = [
        'participante anónimo', 'participante anonimo',
        'anónimo', 'anonimo', 'miembro anónimo',
        'publicación anónima',
    ]
    low = author.lower().strip()
    for a in anon:
        if a in low:
            return True
    return True


def check_images(images: list) -> bool:
    """¿Tiene al menos 1 imagen?"""
    return len(images) > 0


# ═══════════════════════════════════════════════════════════
# DETECTORES DE CONTENIDO
# ═══════════════════════════════════════════════════════════

def is_sale_or_service(text: str) -> tuple[bool, str]:
    """
    ¿El post es una venta de bien o servicio?
    Retorna (es_venta, categoría)
    """
    low = text.lower()

    # ── Palabras clave de VENTA ─────────────────────────
    sale_words = [
        # Venta directa
        'se vende', 'vendo', 'vendo!', 'vendido',
        'en venta', 'a la venta', 'venta de',
        'se cambia', 'para la venta', 'se oferta',
        'disponible para venta', 'precio de',
        # Ofertas
        'oferta', 'ofertas', 'ofrezco', 'ofrecemos',
        'oferta especial', 'liquidación',
        'remate', 'remates', 'en remate',
        'descuento', 'descuentos', 'rebaja',
        'promo', 'promoción', 'promociones',
        'barato', 'barata', 'baratos', 'baratas',
        'oportunidad', 'ganga', 'regalo',
        # Stock / disponibilidad
        'disponible', 'disponibles', 'en stock',
        'últimas unidades', 'última unidad',
        'hay disponibilidad', 'separar ya',
        # Cambio / permuta
        'cambio por', 'intercambio', 'permuta',
        'se cambia por', 'buen negocio',     
        'negocio listo',      
        'negocio de',         
        'negocio en venta',
        # Envío / delivery
        'delivery', 'a domicilio', 'envío gratis',
        'hacemos envíos', 'delivery gratis',
        'se entrega', 'retiro en',
        # Pago
        'pago móvil', 'transferencia', 'efectivo',
        'acepto pago', 'forma de pago',
        'pal cambio', 'por cambio', 'hago cambio',
        'cambio por', 'intercambio', 'permuta',
        'se cambia', 'se cambia por',
        'doy diferencia', 'solo cambio',
        'cambio referencia', 'referencia',
    ]

    # ── Palabras clave de SERVICIO ──────────────────────
    service_words = [
        # Servicios generales
        'servicio de', 'ofrezco servicio', 'servicios',
        'trabajo de', 'trabajamos', 'realizamos',
        # Reparación
        'reparo', 'reparamos', 'reparación', 'arreglo',
        'arreglo de', 'arreglos', 'reparaciones',
        'mantenimiento', 'mantenemos',
        # Comida
        'vendo comida', 'venta de comida',
        'almuerzo', 'almuerzos', 'desayuno', 'cena',
        'menu del día', 'menú', 'comida preparada',
        'torta', 'tortas', 'pastel', 'pasteles',
        'empanadas', 'arepas', 'pizzas', 'hamburguesas',
        'pollo asado', 'parrilla', 'asado',
        'comida rápida', 'panadería', 'repostería',
        'dulces', 'postres', 'helados', 'jugos',
        'batidos', 'refrescos', 'bebidas',
        'snacks', 'bocadillos', 'papas',
        # Transporte
        'transporte', 'flete', 'fletes', 'mudanza',
        'acarreo', 'viaje', 'viajes', 'taxi',
        # Construcción / mantenimiento
        'construcción', 'construimos', 'albañilería',
        'plomería', 'plomero', 'electricidad',
        'electricista', 'pintura', 'pintamos',
        'carpintería', 'carpintero', 'herrero',
        'soldadura', 'soldamos',
        # Tecnología
        'reparo celulares', 'reparación de celular',
        'arreglo computadora', 'formateo',
        'instalación de', 'configuración',
        # Belleza
        'corte de cabello', 'barbería', 'peluquería',
        'maquillaje', 'uñas', 'manicure', 'pedicure',
        'cejas', 'depilación', 'estética',
        # Salud
        'consulta médica', 'odontología', 'nutrición',
        'fisioterapia', 'terapia',
        # Educación
        'clases de', 'clases particulares',
        'tutoría', 'tutorías', 'enseño', 'enseñamos',
        # Limpieza
        'limpieza', 'limpiamos', 'lavandería', 'lavado',
        'lavamos', 'aseo',
        # Alquiler
        'alquilo', 'alquiler', 'se alquila',
        'arriendo', 'se arrienda',
    ]

    # ── Palabras clave de PRECIO (indica venta) ─────────
    price_words = [
        'precio', 'precios', 'costo', 'costos',
        'valor', 'vale', 'cuesta',
        'bs', 'bolívares', 'bolivares',
        'dólares', 'dolares', 'pesos',
        '$', 'usd', 'cop',
        'mil ', 'millones',
        'negociable', 'fijo', 'consultar precio',
    ]

    # ── Palabras clave de PRODUCTOS específicos ─────────
    product_words = [
        # Electrónica
        'celular', 'teléfono', 'iphone', 'samsung',
        'tablet', 'laptop', 'computadora', 'pc',
        'televisor', 'tv', 'monitor', 'parlante',
        'audífonos', 'cargador', 'batería',
        # Vehículos
        'carro', 'moto', 'vehículo', 'camioneta',
        'camión', 'bicicleta', 'bici', 'llantas',
        'repuesto', 'repuestos', 'accesorio',
        # Hogar
        'nevera', 'refrigerador', 'lavadora',
        'estufa', 'microondas', 'ventilador',
        'aire acondicionado', 'colchón', 'cama',
        'sofá', 'mesa', 'silla', 'estante',
        'armario', 'ropero', 'cocina', 'comedor',
        'mueble', 'muebles', 'decoración',
        # Ropa
        'ropa', 'vestido', 'camisa', 'pantalón',
        'zapatos', 'tenis', 'bolso', 'cartera',
        # Inmuebles
        'casa', 'apartamento', 'apto', 'terreno',
        'local', 'oficina', 'habitación',
        # Otros
        'vehículo', 'mascota', 'animal',
        'herramienta', 'herramientas',
        'equipo', 'maquinaria', 'insumo',
    ]

    # ── Buscar coincidencias ────────────────────────────

    found_categories = []

    for w in sale_words:
        if w in low:
            found_categories.append('venta')
            break

    for w in service_words:
        if w in low:
            found_categories.append('servicio')
            break

    for w in price_words:
        if w in low:
            found_categories.append('con_precio')
            break

    for w in product_words:
        if w in low:
            found_categories.append('producto')
            break

    if not found_categories:
        return False, ""

    category = found_categories[0]
    if 'servicio' in found_categories:
        category = 'servicio'
    elif 'venta' in found_categories:
        category = 'venta'
    elif 'producto' in found_categories:
        category = 'venta'

    return True, category


def is_rejected_content(text: str) -> tuple[bool, str]:
    low = text.lower()

    # ── CONSULTAS ───────────────────────────────────────
    question_patterns = [
        # ... todos los que ya tenés ...

        # NUEVOS:
        r'¿?\s*(que|qué)\s+negocio\s+propone',
        r'¿?\s*propone[nr]?\s+negocio',
        r'¿?\s*(que|qué)\s+negocio\s+(hago|hacemos|pongo)',
    ]

    question_starters = [
        # ... todos los que ya tenés ...

        # NUEVOS:
        'que negocio propones', 'qué negocio propones',
        'que negocio hacemos', 'negocio propones',
    ]

    # ── SOLIDARIDAD (CON EXCEPCIÓN DE VENTA) ────────────
    # NUEVO: verificar solidaridad CON MÁS PRECISIÓN
    solidarity_patterns = [
        'solidaridad', 'solidario',
        'donación', 'donaciones', 'donar',
        'donamos',
        'ayuda humanitaria', 'ayuda social',
        'colecta', 'recolecta', 'recolección',
        'apoyo social', 'ayuda comunitaria',
        'fundación', 'fundacion',
        'campaña de', 'campaña solidaria',
        'recogida de',
        'voluntario', 'voluntarios', 'voluntariado',
        'causa social', 'causa benéfica',
    ]
    for w in solidarity_patterns:
        if w in low:
            # NUEVO: verificar si REALMENTE es venta
            # Buscar palabras de venta FUERTES
            # (no solo "ropa" que es un producto)
            strong_sale = [
                'se vende', 'vendo', 'en venta',
                'a la venta', 'precio', 'cuesta',
                'vale', '$', 'pesos', 'dólares',
                'oferta', 'ofrezco',
            ]
            has_strong_sale = any(s in low for s in strong_sale)
            if not has_strong_sale:
                return True, "solidaridad"

    # ── NOTICIAS / INFORMACIÓN COMUNITARIA ───────────────
    news_patterns = [
        'informamos que', 'se informa',
        'comunicado', 'comunicamos',
        'aviso comunitario', 'aviso público',
        'aviso importante', 'aviso general',
        'corte de luz', 'corte de agua',
        'servicio suspendido',
        'manifestación', 'protesta',
        'reclamo', 'denuncia',
        'persona desaparecida', 'se busca',
        'se busca persona', 'búsqueda de persona',
        'pérdida de', 'perdí', 'extravíe', 'quien tiene',
    ]
    for w in news_patterns:
        if w in low:
            has_sale, _ = is_sale_or_service(text)
            if not has_sale:
                return True, "noticia_info"

    # ── EMPLEO / OFERTAS LABORALES ──────────────────────
    job_patterns = [
        'se busca personal', 'buscamos personal',
        'oferta de empleo', 'oferta laboral',
        'vacante', 'vacantes',
        'contratamos', 'necesitamos personal',
        'hoja de vida', 'currículum', 'curriculum',
        'cv ', 'cv:',
    ]
    for w in job_patterns:
        if w in low:
            return True, "oferta_empleo"

    # ── BÚSQUEDA DE EMPLEO ──────────────────────────────
    job_search_patterns = [
        'busco trabajo', 'buscando trabajo',
        'necesito trabajo', 'disponible para trabajar',
        'ofrezco mis servicios como',
        'a la orden para trabajar',
        'busco empleo', 'buscando empleo',
    ]
    for w in job_search_patterns:
        if w in low:
            return True, "busqueda_empleo"

    # ── SPAM / AUTOMATIZADO ─────────────────────────────
    spam_patterns = [
        'comenta', 'comenta abajo', 'comenta ahora',
        'etiqueta', 'etiqueta a', 'comparte',
        'dale like', 'dale compartir',
        'link en mi perfil', 'link en bio',
        'gana dinero', 'ganar dinero desde casa',
        'trabaja desde casa', 'ingreso pasivo',
        'afiliado', 'afiliación',
        'crypto', 'bitcoin', 'trading',
        'inversión segura', 'invierte conmigo',
        'hazte rico', 'millonario',
        'sorteo', 'ganador', 'felicidades al ganador',
    ]
    for w in spam_patterns:
        if w in low:
            return True, "spam"

    return False, ""


def has_price_or_value(text: str) -> bool:
    """¿Menciona precio, valor o costo?"""
    low = text.lower()

    # Símbolos de precio
    if re.search(r'\$\s?\d', text):
        return True
    if re.search(r'\d+\s*(pesos?|dólares?|dolares?|bs|bolívares?)',
                 low):
        return True
    if re.search(r'\d+\s*(mil|millones)', low):
        return True

    # Palabras de precio
    price_words = [
        'precio', 'precios', 'costo', 'valor',
        'vale', 'cuesta', 'negociable',
        'consultar', 'consulte', 'consultar precio',
        'a convenir', 'precio a convenir',
        'por solo', 'desde', 'a partir de',
    ]
    for w in price_words:
        if w in low:
            return True

    return False


def has_description(text: str) -> bool:
    """¿Tiene una descripción mínima del producto/servicio?"""
    if not text:
        return False

    clean = re.sub(r'[^\w\s]', '', text).strip()
    words = clean.split()

    return len(words) >= 4


# ═══════════════════════════════════════════════════════════
# VALIDADOR PRINCIPAL
# ═══════════════════════════════════════════════════════════

def validate_post(post: dict) -> FilterResult:
    author = post.get("author", "")
    images = post.get("images", [])
    text = post.get("text", "")

    if text == "(solo foto, sin texto)":
        text = ""

    # 1. Autor
    if not check_author(author):
        return FilterResult(
            False, f"Sin autor (\"{author}\")", "sin_autor"
        )

    # 2. Imágenes (OBLIGATORIO: filtro fundamental)
    if not check_images(images):
        return FilterResult(
            False, "Sin fotos", "sin_fotos"
        )

    # 3. Descripción (mínimo 4 palabras)
    if not has_description(text):
        return FilterResult(
            False, "Sin descripción o muy corta",
            "sin_descripcion"
        )

    # 4. Contenido rechazado
    rejected, reason = is_rejected_content(text)
    if rejected:
        return FilterResult(
            False, f"Rechazado: {reason}", reason
        )

    # 5. Es venta o servicio
    is_sale, category = is_sale_or_service(text)
    if not is_sale:
        # Venta implícita: fotos + precio pero sin palabras de venta
        if has_price_or_value(text):
            return FilterResult(
                True, "Venta implícita (precio detectado)", "venta"
            )
        return FilterResult(
            False,
            "No parece ser venta ni servicio",
            "no_venta"
        )

    # 6. Precio
    has_price = has_price_or_value(text)

    if has_price:
        return FilterResult(
            True, f"Venta/servicio con precio", category
        )
    else:
        return FilterResult(
            True,
            f"Venta/servicio (sin precio explícito)",
            category
        )
# ═══════════════════════════════════════════════════════════
# TEST
# ═══════════════════════════════════════════════════════════

def test():
    """Prueba el filtro con ejemplos reales"""
    test_cases = [
        # DEBE ACEPTAR ✅
        {
            "author": "Ismael Pacheco Rincón",
            "images": ["img1.jpg"],
            "text": "Se vende Mitsubishi Sigma año 92 "
                    "en 1500 dólares está bueno de todo",
            "expected": True,
        },
        {
            "author": "Anika Santos",
            "images": ["img1.jpg"],
            "text": "Pasoletrica como nueva poco uso "
                    "tiene todo al día precio 80 mil pesos",
            "expected": True,
        },
        {
            "author": "Andrea Torres",
            "images": ["img1.jpg", "img2.jpg"],
            "text": "Se vende comedor 6 sillas mesa de "
                    "vidrio precio a convenir",
            "expected": True,
        },
        {
            "author": "Maria Lopez",
            "images": ["img1.jpg"],
            "text": "Vendo empanadas de carne, pollo y "
                    "queso a $2000 pesos la docena delivery gratis",
            "expected": True,
        },
        {
            "author": "Participante Anónimo",
            "images": ["img1.jpg"],
            "text": "Ofrezco servicio de plomería "
                    "reparaciones precio consultar",
            "expected": True,
        },
        {
            "author": "Pedro Perez",
            "images": ["img1.jpg"],
            "text": "Samsung a23 con 128 de almacenamiento "
                    "y es 5g en 380 para ya",
            "expected": True,
        },
        {
            "author": "K'eren Martinez",
            "images": ["img1.jpg"],
            "text": "Edredones de 6 piezas la medida de "
                    "120 tiene un valor de $350",
            "expected": True,
        },
        {
            "author": "Solimar Carolina",
            "images": ["img1.jpg"],
            "text": "Set de primer día 30 mil pesos "
                    "hay set de 8 9 y 10 prendas",
            "expected": True,
        },
        {
            "author": "Nimroth Alvatez",
            "images": ["img1.jpg", "img2.jpg"],
            "text": "Se vende casa en casigua el cubo "
                    "sector las 6 casas precio 2650 dólares",
            "expected": True,
        },
        {
            "author": "Fran JH Jose Reyes",
            "images": ["img1.jpg"],
            "text": "Q hay pal cambio referencia lechuza "
                    "doy diferencia nada de SBR",
            "expected": True,  # "cambio" = venta/permuta
        },
        # DEBE RECHAZAR ❌
        {
            "author": "",
            "images": ["img1.jpg"],
            "text": "Se vende algo",
            "expected": False,
        },
        {
            "author": "Desconocido",
            "images": ["img1.jpg"],
            "text": "Se vende algo",
            "expected": False,
        },
        {
            "author": "Pedro",
            "images": [],
            "text": "Se vende celular samsung precio 200",
            "expected": False,
        },
        {
            "author": "Pedro",
            "images": ["img1.jpg"],
            "text": "",
            "expected": False,
        },
        {
            "author": "Pedro",
            "images": ["img1.jpg"],
            "text": "corto",
            "expected": False,
        },
        {
            "author": "Pedro",
            "images": ["img1.jpg"],
            "text": "Quién sabe dónde venden repuestos "
                    "de moto por aquí?",
            "expected": False,
        },
        {
            "author": "Pedro",
            "images": ["img1.jpg"],
            "text": "Alguien sabe donde queda la iglesia "
                    "de casigua?",
            "expected": False,
        },
        {
            "author": "Pedro",
            "images": ["img1.jpg"],
            "text": "Me recomiendan un buen mecánico "
                    "por la zona?",
            "expected": False,
        },
        {
            "author": "Pedro",
            "images": ["img1.jpg"],
            "text": "Reunión comunitaria este sábado "
                    "en la plaza principal",
            "expected": False,
        },
        {
            "author": "Pedro",
            "images": ["img1.jpg"],
            "text": "Inscripciones abiertas para el "
                    "torneo de fútbol",
            "expected": False,
        },
        {
            "author": "Pedro",
            "images": ["img1.jpg"],
            "text": "Campaña solidaria de recolección "
                    "de ropa para damnificados",
            "expected": False,
        },
        {
            "author": "Pedro",
            "images": ["img1.jpg"],
            "text": "Informamos que habrá corte de agua "
                    "el próximo martes",
            "expected": False,
        },
        {
            "author": "Pedro",
            "images": ["img1.jpg"],
            "text": "Busco trabajo tengo experiencia "
                    "en construcción documentos al día",
            "expected": False,
        },
        {
            "author": "Pedro",
            "images": ["img1.jpg"],
            "text": "Se busca personal para restaurante "
                    "experiencia mínima 1 año",
            "expected": False,
        },
        {
            "author": "Valeria Vergara",
            "images": ["img1.jpg"],
            "text": "Los Mejores Servidores Dedicados",
            "expected": False,
        },
        {
            "author": "Pedro",
            "images": ["img1.jpg"],
            "text": "Gente de casigua ya es hora de "
                    "actuar ya no nos dejemos",
            "expected": False,
        },
        {
            "author": "Jorge Bravo",
            "images": ["img1.jpg"],
            "text": "Install ChatGPT Desktop & Get "
                    "1 Year FREE",
            "expected": False,
        },
        {
            "author": "Jose Boscan",
            "images": ["img1.jpg"],
            "text": "2026 mes 04 que negocio propones",
            "expected": False,
        },
    ]

    print(f"\n{'═' * 62}")
    print(f"  TEST DEL FILTRO DE PUBLICACIONES")
    print(f"{'═' * 62}")

    passed = 0
    failed = 0

    for i, case in enumerate(test_cases, 1):
        post = {
            "author": case["author"],
            "images": case["images"],
            "text": case["text"],
        }
        result = validate_post(post)
        expected = case["expected"]

        ok = result.accepted == expected
        status = "✅" if ok else "❌ FAIL"

        if ok:
            passed += 1
        else:
            failed += 1

        print(f"\n  [{i:02d}] {status}")
        print(f"       Author: {case['author'][:30]}")
        print(f"       Text:   {case['text'][:50]}")
        print(f"       Result: {result}")

        if not ok:
            print(f"       ⚠️ Esperaba: "
                  f"{'aceptado' if expected else 'rechazado'}")

    print(f"\n{'═' * 62}")
    print(f"  RESULTADO: {passed}/{passed+failed} passed")
    if failed:
        print(f"  ❌ {failed} tests fallaron")
    else:
        print(f"  ✅ Todos los tests pasaron")
    print(f"{'═' * 62}")


if __name__ == "__main__":
    test()
