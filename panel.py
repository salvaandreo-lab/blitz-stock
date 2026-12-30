import os
import csv
import html
import shutil
import json
import re
import base64
import unicodedata
import difflib
import datetime
from datetime import timedelta
import time
import hashlib
import streamlit as st
from PIL import Image, ImageEnhance, ImageFilter, ImageOps
import pandas as pd
from google import genai
from google.genai import types

# ==========================================
# 1. CONFIGURACIÓN E INFRAESTRUCTURA
# ==========================================

def normalizar_texto(texto):
    """Normaliza un texto para búsqueda flexible: quita tildes, puntuación,
    sufijos comerciales (S.A., S.L., S.A.U.), normaliza unidades y espacios."""
    if not texto:
        return ""
    t = texto.strip().lower()
    # Quitar tildes/acentos
    t = unicodedata.normalize('NFD', t)
    t = ''.join(c for c in t if unicodedata.category(c) != 'Mn')
    # Quitar sufijos empresariales comunes
    t = re.sub(r'\b(s\.?a\.?u?\.?|s\.?l\.?u?\.?|distribuci[oó]n\s+mayorista|servicio\s+integral\s+de\s+alimentaci[oó]n|distribuidor\s+mayorista)\b', '', t)
    # Normalizar unidades gramaticales comunes (ej: 90gr -> 90 g, 90 grs -> 90 g)
    t = re.sub(r'(\d+)\s*(grs?|gramos?)\b', r'\1 g ', t)
    t = re.sub(r'(\d+)\s*(kgs?|kilos?)\b', r'\1 kg ', t)
    t = re.sub(r'(\d+)\s*(lts?|litros?)\b', r'\1 l ', t)
    # Abreviaturas típicas en albaranes
    t = re.sub(r'\bpeq\b', 'pequena', t)
    # Quitar toda puntuación (comas, puntos, comillas, guiones, etc.)
    t = re.sub(r'[^\w\s]', '', t)
    # Colapsar espacios múltiples
    t = re.sub(r'\s+', ' ', t).strip()
    return t

MAPA_PROVEEDORES_CANONICOS = {
    "makro": "Makro",
    "morales": "Morales",
    "hermanos morales": "Morales",
    "joaquin ayora": "Joaquín Ayora",
    "ayora": "Joaquín Ayora",
    "jasa": "Joaquín Ayora",
    "lucas caballero": "Lucas Caballero",
    "pedro diaz": "Pedro Díaz",
    "pedrodiaz": "Pedro Díaz",
    "macanao": "Macanao",
    "angel linares": "Ángel Linares",
    "la vaca rosa": "La Vaca Rosa",
    "vaca rosa": "La Vaca Rosa",
    "paco rosa": "La Vaca Rosa",
    "aceites manzano": "Aceites Manzano",
    "manzano": "Aceites Manzano",
    "cielo de boca": "Cielo de Boca",
    "nicolas valero": "Nicolás y Valero",
    "nicolas y valero": "Nicolás y Valero",
    "riscales": "Riscales",
    "coca cola": "Coca-Cola",
    "coca-cola": "Coca-Cola",
    "cocacola": "Coca-Cola",
    "cocoa cola": "Coca-Cola",
    "cocoacola": "Coca-Cola",
    "andres marmol": "Andrés Mármol",
}

def normalizar_proveedor(nombre_crudo, cif_crudo=""):
    """Convierte cualquier variante de nombre, CIF, razón social o abreviatura al nombre canónico oficial."""
    try:
        import modulo_proveedores as _mp
        res_dyn = _mp.resolver_proveedor_dinamico(nombre_crudo, cif_crudo=cif_crudo)
        if res_dyn:
            return res_dyn
    except Exception:
        pass
    if not nombre_crudo:
        return "Varios"
    n = normalizar_texto(str(nombre_crudo))
    for clave, canonico in MAPA_PROVEEDORES_CANONICOS.items():
        if clave in n or n in clave:
            return canonico
    return str(nombre_crudo).strip()

# Configuración de clave Gemini (local o Streamlit Secrets)
API_KEY_GOOGLE = ""

def obtener_api_key_gemini():
    """Recupera la clave API activa para Google Gemini."""
    # 1. Streamlit Secrets (Nube o local)
    try:
        if hasattr(st, "secrets") and "GEMINI_API_KEY" in st.secrets:
            k = str(st.secrets["GEMINI_API_KEY"]).strip()
            if k and k != "TU_CLAVE_API_AQUI":
                return k
    except Exception:
        pass
    # 2. Session state si el usuario la introdujo en pantalla
    if st.session_state.get("gemini_api_key"):
        k = str(st.session_state.gemini_api_key).strip()
        if k and k != "TU_CLAVE_API_AQUI":
            return k
    # 3. Variable de entorno
    env_k = os.environ.get("GEMINI_API_KEY", "").strip()
    if env_k and env_k != "TU_CLAVE_API_AQUI":
        return env_k
    return ""

def obtener_cliente_ia():
    k = obtener_api_key_gemini()
    if k:
        try:
            return genai.Client(api_key=k)
        except Exception:
            return None
    return None

try:
    _init_k = obtener_api_key_gemini()
    cliente_ia = genai.Client(api_key=_init_k if _init_k else "PENDIENTE")
except Exception:
    cliente_ia = None

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ARCHIVO_EQUIVALENCIAS = os.path.join(BASE_DIR, "Equivalencias.csv")
ARCHIVO_RECETAS = os.path.join(BASE_DIR, "Recetas.csv")
ARCHIVO_STOCK = os.path.join(BASE_DIR, "Stock_Actual.csv")
ARCHIVO_PRECIOS_VENTA = os.path.join(BASE_DIR, "Precios_Venta.csv")
ARCHIVO_STOCK_MINIMO = os.path.join(BASE_DIR, "Stock_Minimo.csv")
ARCHIVO_HISTORICO_PRECIOS = os.path.join(BASE_DIR, "Historico_Precios.csv")

def _fmt_precio_unit(val):
    """Formatea precios unitarios conservando 3 decimales en artículos <5 € con milésimas reales (ej. Coca-Cola 0.348)."""
    try:
        v = float(val)
    except (ValueError, TypeError):
        return "0.00"
    if abs(v) < 5.0 and abs(round(v, 3) - round(v, 2)) >= 0.0005:
        return f"{v:.3f}"
    return f"{v:.2f}"

def registrar_en_historico_precios(proveedor, sinonimo, maestro, ref, precio, unidad, centro=""):
    try:
        precio_val = float(precio)
        if precio_val <= 0: return False
    except (ValueError, TypeError):
        return False
    proveedor = normalizar_proveedor(proveedor)
    archivo_hist = ARCHIVO_HISTORICO_PRECIOS
    fecha_hoy = pd.Timestamp.now().strftime("%Y-%m-%d")
    try:
        filas_hist = []
        if os.path.isfile(archivo_hist) and os.path.getsize(archivo_hist) > 0:
            with open(archivo_hist, mode='r', newline='', encoding='utf-8-sig') as fr:
                filas_hist = list(csv.reader(fr))
        if not filas_hist:
            filas_hist = [["Fecha", "Proveedor", "Sinonimo", "Producto_Maestro", "Referencia", "Precio", "Unidad", "Centro"]]
        filas_hist.append([fecha_hoy, proveedor, sinonimo, maestro, ref, _fmt_precio_unit(precio_val), unidad, centro])
        with open(archivo_hist, mode='w', newline='', encoding='utf-8-sig') as f:
            writer = csv.writer(f)
            writer.writerows(filas_hist)
            f.flush()
        return True
    except Exception as e_hp:
        print(f"Error registrando histórico precios: {e_hp}")
        return False
CARPETAS_ENTRADA = [
    os.path.join(BASE_DIR, "Albaranes_Pendientes"), 
    os.path.join(BASE_DIR, "Entrada_Juan_Borbon"), 
    os.path.join(BASE_DIR, "Entrada_Ronda_Sur"), 
    os.path.join(BASE_DIR, "Entrada_FoodTruck_1"), 
    os.path.join(BASE_DIR, "Entrada_FoodTruck_2")
]
CARPETA_PROCESADOS = os.path.join(BASE_DIR, "Albaranes_Procesados")
CARPETA_DESCARTADOS = os.path.join(BASE_DIR, "Albaranes_Descartados")
ARCHIVO_COMPRAS_ALBARANES = os.path.join(BASE_DIR, "Registro_Albaranes_Compras.csv")
EXTENSIONES_ALBARAN = ('.png', '.jpg', '.jpeg', '.webp', '.pdf')

CENTROS_BLITZ = [
    "Blitz Juan de Borbón", 
    "Blitz Ronda Sur", 
    "Food Truck Grande", 
    "Food Truck Pequeña"
]
centros_blitz = CENTROS_BLITZ

for carpeta in CARPETAS_ENTRADA + [CARPETA_PROCESADOS, CARPETA_DESCARTADOS]:
    try:
        os.makedirs(carpeta, exist_ok=True)
    except OSError:
        pass

# ==========================================
# 🛡️ MOTOR ANTI-DUPLICADOS DE ALBARANES
# ==========================================
def _es_pdf(ruta_archivo):
    return str(ruta_archivo or "").strip().lower().endswith(".pdf")

def _renderizar_paginas_pdf(ruta_pdf, mejorar_nitidez=False, max_paginas=8):
    """Renderiza páginas de un PDF a imágenes PIL usando PyMuPDF si está disponible."""
    imagenes = []
    try:
        import fitz
        zoom = 2.5 if mejorar_nitidez else 1.8
        mat = fitz.Matrix(zoom, zoom)
        with fitz.open(ruta_pdf) as doc:
            for idx_pag, page in enumerate(doc):
                if idx_pag >= max_paginas:
                    break
                pix = page.get_pixmap(matrix=mat, alpha=False)
                img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
                if mejorar_nitidez:
                    img = ImageOps.autocontrast(img, cutoff=1)
                    img = ImageEnhance.Contrast(img).enhance(1.4)
                    img = ImageEnhance.Sharpness(img).enhance(2.0)
                imagenes.append(img)
    except Exception:
        pass
    return imagenes

def _preparar_contenido_ia(ruta_archivo, mejorar_nitidez=False):
    """Prepara una imagen PIL o un documento PDF para enviarlo a Gemini."""
    if _es_pdf(ruta_archivo):
        with open(ruta_archivo, "rb") as f_pdf:
            return types.Part.from_bytes(data=f_pdf.read(), mime_type="application/pdf")
    return preparar_imagen_ia(ruta_archivo, mejorar_nitidez=mejorar_nitidez)

def _render_preview_albaran(ruta_archivo, caption="", mejorar_nitidez=False):
    """Muestra la vista previa de una imagen o de todas las páginas de un PDF en Streamlit."""
    if _es_pdf(ruta_archivo):
        pags = _renderizar_paginas_pdf(ruta_archivo, mejorar_nitidez=mejorar_nitidez)
        if pags:
            tot = len(pags)
            for idx_p, im_p in enumerate(pags):
                pie = f"{caption} · Pág. {idx_p + 1}/{tot}" if tot > 1 else caption
                st.image(im_p, caption=pie, use_container_width=True)
        else:
            st.info(f"📄 Documento PDF preparado para lectura con IA: **{os.path.basename(ruta_archivo)}**")
    else:
        img_prev = preparar_imagen_ia(ruta_archivo, mejorar_nitidez=True) if mejorar_nitidez else ruta_archivo
        st.image(img_prev, caption=caption, use_container_width=True)

def _descartar_archivos_albaran(ruta_origen, rutas_adjuntas=None):
    """Mueve a Descartados la hoja principal y todas las páginas adjuntas, y las elimina de GitHub."""
    rutas_a_mover = []
    if ruta_origen and os.path.isfile(ruta_origen):
        rutas_a_mover.append(ruta_origen)
    for r_adj in (rutas_adjuntas or []):
        if r_adj and os.path.isfile(r_adj) and r_adj not in rutas_a_mover:
            rutas_a_mover.append(r_adj)

    rutas_del_gh = []
    for r_m in rutas_a_mover:
        nom_m = os.path.basename(r_m)
        rutas_del_gh.append(os.path.relpath(r_m, BASE_DIR).replace("\\", "/"))
        ruta_desc = os.path.join(CARPETA_DESCARTADOS, nom_m)
        if os.path.exists(ruta_desc):
            base_n, ext_n = os.path.splitext(nom_m)
            ruta_desc = os.path.join(CARPETA_DESCARTADOS, f"{base_n}_{int(time.time())}{ext_n}")
        shutil.move(r_m, ruta_desc)
    if rutas_del_gh:
        try:
            from sync_repo import sync_files_batch
            sync_files_batch([], eliminar_rutas=rutas_del_gh, commit_msg="Descartar " + " + ".join(rutas_del_gh))
        except Exception:
            pass

    st.session_state.archivo_actual = ""
    st.session_state.ia_procesada = False
    st.session_state.archivo_segunda_pagina = ""
    st.session_state.archivos_paginas_extra = []

def _sincronizar_archivos_nube(archivos_rel, motivo="Actualización desde panel"):
    """Sincroniza una lista de archivos con GitHub de forma atómica (y fallback individual si hiciera falta)."""
    fallos = []
    try:
        from sync_repo import sync_file, sync_files_batch
        if len(archivos_rel) > 1:
            if not sync_files_batch(list(archivos_rel), commit_msg=motivo):
                fallos.extend(archivos_rel)
            return fallos
        for arch in archivos_rel:
            if not sync_file(arch, motivo):
                fallos.append(arch)
    except Exception as e_sync:
        fallos.append(str(e_sync))
    return fallos

def preparar_imagen_ia(ruta_img, mejorar_nitidez=False):
    """Abre la imagen, corrige orientacion EXIF y opcionalmente mejora nitidez, resolucion y contraste."""
    img = Image.open(ruta_img)
    try:
        img = ImageOps.exif_transpose(img)
    except Exception:
        pass
    if img.mode not in ("RGB", "L"):
        img = img.convert("RGB")
    if mejorar_nitidez:
        if img.mode != "RGB":
            img = img.convert("RGB")
        img.thumbnail((2500, 2500), Image.Resampling.LANCZOS)
        img = ImageOps.autocontrast(img, cutoff=1)
        img = ImageEnhance.Contrast(img).enhance(1.5)
        img = ImageEnhance.Sharpness(img).enhance(2.2)
        img = img.filter(ImageFilter.UnsharpMask(radius=1.5, percent=120, threshold=3))
    else:
        img.thumbnail((2000, 2000), Image.Resampling.LANCZOS)
    return img

def calcular_hash_archivo(ruta):
    """Calcula el hash MD5 de un archivo para detectar imágenes idénticas."""
    if not os.path.isfile(ruta):
        return ""
    hasher = hashlib.md5()
    try:
        with open(ruta, 'rb') as f:
            for chunk in iter(lambda: f.read(65536), b""):
                hasher.update(chunk)
        return hasher.hexdigest()
    except Exception:
        return ""

def _ano_explicito_numero_alb(num_str):
    s = str(num_str or "").strip().lower()
    if not s:
        return None
    m4 = re.findall(r"(?:^|[^0-9])(202[4-9]|203[0-5])(?:$|[^0-9])", s)
    if m4:
        return int(m4[-1])
    m2_sep = re.findall(r"[/-](2[4-9]|3[0-5])$", s)
    if m2_sep:
        return 2000 + int(m2_sep[-1])
    m2_pref = re.match(r"^[a-z]{0,3}(2[4-9]|3[0-5])[/-]", s)
    if m2_pref:
        return 2000 + int(m2_pref.group(1))
    return None


def _ano_fecha_albaran(fecha_str, archivo_str="", id_str=""):
    for txt in (fecha_str,):
        s = str(txt or "").strip()
        m4 = re.search(r"(202[4-9]|203[0-5])", s)
        if m4:
            return int(m4.group(1))
        m2 = re.search(r"^\d{1,2}[./-]\d{1,2}[./-](2[4-9]|3[0-5])$", s)
        if m2:
            return 2000 + int(m2.group(1))
    m_arch = re.search(r"(?:^|[^0-9])(202[4-9]|203[0-5])(?:\d{4}|[^0-9]|$)", str(archivo_str or ""))
    if m_arch:
        return int(m_arch.group(1))
    m_id = re.match(r"^(?:alb|bal|tr)[_-]?(2[4-9]|3[0-5])\d{4}", str(id_str or "").strip().lower())
    if m_id:
        return 2000 + int(m_id.group(1))
    return None


def _fechas_compatibles_albaran(fecha_a, fecha_b, arch_a="", arch_b="", id_a="", id_b=""):
    """Devuelve False si dos registros pertenecen claramente a distintos años (>60 días de diferencia o año distinto)."""
    dt_a = None
    dt_b = None
    for s_raw, setter in ((fecha_a, "a"), (fecha_b, "b")):
        s = str(s_raw or "").strip().replace(".", "/").replace("-", "/")
        for fmt in ("%d/%m/%Y", "%Y/%m/%d", "%d/%m/%y"):
            try:
                parsed = datetime.datetime.strptime(s, fmt).date()
                if setter == "a":
                    dt_a = parsed
                else:
                    dt_b = parsed
                break
            except ValueError:
                continue
    if dt_a is not None and dt_b is not None:
        if dt_a.year != dt_b.year and abs((dt_a - dt_b).days) > 60:
            return False
        return True
    ano_a = _ano_fecha_albaran(fecha_a, arch_a, id_a)
    ano_b = _ano_fecha_albaran(fecha_b, arch_b, id_b)
    if ano_a is not None and ano_b is not None and ano_a != ano_b:
        return False
    return True


def _extraer_variantes_numero_albaran(num_str):
    """Genera variantes comparables (completa y sin prefijo corto de serie) de un nº de albarán."""
    s = str(num_str or "").strip().lower()
    if not s:
        return set(), ""
    compact = re.sub(r'[^a-z0-9]', '', s)
    if compact in ("16785321", "16750420", "785321", "750420", "b75760785", "esb75760785", "1212"):
        return set(), ""
    variantes = set()
    if len(compact) >= 4:
        variantes.add(compact)
    s_sin_ano = re.sub(r'[/-](?:20)?(?:2[4-9]|3[0-5])$', '', s).strip()
    if s_sin_ano and s_sin_ano != s:
        comp_sa = re.sub(r'[^a-z0-9]', '', s_sin_ano)
        if len(comp_sa) >= 4:
            variantes.add(comp_sa)
    tokens = [re.sub(r'[^a-z0-9]', '', t) for t in re.split(r'[\s\-/]+', s_sin_ano or s) if t]
    for idx_t, tok in enumerate(tokens):
        if tok in ("2024", "2025", "2026", "2027", "2028", "2029", "2030"):
            continue
        if len(tok) >= 5 or (idx_t == len(tokens) - 1 and len(tok) >= 4):
            variantes.add(tok)
            sin_ceros = tok.lstrip("0")
            if len(sin_ceros) >= 4:
                variantes.add(sin_ceros)
    if len(compact) >= 5 and compact not in ("2024", "2025", "2026", "2027", "2028", "2029", "2030"):
        sin_ceros = compact.lstrip("0")
        if len(sin_ceros) >= 4:
            variantes.add(sin_ceros)
    if len(compact) >= 7 and compact[0] in "123456789" and compact[1:].isdigit() and compact[1:].startswith("00"):
        variantes.add(compact[1:])
        sin_ceros_m = compact[1:].lstrip("0")
        if len(sin_ceros_m) >= 4:
            variantes.add(sin_ceros_m)
    return variantes, compact


def _numeros_albaran_equivalentes(num_a, num_b):
    """Comprueba si dos números de albarán/factura corresponden al mismo documento aunque varíe la serie, ceros o guiones (protegiendo cambio de año)."""
    a_raw = str(num_a or "").strip().lower()
    b_raw = str(num_b or "").strip().lower()
    if not a_raw or not b_raw:
        return False
    ano_a = _ano_explicito_numero_alb(a_raw)
    ano_b = _ano_explicito_numero_alb(b_raw)
    if ano_a is not None and ano_b is not None and ano_a != ano_b:
        return False
    vars_a, comp_a = _extraer_variantes_numero_albaran(a_raw)
    vars_b, comp_b = _extraer_variantes_numero_albaran(b_raw)
    if not comp_a or not comp_b:
        return False
    if comp_a in ("2024", "2025", "2026", "2027", "2028", "2029", "2030") or comp_b in ("2024", "2025", "2026", "2027", "2028", "2029", "2030"):
        return a_raw == b_raw
    if a_raw == b_raw:
        return True
    if comp_a and comp_b and len(comp_a) >= 4 and comp_a == comp_b:
        return True
    # Soporte para numeraciones bajas de inicio de año (ej. "1" vs "0001", "15" vs "0015", "MA-5" vs "MA-005", "A27/5" vs "A27/005")
    def _norm_bajo(s_in):
        s_t = re.sub(r'[/-](?:20)?(?:2[4-9]|3[0-5])$', '', s_in).strip()
        s_t = re.sub(r'^([a-z]{0,3})(?:20)?(?:2[4-9]|3[0-5])[/-]', r'\1', s_t).strip()
        c_t = re.sub(r'[^a-z0-9]', '', s_t)
        m_b = re.match(r'^([a-z]{0,3})0*(\d{1,4})$', c_t)
        return (m_b.group(1), m_b.group(2)) if m_b else (None, None)

    pref_a, dig_a = _norm_bajo(a_raw)
    pref_b, dig_b = _norm_bajo(b_raw)
    if dig_a and dig_b and dig_a == dig_b and (pref_a == pref_b or (not pref_a or not pref_b) and len(dig_a) <= 4 and (not pref_a and not pref_b)):
        if len(a_raw) >= 1 and len(b_raw) >= 1:
            if pref_a == pref_b:
                return True
    return bool(vars_a & vars_b)


def _proveedores_equivalentes(prov_a, prov_b):
    """Compara dos nombres de proveedor normalizando razones sociales y alias históricos."""
    a_can = normalizar_texto(normalizar_proveedor(prov_a))
    b_can = normalizar_texto(normalizar_proveedor(prov_b))
    if a_can and b_can and (a_can == b_can or (len(a_can) >= 4 and a_can in b_can) or (len(b_can) >= 4 and b_can in a_can)):
        return True
    a_raw = normalizar_texto(prov_a)
    b_raw = normalizar_texto(prov_b)
    return bool(a_raw and b_raw and (a_raw in b_raw or b_raw in a_raw))


def registrar_en_auditoria_albaran(ruta_origen, proveedor, num_albaran, centro, total_bi, fecha_doc="", pagina_actual=1, total_paginas=1, archivo_guardado="", numeros_extra=None):
    """Mantiene actualizado auditoria_completa_albaranes.json tras archivar un albarán (escudo anti-duplicados permanente)."""
    audit_file = os.path.join(BASE_DIR, "auditoria_completa_albaranes.json")
    try:
        if os.path.isfile(audit_file):
            with open(audit_file, "r", encoding="utf-8") as af:
                audit_data = json.load(af)
                if not isinstance(audit_data, list):
                    audit_data = []
        else:
            audit_data = []
    except Exception:
        audit_data = []

    arch_nom = str(archivo_guardado or (os.path.basename(ruta_origen) if ruta_origen else "")).strip()
    sec_str = ", ".join(str(x).strip() for x in (numeros_extra or []) if str(x or "").strip())
    hash_val = calcular_hash_archivo(ruta_origen) if ruta_origen and os.path.isfile(ruta_origen) else ""
    try:
        bi_val = round(float(total_bi or 0.0), 2)
    except Exception:
        bi_val = 0.0

    nuevo_reg = {
        "proveedor": normalizar_proveedor(proveedor) if proveedor else str(proveedor or "").strip(),
        "cliente_centro": str(centro or "Desconocido").strip(),
        "fecha": str(fecha_doc or "").strip(),
        "numero_albaran": str(num_albaran or "").strip(),
        "numero_secundario": sec_str,
        "pagina_actual": int(pagina_actual or 1),
        "total_paginas": int(total_paginas or 1),
        "base_imponible_total": bi_val,
        "archivo": arch_nom,
        "carpeta": "Albaranes_Procesados",
        "centro_carpeta": str(centro or "Desconocido").strip(),
        "hash_md5": hash_val,
    }

    reemplazado = False
    if arch_nom:
        for idx_a, item_a in enumerate(audit_data):
            if str(item_a.get("archivo", "")).strip() == arch_nom:
                audit_data[idx_a] = nuevo_reg
                reemplazado = True
                break
    if not reemplazado:
        audit_data.append(nuevo_reg)

    with open(audit_file, "w", encoding="utf-8") as af:
        json.dump(audit_data, af, indent=2, ensure_ascii=False)
    return True


def verificar_albaran_duplicado(ruta_origen, proveedor, num_albaran, centro, total_bi, fecha_doc="", pagina_actual=1, total_paginas=1, articulos=None, numeros_extra=None):
    """
    Comprueba si el albarán actual ya fue procesado o descartado mediante 5 niveles de defensa:
    1. Huella exacta del archivo de imagen (Hash MD5 en procesados o descartados).
    2. Coincidencia de Nº de Albarán y Proveedor en Registro_Albaranes_Compras.csv.
    3. Coincidencia de importe exacto + proveedor + centro en compras recientes.
    4. Coincidencia en Historico_Precios.csv (mismo proveedor + centro + fecha + productos).
    5. Coincidencia de Nº de Albarán en el registro auditado de albaranes previos.
    Reconoce páginas 1/2 y 2/2 (especial Makro y Coca-Cola) para no bloquear la 2ª página como falso duplicado.
    Retorna: (es_duplicado: bool, motivo: str, tipo_alerta: str)
    """
    # 1. Comprobar huella digital de la imagen (Hash MD5 en archivos locales o en auditoría histórica)
    hash_actual = ""
    if ruta_origen and os.path.isfile(ruta_origen):
        hash_actual = calcular_hash_archivo(ruta_origen)
        if hash_actual:
            for carp in [CARPETA_PROCESADOS, CARPETA_DESCARTADOS]:
                if os.path.isdir(carp):
                    for f in os.listdir(carp):
                        p_f = os.path.join(carp, f)
                        if os.path.isfile(p_f) and f.lower().endswith(('.png', '.jpg', '.jpeg', '.webp', '.pdf')):
                            try:
                                if os.path.getsize(p_f) == os.path.getsize(ruta_origen):
                                    if calcular_hash_archivo(p_f) == hash_actual:
                                        estado = "ya archivado anteriormente" if carp == CARPETA_PROCESADOS else "descartado previamente"
                                        return True, f"Esta imagen es exactamente idéntica a '{f}' ({estado}).", "HUELLA_IMAGEN"
                            except Exception:
                                pass

    prov_norm = normalizar_texto(normalizar_proveedor(proveedor)) if proveedor else ""
    num_norm = str(num_albaran).strip().lower()
    nums_candidatos = []
    for _nc in ([num_albaran] + list(numeros_extra or [])):
        _nc_s = str(_nc or "").strip()
        if _nc_s and _nc_s not in nums_candidatos:
            nums_candidatos.append(_nc_s)
    vars_buscadas = set()
    for _nc in nums_candidatos:
        _va, _ = _extraer_variantes_numero_albaran(_nc)
        vars_buscadas.update(_va)
    centro_norm = normalizar_texto(centro)
    aviso_posible = None

    # 2. Comprobar por Nº de Albarán + Proveedor en Registro_Albaranes_Compras.csv
    if os.path.isfile(ARCHIVO_COMPRAS_ALBARANES):
        try:
            with open(ARCHIVO_COMPRAS_ALBARANES, mode='r', encoding='utf-8-sig') as f:
                reader = csv.DictReader(f)
                for row in reader:
                    r_prov = normalizar_texto(row.get('Proveedor', ''))
                    r_num = str(row.get('Num_Albaran', '')).strip().lower()
                    r_notas = str(row.get('Notas', '')).lower()
                    r_fecha = str(row.get('Fecha', '')).strip()
                    r_bi = str(row.get('Base_Imponible', '0')).strip()
                    r_centro = str(row.get('Centro', '')).strip()

                    mismo_anio_compatible = _fechas_compatibles_albaran(
                        fecha_doc,
                        r_fecha,
                        arch_a=os.path.basename(ruta_origen) if ruta_origen else "",
                        arch_b=row.get('Archivo', ''),
                        id_b=row.get('Id_Albaran', ''),
                    )

                    # Coincidencia de Nº de Albarán/Factura y Proveedor (tolerando serie '1 ', '-', '/', ceros y alias, separando años)
                    if mismo_anio_compatible and nums_candidatos and _proveedores_equivalentes(proveedor, row.get('Proveedor', '')):
                        coincide_num = False
                        for _nc in nums_candidatos:
                            _nc_low = _nc.lower()
                            _nc_sin0 = _nc_low.lstrip("0") or _nc_low
                            if (
                                (r_num and _numeros_albaran_equivalentes(_nc, r_num))
                                or bool(re.search(rf'(?:n[ºo°]|alb\.?)\s*:?\s*0*{re.escape(_nc_sin0)}(?![a-z0-9])', r_notas))
                            ):
                                coincide_num = True
                                break
                        if not coincide_num and vars_buscadas and r_notas:
                            for _vb in vars_buscadas:
                                if len(_vb) >= 5 and re.search(rf'(?<![a-z0-9]){re.escape(_vb)}(?![a-z0-9])', r_notas):
                                    coincide_num = True
                                    break
                        if coincide_num:
                            # Si es la página 2 de 2 (o posterior) en un albarán multipágina
                            if total_paginas > 1 and pagina_actual > 1:
                                ya_esta_esta_pag = (f"pág {pagina_actual}/{total_paginas}" in r_notas or 
                                                    f"pag {pagina_actual}/{total_paginas}" in r_notas or 
                                                    f"página {pagina_actual}" in r_notas)
                                es_solo_pag1 = ("pág 1/" in r_notas or "pag 1/" in r_notas or "página 1/" in r_notas)
                                if ya_esta_esta_pag:
                                    return True, f"La **Página {pagina_actual} de {total_paginas}** de este albarán ya fue registrada anteriormente ({r_fecha} en {r_centro}).", "NUMERO_ALBARAN"
                                elif es_solo_pag1:
                                    # La página anterior fue la 1/2 y ahora estamos en la 2/2 -> Continuación válida
                                    continue
                            ref_reg = row.get('Num_Albaran') or num_albaran
                            return True, f"Ya existe un albarán registrado de **{row.get('Proveedor')}** con el **Nº {num_albaran}** (en compras figura como **{ref_reg}**, archivado el {r_fecha} en {r_centro} por {r_bi} €).", "NUMERO_ALBARAN"

                    # 3. Coincidencia por Importe exacto + Proveedor + Centro
                    try:
                        bi_float = float(r_bi)
                        if mismo_anio_compatible and abs(bi_float - total_bi) < 0.05 and total_bi > 5.0:
                            if _proveedores_equivalentes(proveedor, row.get('Proveedor', '')) and (centro_norm in normalizar_texto(r_centro) or normalizar_texto(r_centro) in centro_norm):
                                if total_paginas > 1 and pagina_actual > 1:
                                    pass
                                elif num_norm and len(num_norm) >= 1:
                                    # Cualquier proveedor con Nº de Albarán claro que no coincide: aviso preventivo, sin bloqueo
                                    det_num = f" (**{num_albaran}** frente a **{row.get('Num_Albaran')}**)" if r_num else f" (el Nº **{num_albaran}** no figura en ese registro)"
                                    aviso_posible = (
                                        False,
                                        f"Ojo: posible coincidencia por importe (**{total_bi:.2f} €**), proveedor (**{row.get('Proveedor')}**) y centro (**{r_centro}** del {r_fecha}), "
                                        f"pero el Nº de Albarán no coincide{det_num}.",
                                        "POSIBLE_DUPLICADO_AVISO"
                                    )
                                else:
                                    return True, f"Coincidencia de importe idéntico (**{total_bi:.2f} €**), proveedor (**{row.get('Proveedor')}**) y centro (**{r_centro}**) con un albarán archivado el {r_fecha}.", "IMPORTE_EXACTO"
                    except Exception:
                        pass
        except Exception as e:
            print(f"Error verificando duplicados en compras: {e}")

    # 4. Comprobar contra Historico_Precios.csv (mismo proveedor + centro + fecha + productos coincidentes)
    if os.path.isfile(ARCHIVO_HISTORICO_PRECIOS) and fecha_doc and proveedor and centro:
        try:
            fechas_candidatas = {str(fecha_doc).strip()}
            try:
                if "/" in str(fecha_doc):
                    p_dia, p_mes, p_ano = str(fecha_doc).split("/")
                    fechas_candidatas.add(f"{p_ano}-{p_mes.zfill(2)}-{p_dia.zfill(2)}")
                elif "-" in str(fecha_doc):
                    p_ano, p_mes, p_dia = str(fecha_doc).split("-")
                    fechas_candidatas.add(f"{p_dia.zfill(2)}/{p_mes.zfill(2)}/{p_ano}")
            except Exception:
                pass

            prods_albaran = set()
            if articulos:
                for art in articulos:
                    nom_a = normalizar_texto(art.get("nombre", ""))
                    if nom_a:
                        prods_albaran.add(nom_a)

            fechas_cercanas = set(fechas_candidatas)
            dt_doc = None
            try:
                if "/" in str(fecha_doc):
                    dt_doc = datetime.datetime.strptime(str(fecha_doc).strip(), "%d/%m/%Y").date()
                elif "-" in str(fecha_doc):
                    dt_doc = datetime.datetime.strptime(str(fecha_doc).strip(), "%Y-%m-%d").date()
            except Exception:
                dt_doc = None
            if dt_doc is not None:
                for delta_d in (-2, -1, 0, 1, 2):
                    d_alt = dt_doc + timedelta(days=delta_d)
                    fechas_cercanas.add(d_alt.strftime("%Y-%m-%d"))
                    fechas_cercanas.add(d_alt.strftime("%d/%m/%Y"))

            prods_albaran = set()
            if articulos:
                for art in articulos:
                    nom_a = normalizar_texto(art.get("nombre", ""))
                    if nom_a:
                        prods_albaran.add(nom_a)

            with open(ARCHIVO_HISTORICO_PRECIOS, mode='r', encoding='utf-8-sig') as f:
                reader_hp = csv.DictReader(f)
                prods_coincidentes = set()
                coincidencia_cercana = None
                for row_hp in reader_hp:
                    hp_centro_raw = str(row_hp.get('Centro', '')).strip()
                    hp_centro = normalizar_texto(hp_centro_raw)
                    hp_fecha = str(row_hp.get('Fecha', '')).strip()
                    mismo_prov = _proveedores_equivalentes(proveedor, row_hp.get('Proveedor', ''))
                    if not mismo_prov:
                        continue
                    hp_sinonimo = normalizar_texto(row_hp.get('Sinonimo', ''))
                    hp_maestro = normalizar_texto(row_hp.get('Producto_Maestro', ''))
                    coincide_prod = False
                    if prods_albaran:
                        for p_alb in prods_albaran:
                            if p_alb in hp_sinonimo or hp_sinonimo in p_alb or p_alb in hp_maestro or hp_maestro in p_alb:
                                coincide_prod = True
                                break
                    else:
                        coincide_prod = True
                    if not coincide_prod:
                        continue

                    mismo_centro = bool(centro_norm in hp_centro or hp_centro in centro_norm)
                    if mismo_centro and hp_fecha in fechas_candidatas:
                        prods_coincidentes.add(row_hp.get('Producto_Maestro', ''))
                    elif hp_fecha in fechas_cercanas and coincidencia_cercana is None:
                        coincidencia_cercana = (hp_centro_raw or centro, hp_fecha, row_hp.get('Producto_Maestro', ''))

                if len(prods_coincidentes) >= 2 or (len(prods_albaran) == 1 and len(prods_coincidentes) >= 1):
                    if not (total_paginas > 1 and pagina_actual > 1):
                        ejemplos = ", ".join(list(prods_coincidentes)[:3])
                        if num_norm and len(num_norm) >= 1:
                            # Si el albarán tiene Nº claro y NO ha coincidido en Nivel 2/compras, no bloquear como duplicado seguro
                            if aviso_posible is None:
                                aviso_posible = (
                                    False,
                                    f"Ojo: en **{centro}** ya figuran artículos archivados hoy/fecha **{fecha_doc}** de **{proveedor}** ({ejemplos}), "
                                    f"pero el Nº de Albarán (**{num_albaran}**) no figura repetido en compras. Revísalo solo por si acaso.",
                                    "POSIBLE_DUPLICADO_AVISO"
                                )
                        else:
                            return True, f"En **{centro}** ya figuran artículos archivados de **{proveedor}** con fecha **{fecha_doc}** ({len(prods_coincidentes)} productos ya en histórico: {ejemplos}). Este albarán ya fue procesado con anterioridad.", "HISTORICO_PRECIOS"
                elif coincidencia_cercana and aviso_posible is None and not (total_paginas > 1 and pagina_actual > 1):
                    c_cerc, f_cerc, p_cerc = coincidencia_cercana
                    aviso_posible = (
                        False,
                        f"Ojo: existe un registro cercano de **{proveedor}** en **{c_cerc}** con fecha **{f_cerc}** ({p_cerc}). Verifica que este documento no corresponda a otro centro o ya haya sido contabilizado.",
                        "POSIBLE_DUPLICADO_AVISO"
                    )
        except Exception as e_hp:
            print(f"Error verificando duplicados en histórico de precios: {e_hp}")

    # 5. Comprobar contra auditoria_completa_albaranes.json (incluyendo hash_md5, nº principal y nº secundario entre todos los centros)
    audit_file = os.path.join(BASE_DIR, "auditoria_completa_albaranes.json")
    if os.path.isfile(audit_file) and (nums_candidatos or hash_actual):
        try:
            with open(audit_file, mode='r', encoding='utf-8') as af:
                audit_data = json.load(af)
                for item in audit_data:
                    it_hash = str(item.get("hash_md5", "")).strip()
                    if hash_actual and it_hash and hash_actual == it_hash:
                        return True, f"Esta imagen es exactamente idéntica a '{item.get('archivo', '')}' (registrado en auditoría el {item.get('fecha', '')}).", "HUELLA_IMAGEN"
                    it_nums = []
                    for k_num in ("numero_albaran", "numero_secundario"):
                        val_n = str(item.get(k_num, "")).strip()
                        if val_n:
                            for sub_n in re.split(r'[,;]+', val_n):
                                sub_s = sub_n.strip()
                                if sub_s:
                                    it_nums.append(sub_s)
                    if not (nums_candidatos and it_nums):
                        continue
                    if not _fechas_compatibles_albaran(
                        fecha_doc,
                        item.get("fecha", ""),
                        arch_a=os.path.basename(ruta_origen) if ruta_origen else "",
                        arch_b=item.get("archivo", ""),
                    ):
                        continue
                    same_prov = _proveedores_equivalentes(proveedor, item.get("proveedor", ""))
                    if same_prov and any(_numeros_albaran_equivalentes(_nc, _in) for _nc in nums_candidatos for _in in it_nums):
                        it_pag = int(item.get("pagina_actual", 1) or 1)
                        it_tot = int(item.get("total_paginas", 1) or 1)
                        if total_paginas > 1 and pagina_actual > 1 and it_pag == 1 and it_tot > 1:
                            continue
                        it_f = item.get("fecha", "")
                        it_arch = item.get("archivo", "")
                        it_c = item.get("cliente_centro") or item.get("centro_carpeta") or ""
                        it_ref_show = item.get("numero_albaran") or it_nums[0]
                        return True, f"Este documento (Nº **{num_albaran or it_ref_show}** de **{item.get('proveedor')}**) ya fue registrado anteriormente (archivo: '{it_arch}', fecha: {it_f}, centro: {it_c}).", "NUMERO_ALBARAN_AUDITORIA"
        except Exception:
            pass

    if aviso_posible is not None:
        return aviso_posible

    return False, "", "OK"

def cargar_rendimientos_maestros():
    rendimientos = {}
    if os.path.isfile(ARCHIVO_EQUIVALENCIAS):
        df = pd.read_csv(ARCHIVO_EQUIVALENCIAS, encoding='utf-8-sig', dtype=str).fillna("")
        for _, row in df.iterrows():
            m = row.get("Producto_Maestro_Blitz", "").strip()
            if not m: continue
            try:
                rend = float(row.get("Rendimiento", "1.0") or "1.0")
            except ValueError:
                rend = 1.0
            urec = row.get("Unidad_Receta", "")
            uinv = row.get("Unidad_Inventario", "")
            rendimientos[m] = {
                "rendimiento": rend,
                "unidad_receta": urec,
                "unidad_inv": uinv,
                "referencia": row.get("Referencia_Blitz", "")
            }
    return rendimientos

def resolver_tarifa_unitaria_equivalencia(df_eq, maestro, ud_receta=""):
    """Devuelve la tarifa unitaria real por Unidad_Inventario (priorizando Factor == 1.0 y Precio > 0)."""
    if df_eq is None or df_eq.empty or not maestro:
        return None
    maestro_u = str(maestro).strip().upper()
    sub = df_eq[df_eq["Producto_Maestro_Blitz"].astype(str).str.strip().str.upper() == maestro_u]
    if sub.empty:
        return None

    pool = sub
    if ud_receta:
        ud_u = str(ud_receta).strip().upper()
        match_ud = sub[sub["Unidad_Receta"].astype(str).str.strip().str.upper() == ud_u]
        if not match_ud.empty:
            pool = match_ud

    candidato = pool[pd.to_numeric(pool["Precio_Actual"], errors="coerce").fillna(0.0) > 0]
    if candidato.empty and pool is not sub:
        candidato = sub[pd.to_numeric(sub["Precio_Actual"], errors="coerce").fillna(0.0) > 0]

    if not candidato.empty:
        fac_num = pd.to_numeric(candidato["Factor_Multiplicador"], errors="coerce").fillna(1.0)
        uc_s = candidato["Unidad_Compra"].astype(str).str.strip().str.upper()
        ui_s = candidato["Unidad_Inventario"].astype(str).str.strip().str.upper()
        f1 = candidato[fac_num == 1.0]
        if not f1.empty:
            f1_exact = f1[uc_s.loc[f1.index] == ui_s.loc[f1.index]]
            row = f1_exact.iloc[0] if not f1_exact.empty else f1.iloc[0]
        else:
            row = candidato.iloc[0]
    else:
        row = pool.iloc[0]

    try:
        p = float(row.get("Precio_Actual") or 0.0)
    except Exception:
        p = 0.0
    try:
        rend = float(row.get("Rendimiento") or 1.0)
    except Exception:
        rend = 1.0
    try:
        fac = float(row.get("Factor_Multiplicador") or 1.0)
    except Exception:
        fac = 1.0
    if rend <= 0:
        rend = 1.0
    ucompra = str(row.get("Unidad_Compra", "")).strip().upper()
    uinv = str(row.get("Unidad_Inventario", "")).strip().upper()
    if (
        fac > 1.0
        and ucompra in ("CAJA", "CAJAS", "BULTO", "BULTOS")
        and p > 12.0
        and (rend > 1.0 or uinv not in ("CAJA", "CAJAS"))
        and not (maestro_u in ("PATATAS FRITAS", "BONIATO", "BACON DADOS") and p < 15.0)
    ):
        p = p / fac
        ud_res = uinv or ucompra
    else:
        ud_res = ucompra if fac == 1.0 else (uinv or ucompra)

    return {
        "precio_unit": p,
        "rendimiento": rend,
        "factor": fac,
        "coste_receta": p / rend,
        "proveedor": str(row.get("Proveedor", "Varios")).strip(),
        "ud_compra": ud_res or "UNIDADES",
        "ud_inv": uinv or "UNIDADES",
    }

def calcular_subtotal_linea_albaran(art):
    """Calcula el importe neto real de una línea respetando importe_neto_linea salvo edición manual."""
    try:
        c_art = float(art.get("cantidad", 0.0) or 0.0)
    except Exception:
        c_art = 0.0
    try:
        p_art = float(art.get("precio_final", art.get("precio_unitario_final", 0.0)) or 0.0)
    except Exception:
        p_art = 0.0
    imp_doc = art.get("importe_neto_linea", None)
    if imp_doc is not None and float(imp_doc or 0.0) > 0.0:
        c_orig = art.get("_cant_orig", c_art)
        p_orig = art.get("_prec_orig", p_art)
        try:
            editado_c = abs(c_art - float(c_orig)) >= 0.01
            editado_p = abs(p_art - round(float(p_orig), 2)) > 0.005 and abs(p_art - float(p_orig)) > 0.001
        except Exception:
            editado_c, editado_p = False, False
        if not editado_c and not editado_p:
            return round(float(imp_doc), 2)
    return round(c_art * p_art, 2)

def procesar_articulos_albaran_ia(articulos_crudos, prov_nombre):
    grupos_articulos = {}
    for art in articulos_crudos:
        nombre_norm = normalizar_texto(art.get("nombre", ""))
        if not nombre_norm: continue
        if nombre_norm not in grupos_articulos:
            grupos_articulos[nombre_norm] = []
        grupos_articulos[nombre_norm].append(art)
    
    articulos_procesados = []
    for nombre_norm, lineas in grupos_articulos.items():
        nombre_mostrado = lineas[0].get("nombre", "")
        ud_val = lineas[0].get("unidad", "CAJA")
        es_cielo_pan = ("CIELO" in prov_nombre.upper() or "BOCA" in prov_nombre.upper()) and ("POTATO" in nombre_norm or "PAN" in nombre_norm)

        lineas_tachadas = [l for l in lineas if l.get("tachado") is True]
        lineas_activas = [l for l in lineas if l.get("tachado") is not True]
        todas_tachadas = bool(lineas_tachadas and not lineas_activas)
        lineas_calc = lineas_tachadas if todas_tachadas else (lineas_activas or lineas)
        motivo_tach = ""
        for l_t in lineas_tachadas:
            m_t = str(l_t.get("motivo_tachado") or "").strip()
            if m_t:
                motivo_tach = m_t
                break
        if todas_tachadas and not motivo_tach:
            motivo_tach = "Línea tachada o anotada como no entregada en el albarán"
        
        cantidades = []
        precios = []
        p_sub_neto = 0.0
        sub_neto_tot = 0.0
        imp_neto_tot = 0.0
        jasa_suelto = False
        es_coca_prov = ("COCA" in prov_nombre.upper())
        es_jasa_prov = ("AYORA" in prov_nombre.upper() or "JASA" in prov_nombre.upper())
        es_makro_prov = ("MAKRO" in prov_nombre.upper())
        es_morales_prov = ("MORALES" in prov_nombre.upper())
        for l in lineas_calc:
            try: imp_neto = float(l.get("importe_neto_linea", 0.0) or 0.0)
            except: imp_neto = 0.0
            try: sub_neto = float(l.get("subunidades_neto", 0.0) or 0.0)
            except: sub_neto = 0.0
            try: p_sub = float(l.get("precio_neto_subunidad", 0.0) or 0.0)
            except: p_sub = 0.0
            raw_c = l.get("cantidad", 0.0)
            m_split = re.match(r"^\s*(\d+(?:[.,]\d+)?)\s*-\s*(\d+(?:[.,]\d+)?)\s*$", str(raw_c or ""))
            if es_jasa_prov and m_split:
                c_cj = float(m_split.group(1).replace(",", "."))
                c_su = float(m_split.group(2).replace(",", "."))
                mult_j = sub_neto if sub_neto > 1.0 else 1.0
                c = c_cj * mult_j + c_su
                ud_val = "BOTE"
                jasa_suelto = True
            else:
                try: c = float(str(raw_c or 0.0).replace(",", "."))
                except: c = 0.0
            try: p = float(str(l.get("precio_final", 0.0) or 0.0).replace(",", "."))
            except: p = 0.0

            if es_coca_prov and imp_neto <= 0.0 and sub_neto > 0.0 and p_sub > 0.0:
                imp_neto = round(sub_neto * p_sub, 2)
            if es_coca_prov and imp_neto > 0.0 and c > 0.0:
                # Garantiza usar el importe neto final (después de Dto. Base + Punto Verde) en lugar del precio bruto
                if sub_neto > 0.0 and abs(c - sub_neto) < 0.01 and p_sub > 0.0:
                    p = round(p_sub, 4)
                else:
                    p = round(imp_neto / c, 4)
            elif es_jasa_prov and c > 0.0:
                ud_l_up = str(l.get("unidad") or ud_val or "").strip().upper()
                if "CAJA-U" in ud_l_up:
                    ud_val = "BOTE"
                    jasa_suelto = True
                if imp_neto > 0.0:
                    imp_por_ud = imp_neto / c
                    es_suelto_jasa = (
                        ("CAJA-U" in ud_l_up)
                        or (
                            sub_neto > 1.0 and p_sub > 0.0
                            and abs(imp_por_ud - p_sub) <= max(0.15, p_sub * 0.08)
                            and abs(sub_neto * p_sub - imp_por_ud) > 0.5
                        )
                    )
                    if es_suelto_jasa:
                        if ud_l_up in ("", "CAJA", "CAJAS", "CAJA-U"):
                            ud_val = "BOTE"
                        p = round(imp_por_ud, 4)
                        jasa_suelto = True
                    elif abs(c * p - imp_neto) > 0.15:
                        p = round(imp_por_ud, 4)
                        if not ud_val:
                            ud_val = "CAJA"
            elif es_makro_prov and not todas_tachadas and imp_neto > 0.0 and c > 0.0 and p > 0.0:
                # En Makro, si Formato era '2 FRASCO' / '3 FRASCO' / '2 BOLSA' / '4 RETRACTIL' e IA solo extrajo Unidades (ej. 3 en 3/3),
                # Importe total = Unidades * N_Formato * Importe unitario (ej. 3 * 2 * 1.90 = 11.40 €).
                diff_mak = abs(c * p - imp_neto)
                if diff_mak > max(0.15, imp_neto * 0.02):
                    ratio_m = imp_neto / (c * p)
                    mult_fmt = round(ratio_m) if ratio_m > 1.4 else 0
                    if mult_fmt >= 2 and abs(ratio_m - mult_fmt) <= 0.08:
                        c = round(c * mult_fmt, 2)
                        p = round(imp_neto / c, 4)
                        if sub_neto <= 0.0:
                            sub_neto = c
                        if p_sub <= 0.0:
                            p_sub = round(p, 3)
                    elif str(ud_val or "").strip().upper() in ("KG", "KGS", "KILO", "KILOS"):
                        cand_kg = round(imp_neto / p, 2)
                        if 0.15 <= cand_kg <= 80.0 and abs(cand_kg * p - imp_neto) <= 0.05:
                            c = cand_kg
                if abs(c * p - imp_neto) > 0.005:
                    p = round(imp_neto / c, 4)
            if imp_neto > 0.0:
                imp_neto_tot += imp_neto
            if p_sub > 0.0:
                p_sub_neto = round(p_sub, 3)
            if sub_neto > 0.0:
                sub_neto_tot += sub_neto

            cantidades.append(c)
            precios.append(p)
            
        total_cant = sum(cantidades)
        total_dinero = sum(c * p for c, p in zip(cantidades, precios))
        tiene_linea_gratis = any(p <= 0.001 for p in precios)
        
        if es_cielo_pan:
            # Regla Cielo de Boca: cada 10 cajas pagadas se regala 1 caja
            if tiene_linea_gratis:
                p_efectivo = round(total_dinero / total_cant, 2) if total_cant > 0 else 0.0
                art_dict = {
                    "nombre": nombre_mostrado,
                    "cantidad": total_cant,
                    "unidad": ud_val,
                    "precio_final": p_efectivo
                }
            else:
                if total_cant >= 10 and total_dinero > 0:
                    cajas_regalo = int(total_cant // 10)
                    cant_total_recibida = total_cant + cajas_regalo
                    p_efectivo = round(total_dinero / cant_total_recibida, 2)
                    art_dict = {
                        "nombre": nombre_mostrado,
                        "cantidad": cant_total_recibida,
                        "unidad": ud_val,
                        "precio_final": p_efectivo
                    }
                else:
                    p_efectivo = round(total_dinero / total_cant, 2) if total_cant > 0 else 0.0
                    art_dict = {
                        "nombre": nombre_mostrado,
                        "cantidad": total_cant,
                        "unidad": ud_val,
                        "precio_final": p_efectivo
                    }
        else:
            p_raw = (total_dinero / total_cant) if total_cant > 0 else 0.0
            necesita_4dec = es_coca_prov or es_jasa_prov or (
                es_makro_prov and imp_neto_tot > 0.0 and total_cant > 0.0
                and abs(total_cant * round(p_raw, 2) - imp_neto_tot) > 0.005
            )
            redondeo_p = 4 if necesita_4dec else 2
            p_medio = round(p_raw, redondeo_p) if total_cant > 0 else 0.0
            art_dict = {
                "nombre": nombre_mostrado,
                "cantidad": total_cant,
                "unidad": ud_val,
                "precio_final": p_medio
            }
        art_dict["_cant_orig"] = art_dict["cantidad"]
        art_dict["_prec_orig"] = art_dict["precio_final"]
        if imp_neto_tot > 0.0:
            art_dict["importe_neto_linea"] = round(imp_neto_tot, 2)
        if jasa_suelto:
            art_dict["_jasa_suelto"] = True
        if p_sub_neto > 0.0:
            art_dict["precio_neto_subunidad"] = p_sub_neto
        if sub_neto_tot > 0.0:
            art_dict["subunidades_neto"] = sub_neto_tot
        if todas_tachadas:
            art_dict["tachado"] = True
            art_dict["ignorado"] = True
            art_dict["motivo_tachado"] = motivo_tach
            _mot_up = motivo_tach.upper()
            if imp_neto_tot <= 0.001 and (
                es_makro_prov or "0/" in _mot_up or "NO ENTREGAD" in _mot_up or total_cant == 0.0
            ):
                art_dict["no_facturado_origen"] = True
                art_dict["importe_neto_linea"] = 0.0
                art_dict["cantidad"] = 0.0
                art_dict["_cant_orig"] = 0.0
        elif lineas_tachadas:
            art_dict["motivo_tachado"] = motivo_tach or "Había una línea parcial tachada ya descontada"
        es_cargo_gestion_morales = es_morales_prov and bool(
            re.search(
                r"(?:cargo\s*(?:por\s*)?gesti|distribucion\s*y\s*logistica|gastos?\s*(?:de\s*)?gesti|cargo\s*logist|110191000)",
                nombre_norm,
            )
        )
        if es_cargo_gestion_morales:
            art_dict["tachado"] = True
            art_dict["ignorado"] = True
            art_dict["motivo_tachado"] = motivo_tach or "Cargo por gestión Morales (no aplicable — comprobar en factura)"
        articulos_procesados.append(art_dict)
    return articulos_procesados

def sumar_stock_albaran(centro, articulos_sumar):
    if not os.path.isfile(ARCHIVO_STOCK) or not articulos_sumar:
        return
    df_stock = pd.read_csv(ARCHIVO_STOCK, encoding='utf-8-sig', dtype=str)
    centro_clean = re.sub(r'\s+', ' ', str(centro or "").strip())
    centros_norm = df_stock["Centro"].astype(str).apply(lambda x: re.sub(r'\s+', ' ', x.strip()))
    for m, cant in articulos_sumar.items():
        mask = (centros_norm == centro_clean) & (df_stock["Producto_Maestro"].str.upper() == m.upper())
        if mask.any():
            val_actual = float(df_stock.loc[mask, "Cantidad_Stock"].values[0] or 0.0)
            df_stock.loc[mask, "Cantidad_Stock"] = str(round(val_actual + cant, 2))
        else:
            df_stock = pd.concat([df_stock, pd.DataFrame([{
                "Centro": centro_clean,
                "Producto_Maestro": m,
                "Referencia": "",
                "Cantidad_Stock": str(round(cant, 2)),
                "Unidad_Inventario": ""
            }])], ignore_index=True)
            centros_norm = df_stock["Centro"].astype(str).apply(lambda x: re.sub(r'\s+', ' ', x.strip()))
    df_stock.to_csv(ARCHIVO_STOCK, index=False, encoding='utf-8-sig')

# ==========================================
# 2. CEREBRO DEL DICCIONARIO
# ==========================================
def cargar_equivalencias():
    equivalencias = {}
    # Índice secundario: clave normalizada -> clave original exacta
    indice_normalizado = {}
    if os.path.isfile(ARCHIVO_EQUIVALENCIAS):
        with open(ARCHIVO_EQUIVALENCIAS, mode='r', encoding='utf-8-sig') as f:
            reader = csv.DictReader(f)
            for row in reader:
                try:
                    prov = row.get("Proveedor", "").strip().lower()
                    sinonimo = row.get("Sinonimo_Proveedor", "").strip().lower()
                    if not sinonimo or sinonimo == "sinonimo_proveedor": continue
                    factor = float(row.get("Factor_Multiplicador", "1.0").strip())
                    precio_str = row.get("Precio_Actual", "0.0").strip()
                    precio_actual = float(precio_str) if precio_str else 0.0
                    
                    clave_exacta = (prov, sinonimo)
                    ucompra = row.get("Unidad_Compra", "").strip().upper()
                    uinv = row.get("Unidad_Inventario", "KG").strip().upper()
                    rend = float(row.get("Rendimiento", "1.0") or "1.0")
                    urec = row.get("Unidad_Receta", "").strip().upper()
                    datos = {
                        "proveedor_orig": row.get("Proveedor", "").strip(),
                        "sinonimo_orig": row.get("Sinonimo_Proveedor", "").strip(),
                        "producto_maestro": row.get("Producto_Maestro_Blitz", ""),
                        "referencia": row.get("Referencia_Blitz", ""),
                        "unidad_compra": ucompra,
                        "factor": factor,
                        "unidad_inv": uinv,
                        "precio_actual": precio_actual,
                        "rendimiento": rend,
                        "unidad_receta": urec
                    }
                    if clave_exacta not in equivalencias:
                        equivalencias[clave_exacta] = dict(datos)
                        equivalencias[clave_exacta]["variantes"] = [datos]
                    else:
                        equivalencias[clave_exacta]["variantes"].append(datos)
                        # Preferir el registro con factor 1.0 o que coincida con la unidad de inventario principal como cabecera por defecto
                        if ucompra == uinv or factor == 1.0:
                            vars_list = equivalencias[clave_exacta]["variantes"]
                            equivalencias[clave_exacta] = dict(datos)
                            equivalencias[clave_exacta]["variantes"] = vars_list
                    
                    # Crear clave normalizada para búsqueda flexible
                    prov_norm = normalizar_texto(prov)
                    sino_norm = normalizar_texto(sinonimo)
                    clave_norm = (prov_norm, sino_norm)
                    if clave_norm not in indice_normalizado or ucompra == uinv or factor == 1.0:
                        indice_normalizado[clave_norm] = clave_exacta
                except ValueError:
                    continue
    return equivalencias, indice_normalizado

def seleccionar_variante_optima(eq_info, ud_leida=None, precio_detectado=None):
    if not eq_info:
        return eq_info
    variantes = eq_info.get("variantes", [])
    if not variantes or len(variantes) <= 1:
        return eq_info
        
    # =========================================================================
    # [BLOQUE PROTEGIDO]: SELECCIÓN DE VARIANTE POR PRECIO (NO MODIFICAR SIN PERMISO)
    # 0. Coincidencia inteligente por precio detectado (ej: 11.50 € Carne Smash -> fila KG)
    # =========================================================================
    if precio_detectado is not None and float(precio_detectado) > 0.0:
        p_det = float(precio_detectado)
        mejor_v = None
        min_p_diff = 999999.0
        for v in variantes:
            p_v = float(v.get("precio_actual", 0.0))
            if p_v > 0.0:
                diff = abs(p_det - p_v)
                if diff < min_p_diff or (abs(diff - min_p_diff) < 0.001 and float(v.get("factor", 1.0)) == 1.0):
                    min_p_diff = diff
                    mejor_v = v
        if mejor_v is not None and (min_p_diff <= 0.25 or (p_det > 0 and min_p_diff / p_det < 0.05)):
            res = dict(mejor_v)
            res["variantes"] = variantes
            return res
            
    if not ud_leida:
        return eq_info
    
    ud_norm = str(ud_leida).strip().upper()
    # 1. Coincidencia exacta de Unidad_Compra
    for v in variantes:
        if v.get("unidad_compra", "").strip().upper() == ud_norm:
            res = dict(v)
            res["variantes"] = variantes
            return res
            
    # 2. Coincidencia por tipo de unidad (peso / bolsas / cajas)
    if ud_norm in ["KG", "KGS", "KILO", "KILOS"]:
        for v in variantes:
            if v.get("unidad_compra", "").strip().upper() in ["KG", "KGS", "KILO", "KILOS"]:
                res = dict(v)
                res["variantes"] = variantes
                return res
                
    if ud_norm in ["BOLSA", "BOLSAS"]:
        for v in variantes:
            if v.get("unidad_compra", "").strip().upper() in ["BOLSA", "BOLSAS"]:
                res = dict(v)
                res["variantes"] = variantes
                return res
                
    if ud_norm in ["CAJA", "CAJAS", "BULTO", "BULTOS"]:
        for v in variantes:
            if v.get("unidad_compra", "").strip().upper() in ["CAJA", "CAJAS", "BULTO", "BULTOS"]:
                res = dict(v)
                res["variantes"] = variantes
                return res
                
    return eq_info

def buscar_equivalencia(diccionario_eq, indice_norm, prov_key, prod_key, ud_leida=None, precio_detectado=None):
    """Busca primero por clave exacta, luego por clave normalizada, producto exacto y finalmente similitud difusa protegida.
    Devuelve (eq_info, encontrado) o (None, False)."""
    # Función auxiliar para comparar nombres de proveedor tolerando 'sa', 'sl', espacios y puntuación
    def proveedores_compatibles(p1, p2):
        if normalizar_proveedor(p1).lower() == normalizar_proveedor(p2).lower():
            return True
        c1 = re.sub(r'[^a-z0-9]', '', str(p1).lower())
        c2 = re.sub(r'[^a-z0-9]', '', str(p2).lower())
        for s in ['sau', 'slu', 'sa', 'sl']:
            if c1.endswith(s): c1 = c1[:-len(s)]
            if c2.endswith(s): c2 = c2[:-len(s)]
        return c1 == c2 or (len(c1) >= 4 and len(c2) >= 4 and (c1 in c2 or c2 in c1))

    # 1) Match exacto
    clave_exacta = (prov_key, prod_key)
    if clave_exacta in diccionario_eq:
        return seleccionar_variante_optima(diccionario_eq[clave_exacta], ud_leida, precio_detectado), True
    
    # 2) Match normalizado (quita acentos, puntuación, sufijos comerciales, normaliza unidades)
    prov_norm = normalizar_texto(prov_key)
    prod_norm = normalizar_texto(prod_key)
    clave_norm = (prov_norm, prod_norm)
    if clave_norm in indice_norm:
        clave_original = indice_norm[clave_norm]
        return seleccionar_variante_optima(diccionario_eq[clave_original], ud_leida, precio_detectado), True

    # 2b) Match prioritario: MISMO producto exacto (sn == prod_norm) con proveedor compatible
    for (pn, sn), clave_original in indice_norm.items():
        if sn == prod_norm and proveedores_compatibles(pn, prov_norm):
            return seleccionar_variante_optima(diccionario_eq[clave_original], ud_leida, precio_detectado), True

    # 2c) Match de producto normalizado exacto en cualquier proveedor del catálogo
    for (pn, sn), clave_original in indice_norm.items():
        if sn == prod_norm:
            return seleccionar_variante_optima(diccionario_eq[clave_original], ud_leida, precio_detectado), True

    palabras_criticas = ["cheddar", "gouda", "bacon", "pollo", "mayonesa", "barbacoa", "cerdo", "ternera", "trufa", "cebolla", "guacamole", "boniato", "dulce", "zero", "limon", "naranja"]

    def _tiene_conflicto(s1, s2):
        for w in palabras_criticas:
            if (w in s1 and w not in s2) or (w in s2 and w not in s1):
                return True
        return False

    def _tokens_clave(texto):
        stopwords = {"de", "la", "el", "en", "con", "sin", "al", "del", "las", "los", "por", "para"}
        t_clean = unicodedata.normalize("NFKD", str(texto or "")).encode("ASCII", "ignore").decode("utf-8").lower()
        t_clean = re.sub(r'(\d+)[.,](\d+)', r'\1\2', t_clean)
        palabras = re.findall(r'[a-z0-9]+', t_clean)
        res = set()
        for p in palabras:
            if len(p) <= 1 or p in stopwords:
                continue
            if len(p) > 4 and p.endswith('s'):
                p = p[:-1]
            res.add(p)
        return res

    # 2d) Match por subcadena dentro del mismo proveedor (resuelve prefijos de departamento como "PATATAS CONGELADAS...", "VERDURAS...", etc.)
    mejor_len_sub = 0
    mejor_clave_sub = None
    for (pn, sn), clave_original in indice_norm.items():
        if proveedores_compatibles(pn, prov_norm):
            if _tiene_conflicto(prod_norm, sn):
                continue
            if len(sn) >= 8 and (sn in prod_norm or prod_norm in sn):
                if len(sn) > mejor_len_sub:
                    mejor_len_sub = len(sn)
                    mejor_clave_sub = clave_original

    if mejor_clave_sub is not None:
        return seleccionar_variante_optima(diccionario_eq[mejor_clave_sub], ud_leida, precio_detectado), True

    # 2e) Match por palabras clave dentro del mismo proveedor (resuelve descripciones ampliadas con palabras intercaladas)
    tokens_prod = _tokens_clave(prod_key)
    if len(tokens_prod) >= 2:
        mejor_score_tok = 0.0
        mejor_coincidencias = 0
        mejor_clave_tok = None
        for (pn, sn), clave_original in indice_norm.items():
            if proveedores_compatibles(pn, prov_norm):
                if _tiene_conflicto(prod_norm, sn):
                    continue
                tokens_sn = _tokens_clave(clave_original[1])
                if len(tokens_sn) < 2:
                    continue
                inter = tokens_prod & tokens_sn
                min_len = min(len(tokens_prod), len(tokens_sn))
                ratio_tok = len(inter) / min_len if min_len > 0 else 0.0
                if len(inter) >= 3 and ratio_tok >= 0.75:
                    if (ratio_tok, len(inter)) > (mejor_score_tok, mejor_coincidencias):
                        mejor_score_tok = ratio_tok
                        mejor_coincidencias = len(inter)
                        mejor_clave_tok = clave_original
        if mejor_clave_tok is not None:
            return seleccionar_variante_optima(diccionario_eq[mejor_clave_tok], ud_leida, precio_detectado), True

    # 3) Match dentro del mismo proveedor por similitud difusa (>= 82%), con protección de palabras críticas
    mejor_ratio = 0.0
    mejor_clave = None
    
    for (pn, sn), clave_original in indice_norm.items():
        if proveedores_compatibles(pn, prov_norm):
            # Prohibir cruces de productos distintos (ej. Cheddar vs Gouda)
            if _tiene_conflicto(prod_norm, sn):
                continue
                
            ratio = difflib.SequenceMatcher(None, sn, prod_norm).ratio()
            if ratio > mejor_ratio:
                mejor_ratio = ratio
                mejor_clave = clave_original
                
    if mejor_ratio >= 0.82 and mejor_clave is not None:
        return seleccionar_variante_optima(diccionario_eq[mejor_clave], ud_leida, precio_detectado), True
            
    # 4) Match global por similitud difusa muy alta (>= 90%) sin conflicto
    mejor_ratio_global = 0.0
    mejor_clave_global = None
    for (pn, sn), clave_original in indice_norm.items():
        if _tiene_conflicto(prod_norm, sn):
            continue
            
        ratio = difflib.SequenceMatcher(None, sn, prod_norm).ratio()
        if ratio > mejor_ratio_global:
            mejor_ratio_global = ratio
            mejor_clave_global = clave_original
            
    if mejor_ratio_global >= 0.90 and mejor_clave_global is not None:
        return seleccionar_variante_optima(diccionario_eq[mejor_clave_global], ud_leida, precio_detectado), True
    
    return None, False

def _sincronizar_equivalencias_nube(motivo="Actualizacion de Equivalencias.csv"):
    """Sube Equivalencias.csv a GitHub para que las altas/cambios desde la web no se pierdan al reiniciar."""
    try:
        from sync_repo import sync_file
        sync_file("Equivalencias.csv", motivo)
    except Exception as e_sync:
        print(f"Error sincronizando Equivalencias.csv a GitHub: {e_sync}")

def guardar_nueva_equivalencia(proveedor, sinonimo, maestro, referencia, unidad_compra, factor, unidad_inv, precio_actual=0.0, rendimiento=1.0, unidad_receta=""):
    proveedor = normalizar_proveedor(proveedor)
    archivo_nuevo = not os.path.isfile(ARCHIVO_EQUIVALENCIAS) or os.path.getsize(ARCHIVO_EQUIVALENCIAS) == 0
    if not archivo_nuevo:
        df = pd.read_csv(ARCHIVO_EQUIVALENCIAS, encoding='utf-8-sig', dtype=str)
        cambio_columnas = False
        if "Precio_Actual" not in df.columns:
            df["Precio_Actual"] = "0.0"
            cambio_columnas = True
        if "Rendimiento" not in df.columns:
            df["Rendimiento"] = "1.0"
            df["Unidad_Receta"] = df["Unidad_Inventario"]
            cambio_columnas = True
        if cambio_columnas:
            df.to_csv(ARCHIVO_EQUIVALENCIAS, index=False, encoding='utf-8-sig')
        # Evitar filas duplicadas si ya existe mismo proveedor + sinónimo + unidad de compra
        p_norm = normalizar_texto(proveedor)
        s_norm = normalizar_texto(sinonimo)
        u_norm = str(unidad_compra).strip().upper()
        ya_existe = df.apply(
            lambda r: normalizar_texto(r.get("Proveedor", "")) == p_norm
            and normalizar_texto(r.get("Sinonimo_Proveedor", "")) == s_norm
            and str(r.get("Unidad_Compra", "")).strip().upper() == u_norm,
            axis=1
        )
        if ya_existe.any():
            for idx in df[ya_existe].index:
                df.loc[idx, "Producto_Maestro_Blitz"] = maestro
                df.loc[idx, "Referencia_Blitz"] = referencia
                df.loc[idx, "Factor_Multiplicador"] = str(factor)
                df.loc[idx, "Unidad_Inventario"] = unidad_inv
                df.loc[idx, "Precio_Actual"] = str(precio_actual)
                df.loc[idx, "Rendimiento"] = str(rendimiento)
                df.loc[idx, "Unidad_Receta"] = unidad_receta
            df.to_csv(ARCHIVO_EQUIVALENCIAS, index=False, encoding='utf-8-sig')
            _sincronizar_equivalencias_nube(f"Actualizada equivalencia: {sinonimo} -> {maestro}")
            return
            
    with open(ARCHIVO_EQUIVALENCIAS, mode='a', newline='', encoding='utf-8-sig') as f:
        writer = csv.writer(f)
        if archivo_nuevo:
            writer.writerow(["Proveedor", "Sinonimo_Proveedor", "Producto_Maestro_Blitz", "Referencia_Blitz", "Unidad_Compra", "Factor_Multiplicador", "Unidad_Inventario", "Precio_Actual", "Rendimiento", "Unidad_Receta"])
        writer.writerow([proveedor, sinonimo, maestro, referencia, unidad_compra, factor, unidad_inv, precio_actual, rendimiento, unidad_receta])
    _sincronizar_equivalencias_nube(f"Nueva equivalencia: {sinonimo} -> {maestro}")

def actualizar_precio_en_csv(proveedor, sinonimo, nuevo_precio, referencia="", precio_kilo=None):
    if not os.path.isfile(ARCHIVO_EQUIVALENCIAS): return
    proveedor = normalizar_proveedor(proveedor)
    df = pd.read_csv(ARCHIVO_EQUIVALENCIAS, encoding='utf-8-sig', dtype=str)
    if "Precio_Actual" not in df.columns:
        df["Precio_Actual"] = "0.0"
        
    mask = (df["Proveedor"].str.strip().str.lower() == proveedor.strip().lower()) & (df["Sinonimo_Proveedor"].str.strip().str.lower() == sinonimo.strip().lower())
    if not mask.any() and referencia:
        mask = (df["Proveedor"].str.strip().str.lower() == proveedor.strip().lower()) & (df["Referencia_Blitz"].str.strip() == str(referencia).strip())
    if not mask.any():
        prov_norm = normalizar_texto(proveedor)
        sino_norm = normalizar_texto(sinonimo)
        mask = df.apply(lambda r: normalizar_texto(r.get("Proveedor", "")) == prov_norm and normalizar_texto(r.get("Sinonimo_Proveedor", "")) == sino_norm, axis=1)
        
    if mask.any():
        for idx in df[mask].index:
            u_c = str(df.loc[idx, "Unidad_Compra"]).strip().upper()
            if u_c in ["KG", "KGS", "KILO", "KILOS"] and precio_kilo is not None:
                df.loc[idx, "Precio_Actual"] = f"{float(precio_kilo):.2f}"
            else:
                try:
                    fac_idx = float(df.loc[idx, "Factor_Multiplicador"] or 1.0)
                except Exception:
                    fac_idx = 1.0
                try:
                    p_ant = float(df.loc[idx, "Precio_Actual"] or 0.0)
                except Exception:
                    p_ant = 0.0
                p_nuevo = float(nuevo_precio)
                if fac_idx > 1.0 and u_c in ("CAJA", "CAJAS", "BULTO", "BULTOS") and p_ant >= p_nuevo * fac_idx * 0.7:
                    p_save = p_nuevo * fac_idx
                else:
                    p_save = p_nuevo
                df.loc[idx, "Precio_Actual"] = (
                    f"{p_save:.3f}"
                    if abs(p_save) < 5.0 and abs(round(p_save, 3) - round(p_save, 2)) >= 0.0005
                    else f"{p_save:.2f}"
                )
        df.to_csv(ARCHIVO_EQUIVALENCIAS, index=False, encoding='utf-8-sig')
        _sincronizar_equivalencias_nube(f"Actualizacion de precio: {sinonimo}")
        p_hist = precio_kilo if precio_kilo is not None else nuevo_precio
        u_hist = "KG" if precio_kilo is not None else ""
        registrar_en_historico_precios(proveedor, sinonimo, maestro="", ref=referencia, precio=p_hist, unidad=u_hist)

@st.dialog("¿Es referencia nueva?")
def confirmar_nueva_referencia(proveedor, prod_original, maestro_final, ref_final, ud_leida, factor_nuevo, unidad_inv_nueva, precio_detectado, rend_nuevo, urec_nueva):
    st.warning(f"Se va a crear el artículo **{maestro_final}** con la nueva referencia **{ref_final}**.")
    st.write("¿Confirmas que es correcto y deseas crearlo?")
    col1, col2 = st.columns(2)
    if col1.button("✅ Sí", use_container_width=True):
        guardar_nueva_equivalencia(proveedor, prod_original, maestro_final, ref_final, ud_leida, factor_nuevo, unidad_inv_nueva, precio_detectado, rend_nuevo, urec_nueva)
        st.rerun()
    if col2.button("❌ No / Cancelar", use_container_width=True):
        st.rerun()

@st.dialog("⚠️ ¡Alerta de Precio Distinto al del Diccionario!")
def confirmar_cambio_precio(proveedor, producto, precio_antiguo, precio_nuevo, ref="", maestro="", unidad=""):
    ref_txt = f"[{ref}] " if ref else ""
    maestro_txt = f" ({maestro})" if maestro else ""
    st.warning(f"**Artículo:** {ref_txt}**{producto}**{maestro_txt}\n\n**Proveedor:** {proveedor}")
    st.write(f"• Precio guardado en Diccionario: **{precio_antiguo:.2f} €/{unidad}**")
    st.write(f"• Precio detectado en este Albarán: **{precio_nuevo:.2f} €/{unidad}**")
    st.info("💡 **¿El proveedor te ha subido el precio?** Pulsa **Actualizar Precio** para guardarlo en el diccionario.\n\n"
            "💡 **¿Es una compra puntual o más cara por rotura de stock?** Pulsa **Ignorar** y el precio del diccionario no cambiará.")
    col1, col2 = st.columns(2)
    if col1.button("✅ Actualizar Precio en Diccionario", use_container_width=True):
        actualizar_precio_en_csv(proveedor, producto, precio_nuevo, referencia=ref)
        st.success("Precio actualizado en el diccionario.")
        import time; time.sleep(0.8)
        st.rerun()
    if col2.button("❌ Ignorar (Mantener precio del Diccionario)", use_container_width=True):
        st.rerun()

@st.dialog("⚠️ Confirmar Borrado")
def confirmar_borrado_diccionario(datos_editados):
    st.warning("¿Estás seguro de que quieres borrar los artículos seleccionados? Esta acción no se puede deshacer.")
    col1, col2 = st.columns(2)
    if col1.button("✅ Sí, Borrar", use_container_width=True):
        df_final = datos_editados[datos_editados["Seleccionar"] == False].drop(columns=["Seleccionar"])
        df_final.to_csv(ARCHIVO_EQUIVALENCIAS, index=False, encoding='utf-8-sig')
        _sincronizar_equivalencias_nube("Borrado de filas en Equivalencias.csv")
        st.success("✅ Productos eliminados.")
        import time; time.sleep(0.5); st.rerun()
    if col2.button("❌ No / Cancelar", use_container_width=True):
        st.rerun()

# ==========================================
# 3. INTERFAZ Y MEMORIA
# ==========================================
# Cargar icono oficial de Blitz (B! roja)
_ruta_ico_png = os.path.join(BASE_DIR, "blitz_icon.png")
_ruta_ico_raw = os.path.join(BASE_DIR, "blitz_icon.ico")
if os.path.isfile(_ruta_ico_png):
    try:
        _icono_page = Image.open(_ruta_ico_png)
    except Exception:
        _icono_page = _ruta_ico_png
elif os.path.isfile(_ruta_ico_raw):
    _icono_page = _ruta_ico_raw
else:
    _icono_page = "🍔"

st.set_page_config(page_title="BlitzCore", page_icon=_icono_page, layout="wide")

# Ocultar unicamente menu de desarrollo y pie de pagina
st.markdown("""
<style>
    #MainMenu {visibility: hidden !important;}
    footer {visibility: hidden !important;}
</style>
""", unsafe_allow_html=True)

# Forzar idioma español, bloquear traductor y desactivar el generador automatico de contraseñas de Google
import streamlit.components.v1 as components
components.html(
    """
    <script>
        const html = window.parent.document.querySelector("html");
        if (html) {
            html.setAttribute("lang", "es");
            html.setAttribute("translate", "no");
        }
        function bloquearSugerenciasGoogle() {
            try {
                const doc = window.parent.document;
                const passInputs = doc.querySelectorAll('input[type="password"]');
                passInputs.forEach(inp => {
                    inp.setAttribute('autocomplete', 'current-password');
                    inp.setAttribute('data-lpignore', 'true');
                    inp.setAttribute('data-1p-ignore', 'true');
                });
            } catch (e) {}
        }
        setInterval(bloquearSugerenciasGoogle, 400);

        // Keepalive silencioso: evita que Streamlit Cloud desconecte la sesión por inactividad mientras la pestaña esté abierta
        setInterval(function() {
            try {
                window.parent.dispatchEvent(new Event('mousemove'));
            } catch (e) {}
        }, 20000);
    </script>
    """,
    width=0, height=0
)

# ==========================================
# 2.5 CONTROL DE ACCESO Y AUTENTICACIÓN
# ==========================================
def obtener_configuracion_seguridad():
    cfg = {
        "password": "Blitz008",
        "recovery_email": "salvaandreo@gmail.com",
        "recovery_pin": "2004",
        "telegram_bot_token": "9094467418:AAF_392aZ2KLYT9ZDxam_W3hnphsKXUFkLc",
        "telegram_chat_id": "9177850452"
    }
    try:
        if hasattr(st, "secrets"):
            if "password" in st.secrets: cfg["password"] = str(st.secrets["password"]).strip()
            if "recovery_email" in st.secrets: cfg["recovery_email"] = str(st.secrets["recovery_email"]).strip()
            if "recovery_pin" in st.secrets: cfg["recovery_pin"] = str(st.secrets["recovery_pin"]).strip()
            if "telegram_bot_token" in st.secrets: cfg["telegram_bot_token"] = str(st.secrets["telegram_bot_token"]).strip()
            if "telegram_chat_id" in st.secrets: cfg["telegram_chat_id"] = str(st.secrets["telegram_chat_id"]).strip()
    except Exception:
        pass
        
    secrets_path = os.path.join(BASE_DIR, ".streamlit", "secrets.toml")
    if os.path.isfile(secrets_path):
        try:
            with open(secrets_path, "r", encoding="utf-8") as f:
                for line in f:
                    line_s = line.strip()
                    for k in ["password", "recovery_email", "recovery_pin", "telegram_bot_token", "telegram_chat_id"]:
                        if line_s.startswith(k):
                            parts = line_s.split("=", 1)
                            if len(parts) == 2:
                                cfg[k] = parts[1].strip().strip('"').strip("'")
        except Exception:
            pass
    return cfg

def enviar_notificacion_telegram(proveedor, centro, articulos):
    """Envía un resumen inmediato del albarán archivado por Telegram."""
    cfg = obtener_configuracion_seguridad()
    token = cfg.get("telegram_bot_token", "").strip()
    chat_id = cfg.get("telegram_chat_id", "").strip()
    if not token or not chat_id:
        return
        
    lineas_art = []
    total_dinero = 0.0
    for art in articulos:
        if art.get("ignorado", False): continue
        n = html.escape(str(art.get("nombre", "")[:28]))
        c = html.escape(str(art.get("val_calc_final", art.get("cantidad", 0))))
        p = art.get("precio_unitario_final", art.get("precio_final", 0.0))
        u = html.escape(str(art.get("unidad", "")))
        try:
            total_dinero += float(c) * float(p)
        except Exception:
            pass
        lineas_art.append(f"• {c} {u} <b>{n}</b>")
        
    resumen_items = "\n".join(lineas_art[:6])
    if len(lineas_art) > 6:
        resumen_items += f"\n<i>... y {len(lineas_art) - 6} productos más</i>"
        
    mensaje = (
        f"🍔 <b>BLITZCORE · ALBARÁN ARCHIVADO</b>\n\n"
        f"📍 <b>Centro:</b> {html.escape(str(centro))}\n"
        f"🏢 <b>Proveedor:</b> {html.escape(str(proveedor))}\n"
        f"💰 <b>Total estimado:</b> {total_dinero:.2f} €\n\n"
        f"📦 <b>Productos:</b> \n{resumen_items}\n\n"
        f"✅ <i>Stock sumado y actualizado en tiempo real</i>"
    )
    
    try:
        from sync_repo import enviar_telegram_seguro
        enviar_telegram_seguro(mensaje, parse_mode="HTML", timeout=5)
    except Exception:
        pass

def guardar_nueva_password(nueva_clave):
    secrets_path = os.path.join(BASE_DIR, ".streamlit", "secrets.toml")
    lineas = []
    encontrado = False
    if os.path.isfile(secrets_path):
        with open(secrets_path, "r", encoding="utf-8") as f:
            for line in f:
                if line.strip().startswith("password"):
                    lineas.append(f'password = "{nueva_clave}"\n')
                    encontrado = True
                else:
                    lineas.append(line)
    if not encontrado:
        lineas.insert(0, f'password = "{nueva_clave}"\n')
    with open(secrets_path, "w", encoding="utf-8") as f:
        f.writelines(lineas)

def verificar_autenticacion():
    # ⚡ Acceso directo y persistencia de sesión sin contraseñas repetidas (?admin=1 o ?auth=admin)
    if "admin" in st.query_params or st.query_params.get("auth") in ["Blitz008", "admin", "1", "si"]:
        st.session_state["autenticado"] = True
        st.query_params["auth"] = "admin"
        return True

    if st.session_state.get("autenticado", False):
        st.query_params["auth"] = "admin"
        return True

    cfg = obtener_configuracion_seguridad()

    st.markdown("""
    <style>
        .login-card {
            max-width: 440px;
            margin: 24px auto 10px auto;
            background: #ffffff;
            border-radius: 16px;
            padding: 28px 24px 20px 24px;
            box-shadow: 0 10px 25px -5px rgba(0, 0, 0, 0.08), 0 8px 10px -6px rgba(0, 0, 0, 0.06);
            border: 1px solid #e5e7eb;
            text-align: center;
        }
        .login-title {
            font-size: 1.55rem;
            font-weight: 800;
            color: #111827;
            margin-top: 10px;
            margin-bottom: 4px;
            font-family: 'Inter', -apple-system, sans-serif;
        }
        .login-sub {
            font-size: 0.88rem;
            color: #6b7280;
            margin-bottom: 20px;
        }
    </style>
    """, unsafe_allow_html=True)

    ruta_logo = os.path.join(BASE_DIR, "blitz_logo.jpg")
    logo_tag = ""
    if os.path.isfile(ruta_logo):
        with open(ruta_logo, "rb") as f_img:
            b64 = base64.b64encode(f_img.read()).decode()
            logo_tag = f'<img src="data:image/jpeg;base64,{b64}" style="width: 135px; border-radius: 12px; margin-bottom: 6px;">'

    col_a, col_b, col_c = st.columns([1, 2, 1])
    with col_b:
        if st.session_state.get("modo_recuperacion", False):
            # -------------------------------------------------------------
            # MODO RECUPERACIÓN DE CONTRASEÑA
            # -------------------------------------------------------------
            st.markdown(f"""
            <div class="login-card">
                {logo_tag}
                <div class="login-title">🔑 Recuperar Clave</div>
                <div class="login-sub">Correo vinculado: <b>{cfg.get("recovery_email", "salvaandreo@gmail.com")}</b></div>
            </div>
            """, unsafe_allow_html=True)

            with st.form("form_recuperar"):
                st.caption("Verifica tu identidad con tu correo y el PIN maestro:")
                email_input = st.text_input("Correo de recuperación:", placeholder="salvaandreo@gmail.com")
                pin_input = st.text_input("PIN Maestro de Seguridad:", type="password", placeholder="Introduce tu PIN maestro...")
                nueva_pass = st.text_input("Nueva contraseña deseada:", type="password", placeholder="Escribe tu nueva clave...")
                
                btn_cambiar = st.form_submit_button("🔄 Restablecer y Guardar Contraseña", use_container_width=True, type="primary")
                
                if btn_cambiar:
                    email_ok = (email_input.strip().lower() == cfg.get("recovery_email", "").strip().lower())
                    pin_ok = (pin_input.strip() == cfg.get("recovery_pin", "").strip())
                    
                    if not email_ok:
                        st.error("❌ El correo no coincide con el correo de recuperación registrado.")
                    elif not pin_ok:
                        st.error("❌ El PIN Maestro de seguridad es incorrecto.")
                    elif not nueva_pass.strip():
                        st.warning("⚠️ Debes escribir una nueva contraseña válida.")
                    else:
                        guardar_nueva_password(nueva_pass.strip())
                        st.success("✅ ¡Contraseña cambiada con éxito! Ya puedes iniciar sesión con tu nueva clave.")
                        st.session_state["modo_recuperacion"] = False
                        st.session_state["pass_restablecida"] = True

            col_v1, col_v2 = st.columns([1, 1])
            if col_v1.button("⬅️ Volver al Login", use_container_width=True):
                st.session_state["modo_recuperacion"] = False
                st.rerun()

        else:
            # -------------------------------------------------------------
            # ACCESO DIRECTO PARA LOCALES (DESTACADO Y SIN CONTRASEÑA)
            # -------------------------------------------------------------
            st.markdown(f"""
            <div class="login-card" style="margin-bottom: 12px; padding-bottom: 16px;">
                {logo_tag}
                <div class="login-title">🍔 Blitz Food</div>
                <div class="login-sub" style="margin-bottom: 10px;">Gestión de Stock y Operaciones</div>
            </div>
            """, unsafe_allow_html=True)

            st.markdown("""
            <div style="background: linear-gradient(135deg, #eff6ff 0%, #dbeafe 100%); border: 2px solid #2563eb; border-radius: 16px; padding: 18px 16px; margin-bottom: 14px; text-align: center; box-shadow: 0 4px 14px rgba(37, 99, 235, 0.12);">
                <div style="font-size: 1.15rem; font-weight: 800; color: #1e3a8a; margin-bottom: 4px;">
                    📱 ACCESO LOCALES (SIN CONTRASEÑA)
                </div>
                <div style="font-size: 0.88rem; color: #2563eb; font-weight: 600;">
                    Pulsa en tu local para entrar directamente:
                </div>
            </div>
            """, unsafe_allow_html=True)

            col_acc1, col_acc2 = st.columns(2)
            with col_acc1:
                if st.button("📍 BLITZ RONDA SUR", key="btn_login_ronda", use_container_width=True, type="primary"):
                    st.query_params["centro"] = "ronda_sur"
                    st.session_state["centro_movil"] = "ronda_sur"
                    st.rerun()
            with col_acc2:
                if st.button("📍 JUAN DE BORBÓN", key="btn_login_borbon", use_container_width=True, type="secondary"):
                    st.query_params["centro"] = "juan_borbon"
                    st.session_state["centro_movil"] = "juan_borbon"
                    st.rerun()

            st.markdown("<div style='margin: 28px 0 16px 0; border-top: 1px solid #e5e7eb; position: relative; text-align: center;'><span style='background: white; padding: 0 12px; color: #9ca3af; font-size: 0.78rem; font-weight: 700; position: relative; top: -11px;'>DIRECCIÓN Y ADMINISTRACIÓN</span></div>", unsafe_allow_html=True)

            with st.expander("🔒 Soy Administrador (Entrar al Panel General)", expanded=False):
                if st.session_state.get("pass_restablecida", False):
                    st.success("✅ Contraseña actualizada correctamente. Entra con tu nueva clave.")
                    st.session_state["pass_restablecida"] = False

                with st.form("form_autenticacion", clear_on_submit=False):
                    clave = st.text_input("Contraseña de acceso", type="password", placeholder="Escribe tu contraseña...", label_visibility="collapsed")
                    enviado = st.form_submit_button("🔓 Iniciar Sesión", use_container_width=True, type="primary")

                    if enviado:
                        p_valida = cfg.get("password", "Blitz008")
                        if clave.strip() in [p_valida, p_valida + "."]:
                            st.session_state["autenticado"] = True
                            st.query_params["auth"] = "admin"
                            st.rerun()
                        else:
                            st.error("❌ Contraseña incorrecta. Inténtalo de nuevo.")

                st.markdown("<div style='text-align: center; margin-top: 10px;'>", unsafe_allow_html=True)
                if st.button("❓ ¿Has olvidado tu contraseña?", key="btn_olvide_pass"):
                    st.session_state["modo_recuperacion"] = True
                    st.rerun()
                st.markdown("</div>", unsafe_allow_html=True)

    st.stop()

# -------------------------------------------------------------------------
# ACCESO DIRECTO PARA CENTROS (SIN CONTRASEÑAS NI PINS)
# E.g. https://blitz-stock.streamlit.app/?centro=ronda_sur
# -------------------------------------------------------------------------
centro_param = ""
try:
    for qk, qv in st.query_params.items():
        if qk.lower() in ["centro", "c", "local", "sede"]:
            val = qv[0] if isinstance(qv, list) else qv
            centro_param = str(val).strip().lower()
            break
except Exception:
    pass

if not centro_param and st.session_state.get("centro_movil"):
    centro_param = str(st.session_state.get("centro_movil")).strip().lower()

if centro_param and any(k in centro_param for k in ["ronda", "borbon", "juan"]):
    import importlib
    import gestion_pedidos_centros
    importlib.reload(gestion_pedidos_centros)
    gestion_pedidos_centros.render_interfaz_centro(centro_param)
    st.stop()

verificar_autenticacion()

# ==========================================
# DIÁLOGO MODAL Y GESTOR DE ALERTAS DE STOCK MÍNIMO
# ==========================================
import modulo_alertas_stock

if hasattr(st, "dialog"):
    @st.dialog("🚨 Alerta de Inventario: Stock Bajo Mínimos")
    def modal_alerta_stock_minimo(df_bajo):
        st.markdown(
            """
            <div style="background:#fef2f2; border:1px solid #fecaca; border-radius:10px; padding:12px 16px; margin-bottom:14px;">
                <span style="color:#b91c1c; font-weight:700; font-size:1rem;">⚠️ Atención: Se han detectado productos en o por debajo de su stock mínimo de seguridad.</span>
            </div>
            """, 
            unsafe_allow_html=True
        )
        
        centros_con_alerta = sorted(list(df_bajo["Centro"].dropna().unique()))
        c_sel = st.selectbox("📍 Filtrar por Centro:", ["(Todos los Centros)"] + centros_con_alerta, key="modal_sel_centro_alert")
        
        sub_df = df_bajo if c_sel == "(Todos los Centros)" else df_bajo[df_bajo["Centro"] == c_sel]
        
        vista_df = sub_df[["Centro", "Producto_Maestro", "Cantidad_Stock", "Stock_Minimo", "Deficit", "Unidad_Inventario"]].copy()
        vista_df.columns = ["Centro", "Producto", "Stock Actual", "Mínimo", "Falta Pedir", "Unidad"]
        
        st.dataframe(
            vista_df,
            use_container_width=True,
            column_config={
                "Stock Actual": st.column_config.NumberColumn(format="%.2f"),
                "Mínimo": st.column_config.NumberColumn(format="%.1f"),
                "Falta Pedir": st.column_config.NumberColumn(format="%.1f")
            },
            hide_index=True,
            height=280
        )
        
        col_m1, col_m2 = st.columns([1.5, 1])
        with col_m1:
            if st.button("🛒 Ir al Asistente de Pedidos", type="primary", use_container_width=True, key="btn_modal_go_pedidos"):
                st.session_state.seccion_activa = "🛒 Asistente de Compras y Pedidos"
                st.session_state["alerta_stock_vista"] = True
                st.rerun()
        with col_m2:
            if st.button("Entendido / Cerrar", use_container_width=True, key="btn_modal_cerrar"):
                st.session_state["alerta_stock_vista"] = True
                st.rerun()
else:
    def modal_alerta_stock_minimo(df_bajo):
        pass

# Comprobación de alertas globales
df_bajo_global = modulo_alertas_stock.obtener_articulos_bajo_minimo()

# Pop-up automático al iniciar sesión
if "alerta_stock_vista" not in st.session_state and not df_bajo_global.empty:
    st.session_state["alerta_stock_vista"] = True
    try:
        modulo_alertas_stock.disparar_alertas_externas_si_corresponde(minutos_cooldown=120)
    except Exception:
        pass
    modal_alerta_stock_minimo(df_bajo_global)

# ==========================================
# GESTOR DE TEMAS Y ESTILO CORPORATIVO
# ==========================================
with st.sidebar:
    ruta_logo_side = os.path.join(BASE_DIR, "blitz_logo.jpg")
    logo_b64 = ""
    if os.path.isfile(ruta_logo_side):
        with open(ruta_logo_side, "rb") as f_img:
            logo_b64 = base64.b64encode(f_img.read()).decode()

    # Encabezado lateral estilo Grubtech o Blitz
    if "tema_activo" not in st.session_state:
        st.session_state.tema_activo = "🏢 Oficina (GrubCenter)"

    if st.session_state.tema_activo == "🏢 Oficina (GrubCenter)":
        st.markdown("""
        <div style="display:flex; align-items:center; gap:8px; margin: 0 0 16px 2px; padding-top: 2px;">
            <span style="font-size:2.05rem; font-weight:800; color:#0066ff; letter-spacing:-0.5px; font-family:'Inter', sans-serif;">blitz<span style="color:#111827;">core</span></span>
        </div>
        """, unsafe_allow_html=True)
    else:
        st.markdown("""
        <div style="display:flex; align-items:center; gap:8px; margin: 0 0 14px 2px; padding-top: 2px;">
            <span style="font-size:2.05rem; font-weight:900; color:#ff0055; letter-spacing:0.5px; text-shadow:0 0 12px rgba(255,0,85,0.6);">BLITZ<span style="color:#ffffff;">CORE</span></span>
        </div>
        """, unsafe_allow_html=True)
        if os.path.isfile(ruta_logo_side):
            st.image(ruta_logo_side, width=120)

    st.markdown('<p style="font-size:0.8rem; font-weight:700; color:#9ca3af; text-transform:uppercase; letter-spacing:1px; margin:14px 0 10px 4px;">MENÚ PRINCIPAL</p>', unsafe_allow_html=True)
    
    if "seccion_activa" not in st.session_state:
        st.session_state.seccion_activa = "📡 Radar de Albaranes"
        
    if "nav_counter" not in st.session_state:
        st.session_state.nav_counter = 0

    def _nav_btn(etiqueta, seccion_obj, key_btn):
        activo = (st.session_state.seccion_activa == seccion_obj)
        if st.button(etiqueta, use_container_width=True, type="primary" if activo else "secondary", key=key_btn):
            st.session_state.seccion_activa = seccion_obj
            st.session_state.nav_counter += 1
            st.rerun()

    # 1. Fijos arriba (aislados de desplegables): Radar de Albaranes y Facturas
    _nav_btn("📡 Radar de Albaranes", "📡 Radar de Albaranes", "btn_nav_radar")
    st.markdown("<div style='margin-top: 6px;'></div>", unsafe_allow_html=True)
    _nav_btn("🧾 Facturas", "🧾 Facturas", "btn_nav_facturas")

    st.markdown("<div style='margin-top: 10px;'></div>", unsafe_allow_html=True)

    sec_act = st.session_state.seccion_activa
    secs_economia = {
        "💰 Beneficios",
        "📊 Ratio Compras vs Ventas",
        "💰 Rentabilidad y Food Cost",
        "📈 Evolución y Comparativa de Precios",
        "🏢 Proveedores",
    }
    secs_stock = {
        "📋 Pedidos Centros",
        "🛒 Asistente de Compras y Pedidos",
        "🔄 Traspasos entre Centros",
        "📦 Control de Inventario",
        "🚚 Food Truck Eventos",
    }
    secs_config = {
        "📚 Gestor de Diccionario",
        "📖 Gestión de Menú y Recetas",
        "⚡ Ventas y Cierre (Camarero10)",
    }

    # 2. Desplegable: Gestión Económica
    with st.expander("💼 Gestión Económica", expanded=(sec_act in secs_economia)):
        _nav_btn("💰 Beneficios", "💰 Beneficios", "btn_nav_beneficios")
        _nav_btn("📊 Compras vs Ventas", "📊 Ratio Compras vs Ventas", "btn_nav_consumos")
        _nav_btn("💰 Escandallos / Costes", "💰 Rentabilidad y Food Cost", "btn_nav_food_cost")
        _nav_btn("📈 Comparador Precios", "📈 Evolución y Comparativa de Precios", "btn_nav_graficas")
        _nav_btn("🏢 Proveedores", "🏢 Proveedores", "btn_nav_proveedores")

    # 3. Desplegable: Stock y Operativa
    titulo_stock = "📦 Stock y Operativa"
    if not df_bajo_global.empty:
        n_roturas = int(df_bajo_global["Es_Rotura"].sum())
        n_total = len(df_bajo_global)
        titulo_stock = f"📦 Stock y Operativa (🚨 {n_total})"
    with st.expander(titulo_stock, expanded=(sec_act in secs_stock)):
        _nav_btn("📋 Pedidos Centros", "📋 Pedidos Centros", "btn_nav_pedidos_centros")
        _nav_btn("🛒 Pedidos Proveedor", "🛒 Asistente de Compras y Pedidos", "btn_nav_pedidos")
        _nav_btn("🔄 Traspasos", "🔄 Traspasos entre Centros", "btn_nav_traspasos")
        _nav_btn("📦 Control Inventario", "📦 Control de Inventario", "btn_nav_inventario")
        _nav_btn("🚚 Food Truck Eventos", "🚚 Food Truck Eventos", "btn_nav_eventos")
        if not df_bajo_global.empty:
            txt_badge = f"🚨 {n_total} bajo mínimos ({n_roturas} roturas)" if n_roturas > 0 else f"🚨 {n_total} bajo mínimos"
            if st.button(txt_badge, use_container_width=True, key="btn_ver_modal_alerta_side", type="secondary"):
                modal_alerta_stock_minimo(df_bajo_global)

    # 4. Desplegable: Catálogo y Configuración
    with st.expander("⚙️ Catálogo y Ajustes", expanded=(sec_act in secs_config)):
        _nav_btn("📚 Diccionario", "📚 Gestor de Diccionario", "btn_nav_diccionario")
        _nav_btn("📖 Menú y Recetas", "📖 Gestión de Menú y Recetas", "btn_nav_recetas")
        _nav_btn("⚡ Ventas Camarero10", "⚡ Ventas y Cierre (Camarero10)", "btn_nav_ventas")
        st.divider()
        nuevo_tema = st.radio(
            "🎨 Tema Visual:",
            ["🏢 Oficina (GrubCenter)", "🍔 Blitz Neón"],
            index=0 if st.session_state.tema_activo == "🏢 Oficina (GrubCenter)" else 1,
            key="radio_tema"
        )
        if nuevo_tema != st.session_state.tema_activo:
            st.session_state.tema_activo = nuevo_tema
            st.rerun()
        if st.button("🚪 Cerrar Sesión", use_container_width=True, key="btn_cerrar_sesion"):
            st.session_state["autenticado"] = False
            for qk in ["auth", "admin"]:
                if qk in st.query_params:
                    del st.query_params[qk]
            st.rerun()

    seccion_activa = st.session_state.seccion_activa

    st.markdown("<div style='margin-top: 12px;'></div>", unsafe_allow_html=True)
    st.markdown("""
    <div style="display:flex; justify-content:space-between; align-items:center; padding:8px 10px; background:rgba(0,102,255,0.08); border-radius:8px; font-size:0.78rem; color:#0066ff; font-weight:700;">
        <span>👤 BLITZ FOOD S.L</span>
        <span style="color:#10b981;">● ACTIVO · ES</span>
    </div>
    """, unsafe_allow_html=True)

tema_activo = st.session_state.tema_activo

if tema_activo == "🍔 Blitz Neón":
    watermark_style = f"""
    .stApp::before {{
        content: "";
        position: fixed;
        top: 50%;
        left: 55%;
        transform: translate(-50%, -50%);
        width: 620px;
        height: 620px;
        background-image: url('data:image/jpeg;base64,{logo_b64}');
        background-size: contain;
        background-repeat: no-repeat;
        background-position: center;
        opacity: 0.07;
        pointer-events: none;
        z-index: 0;
        border-radius: 50%;
        filter: drop-shadow(0 0 50px rgba(255, 0, 85, 0.5));
    }}
    """ if logo_b64 else ""

    st.markdown(f"""
    <style>
        {watermark_style}
        /* Fondo más suave, carbón antracita */
        .stApp {{
            background-color: #141720 !important;
            color: #f1f5f9 !important;
        }}
        .blitz-title {{
            font-size: 2.2rem !important;
            font-weight: 900 !important;
            letter-spacing: 0.5px !important;
            color: #ffffff !important;
            text-transform: uppercase !important;
            margin: 0 !important;
            padding: 0 !important;
        }}
        .blitz-subtitle {{
            color: #ff0055 !important;
            font-weight: 700 !important;
            font-size: 0.95rem !important;
            letter-spacing: 1.5px !important;
            text-shadow: 0 0 12px rgba(255, 0, 85, 0.6) !important;
            margin: 2px 0 0 0 !important;
        }}
        .kpi-card {{
            background: linear-gradient(135deg, #1b202c 0%, #151924 100%);
            border: 1px solid #283244;
            border-left: 4px solid #ff0055 !important;
            border-radius: 10px;
            padding: 12px 16px;
            box-shadow: 0 4px 14px rgba(0, 0, 0, 0.35);
            margin-bottom: 12px;
            position: relative;
            z-index: 1;
        }}
        .kpi-title {{
            font-size: 0.75rem;
            font-weight: 700;
            text-transform: uppercase;
            color: #94a3b8;
            letter-spacing: 0.8px;
        }}
        .kpi-value {{
            font-size: 1.7rem;
            font-weight: 800;
            color: #ffffff;
            margin-top: 2px;
        }}
        div.stButton > button[kind="primary"] {{
            background: linear-gradient(135deg, #ff0055 0%, #d60047 100%) !important;
            color: white !important;
            border: none !important;
            border-radius: 8px !important;
            font-weight: 700 !important;
            box-shadow: 0 4px 15px rgba(255, 0, 85, 0.4) !important;
            transition: all 0.2s ease !important;
        }}
        div.stButton > button[kind="primary"]:hover {{
            transform: scale(1.02) !important;
            box-shadow: 0 6px 22px rgba(255, 0, 85, 0.75) !important;
        }}
        div.stButton > button:not([kind="primary"]) {{
            background-color: #1a202c !important;
            color: #e2e8f0 !important;
            border: 1px solid #2d3748 !important;
            border-radius: 8px !important;
        }}
        div.stButton > button:not([kind="primary"]):hover {{
            border-color: #ff0055 !important;
            color: #ff0055 !important;
        }}
        .stTabs [data-baseweb="tab-list"] {{
            gap: 6px;
            border-bottom: 2px solid #252e3d;
        }}
        .stTabs [data-baseweb="tab"] {{
            background-color: #181d28;
            border-radius: 8px 8px 0 0;
            padding: 8px 16px;
            color: #94a3b8;
            font-weight: 600;
            border: 1px solid #252e3d;
            border-bottom: none;
        }}
        .stTabs [aria-selected="true"] {{
            background-color: #212837 !important;
            color: #ffffff !important;
            border-color: #ff0055 !important;
            box-shadow: 0 -2px 12px rgba(255, 0, 85, 0.35) !important;
        }}
        /* Subir encabezado blitzstock bien arriba reduciendo padding */
        [data-testid="stSidebarHeader"] {{
            height: 0 !important;
            min-height: 0 !important;
            padding: 0 !important;
            margin: 0 !important;
            display: none !important;
        }}
        [data-testid="stSidebarContent"] {{
            padding-top: 0.8rem !important;
        }}
        [data-testid="stSidebarUserContent"] {{
            padding-top: 0.2rem !important;
        }}
        [data-testid="stSidebar"] {{
            background-color: #10131b !important;
            border-right: 1px solid #202735;
        }}
        /* Menú lateral vertical con más espacio y letras grandes */
        [data-testid="stSidebar"] [data-testid="stRadioGroup"],
        [data-testid="stSidebar"] div[role="radiogroup"] {{
            gap: 12px !important;
            display: flex !important;
            flex-direction: column !important;
            margin-top: 4px !important;
        }}
        [data-testid="stSidebar"] [data-testid="stRadioOption"],
        [data-testid="stSidebar"] div[role="radiogroup"] > label,
        [data-testid="stSidebar"] [data-testid="stRadioGroup"] > div {{
            padding: 10px 14px !important;
            border-radius: 9px !important;
            width: 100% !important;
            margin: 0 !important;
            margin-bottom: 5px !important;
            cursor: pointer !important;
            transition: all 0.18s ease-in-out !important;
            display: flex !important;
            align-items: center !important;
            min-height: 44px !important;
        }}
        [data-testid="stSidebar"] [data-testid="stRadioOption"]:hover,
        [data-testid="stSidebar"] div[role="radiogroup"] > label:hover,
        [data-testid="stSidebar"] [data-testid="stRadioGroup"] > div:hover {{
            background-color: rgba(255, 255, 255, 0.05) !important;
        }}
        [data-testid="stSidebar"] [data-testid="stRadioOption"]:has(input:checked),
        [data-testid="stSidebar"] div[role="radiogroup"] > label:has(input:checked) {{
            background-color: rgba(255, 0, 85, 0.15) !important;
        }}
        [data-testid="stSidebar"] [data-testid="stRadio"] p,
        [data-testid="stSidebar"] [data-testid="stRadioGroup"] p,
        [data-testid="stSidebar"] [data-testid="stRadioOption"] p,
        [data-testid="stSidebar"] div[role="radiogroup"] p,
        [data-testid="stSidebar"] div[role="radiogroup"] span {{
            font-size: 0.985rem !important;
            line-height: 1.4 !important;
            letter-spacing: -0.2px !important;
        }}
        [data-testid="stSidebar"] [data-testid="stRadioOption"]:has(input:checked) p,
        [data-testid="stSidebar"] div[role="radiogroup"] > label:has(input:checked) p {{
            color: #ff0055 !important;
            font-weight: 700 !important;
        }}
        [data-testid="stSidebar"] [data-testid="stRadioOption"]:not(:has(input:checked)) p,
        [data-testid="stSidebar"] div[role="radiogroup"] > label:not(:has(input:checked)) p {{
            color: #94a3b8 !important;
            font-weight: 500 !important;
        }}
    </style>
    """, unsafe_allow_html=True)
else:
    # 🏢 MODO OFICINA: INSPIRADO DIRECTAMENTE EN GRUBTECH / GRUBCENTER
    st.markdown("""
    <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&display=swap" rel="stylesheet">
    <style>
        html, body, [data-testid="stAppViewContainer"], .stApp, [data-testid="stSidebar"], .stMarkdown, p, h1, h2, h3, h4, h5, h6, input, select, textarea, div.stButton > button {
            font-family: 'Inter', -apple-system, BlinkMacSystemFont, sans-serif !important;
        }
        /* Preservar la fuente de iconos nativa de Streamlit para que los desplegables y flechas no muestren texto _arrow_right */
        [data-testid="stIconMaterial"], [data-testid="stIcon"], [data-testid*="Chevron"], [data-testid*="Icon"] {
            font-family: "Material Symbols Rounded" !important;
        }
        .stApp {
            background-color: #f3f4f6 !important;
            color: #111827 !important;
        }
        .blitz-title {
            font-size: 1.85rem !important;
            font-weight: 800 !important;
            color: #111827 !important;
            letter-spacing: -0.5px !important;
            margin: 0 !important;
            padding: 0 !important;
        }
        .blitz-subtitle {
            color: #0066ff !important;
            font-weight: 600 !important;
            font-size: 0.85rem !important;
            letter-spacing: 0.5px !important;
            margin: 2px 0 0 0 !important;
        }
        .kpi-card {
            background: #ffffff !important;
            border: 1px solid #e5e7eb !important;
            border-radius: 8px !important;
            padding: 14px 18px !important;
            box-shadow: 0 1px 3px rgba(0, 0, 0, 0.05), 0 1px 2px rgba(0, 0, 0, 0.03) !important;
            margin-bottom: 12px !important;
        }
        .kpi-title {
            font-size: 0.75rem !important;
            font-weight: 600 !important;
            text-transform: uppercase !important;
            color: #6b7280 !important;
            letter-spacing: 0.5px !important;
        }
        .kpi-value {
            font-size: 1.65rem !important;
            font-weight: 700 !important;
            color: #111827 !important;
            margin-top: 4px !important;
        }
        div.stButton > button[kind="primary"] {
            background-color: #0066ff !important;
            color: #ffffff !important;
            border-radius: 6px !important;
            font-weight: 600 !important;
            border: none !important;
            padding: 8px 16px !important;
            box-shadow: 0 1px 2px rgba(0, 102, 255, 0.2) !important;
            transition: all 0.15s ease-in-out !important;
        }
        div.stButton > button[kind="primary"]:hover {
            background-color: #0052cc !important;
            box-shadow: 0 4px 10px rgba(0, 102, 255, 0.3) !important;
        }
        div.stButton > button:not([kind="primary"]) {
            background-color: #ffffff !important;
            color: #374151 !important;
            border: 1px solid #d1d5db !important;
            border-radius: 6px !important;
            font-weight: 500 !important;
        }
        div.stButton > button:not([kind="primary"]):hover {
            background-color: #f9fafb !important;
            border-color: #9ca3af !important;
            color: #111827 !important;
        }
        /* Subir encabezado blitzstock bien arriba reduciendo padding del sidebar */
        [data-testid="stSidebarHeader"] {
            height: 0 !important;
            min-height: 0 !important;
            padding: 0 !important;
            margin: 0 !important;
            display: none !important;
        }
        [data-testid="stSidebarContent"] {
            padding-top: 0.8rem !important;
        }
        [data-testid="stSidebarUserContent"] {
            padding-top: 0.2rem !important;
        }
        [data-testid="stSidebar"] {
            background-color: #ffffff !important;
            border-right: 1px solid #e5e7eb !important;
        }

        /* Menú lateral vertical GrubCenter: espaciado generoso a lo alto sin apelotonamiento */
        [data-testid="stSidebar"] [data-testid="stRadioGroup"],
        [data-testid="stSidebar"] div[role="radiogroup"] {
            gap: 12px !important;
            display: flex !important;
            flex-direction: column !important;
            margin-top: 4px !important;
        }
        [data-testid="stSidebar"] [data-testid="stRadioOption"],
        [data-testid="stSidebar"] div[role="radiogroup"] > label,
        [data-testid="stSidebar"] [data-testid="stRadioGroup"] > div {
            padding: 10px 14px !important;
            border-radius: 9px !important;
            width: 100% !important;
            margin: 0 !important;
            margin-bottom: 5px !important;
            cursor: pointer !important;
            transition: all 0.18s ease-in-out !important;
            display: flex !important;
            align-items: center !important;
            background-color: transparent !important;
            min-height: 44px !important;
        }
        [data-testid="stSidebar"] [data-testid="stRadioOption"]:hover,
        [data-testid="stSidebar"] div[role="radiogroup"] > label:hover,
        [data-testid="stSidebar"] [data-testid="stRadioGroup"] > div:hover {
            background-color: #f3f4f6 !important;
        }
        [data-testid="stSidebar"] [data-testid="stRadioOption"]:has(input:checked),
        [data-testid="stSidebar"] div[role="radiogroup"] > label:has(input:checked),
        [data-testid="stSidebar"] [data-testid="stRadioOption"][aria-checked="true"] {
            background-color: #e8f0fe !important;
        }

        /* Tipografía de las opciones: TAMAÑO AJUSTADO JUSTO POR ENCIMA DEL ORIGINAL */
        [data-testid="stSidebar"] [data-testid="stRadio"] p,
        [data-testid="stSidebar"] [data-testid="stRadioGroup"] p,
        [data-testid="stSidebar"] [data-testid="stRadioOption"] p,
        [data-testid="stSidebar"] div[role="radiogroup"] p,
        [data-testid="stSidebar"] div[role="radiogroup"] span {
            font-size: 0.985rem !important;
            line-height: 1.4 !important;
            letter-spacing: -0.2px !important;
        }
        [data-testid="stSidebar"] [data-testid="stRadioOption"]:has(input:checked) p,
        [data-testid="stSidebar"] div[role="radiogroup"] > label:has(input:checked) p,
        [data-testid="stSidebar"] [data-testid="stRadioOption"][aria-checked="true"] p {
            color: #0066ff !important;
            font-weight: 700 !important;
        }
        [data-testid="stSidebar"] [data-testid="stRadioOption"]:not(:has(input:checked)) p,
        [data-testid="stSidebar"] div[role="radiogroup"] > label:not(:has(input:checked)) p {
            color: #1f2937 !important;
            font-weight: 500 !important;
        }
        [data-testid="stDataFrame"] {
            border: 1px solid #e5e7eb !important;
            border-radius: 8px !important;
            background: #ffffff !important;
        }
    </style>
    """, unsafe_allow_html=True)

# Encabezado con Logo Oficial
col_head_logo, col_head_txt = st.columns([1, 11])
with col_head_logo:
    ruta_logo_ico = os.path.join(BASE_DIR, "blitz_logo.jpg")
    if os.path.isfile(ruta_logo_ico):
        st.image(ruta_logo_ico, width=72)
with col_head_txt:
    st.markdown('<h1 class="blitz-title">BLITZCORE</h1>', unsafe_allow_html=True)
    st.markdown('<p class="blitz-subtitle">CENTRO DE MANDO &bull; CONTROL DE INVENTARIO Y ESCANDALLOS</p>', unsafe_allow_html=True)

if "ia_procesada" not in st.session_state:
    st.session_state.ia_procesada = False
if "articulos_ia" not in st.session_state:
    st.session_state.articulos_ia = []
if "proveedor_ia" not in st.session_state:
    st.session_state.proveedor_ia = ""
if "archivo_actual" not in st.session_state:
    st.session_state.archivo_actual = None
if "centro_destino" not in st.session_state:
    st.session_state.centro_destino = ""

# ==========================================
# SECCIÓN: CONTENIDO PRINCIPAL POR MENÚ LATERAL
# ==========================================
if seccion_activa == "📡 Radar de Albaranes":
    err_cons_prev = st.session_state.pop("error_consumos_persistente", "")
    if err_cons_prev:
        st.error(err_cons_prev)

    # ⚡ 1. Sincronización automática inmediata cada vez que entras a la app:
    # Descarga desde GitHub cualquier albarán nuevo que haya entrado desde los móviles
    try:
        import importlib
        import sync_repo
        importlib.reload(sync_repo)
        sync_repo.descargar_csvs_maestros(ttl_segundos=25)
        sync_repo.descargar_archivos_de_github(["Entrada_Juan_Borbon", "Entrada_Ronda_Sur", "Entrada_FoodTruck_1", "Entrada_FoodTruck_2", "Albaranes_Pendientes"])
    except Exception as e_sync_ini:
        print(f"Error sincronizando al inicio: {e_sync_ini}")

    # Barra de sincronización manual rápida
    col_radar_title, col_radar_sync = st.columns([3, 1])
    with col_radar_title:
        st.caption("Bandeja de digitalización de albaranes escaneados en locales")
    with col_radar_sync:
        if st.button("🔄 Sincronizar Albaranes", use_container_width=True, help="Comprueba y descarga nuevos albaranes subidos desde los móviles a GitHub"):
            with st.spinner("Sincronizando con GitHub..."):
                try:
                    import importlib
                    import sync_repo
                    importlib.reload(sync_repo)
                    sync_repo.descargar_csvs_maestros(force=True)
                    nuevos = sync_repo.descargar_archivos_de_github(["Entrada_Juan_Borbon", "Entrada_Ronda_Sur", "Entrada_FoodTruck_1", "Entrada_FoodTruck_2", "Albaranes_Pendientes"])
                    if nuevos:
                        st.success(f"¡{len(nuevos)} albarán(es) nuevo(s) descargado(s)!")
                    else:
                        st.info("No hay albaranes nuevos en la nube.")
                except Exception as err:
                    st.error(f"Error sincronizando: {err}")
                time.sleep(0.5)
                st.rerun()

    archivos_ya_reg = set()
    if os.path.isfile(ARCHIVO_COMPRAS_ALBARANES):
        try:
            with open(ARCHIVO_COMPRAS_ALBARANES, mode='r', encoding='utf-8-sig') as _f_reg:
                for _r_reg in csv.DictReader(_f_reg):
                    _a_reg = str(_r_reg.get("Archivo", "")).strip()
                    if _a_reg:
                        for _p_reg in _a_reg.split("+"):
                            if _p_reg.strip():
                                archivos_ya_reg.add(_p_reg.strip())
        except Exception:
            pass

    archivos_en_cola = []
    for carpeta in CARPETAS_ENTRADA:
        if os.path.exists(carpeta):
            for f in os.listdir(carpeta):
                if f.lower().endswith(EXTENSIONES_ALBARAN):
                    if f in archivos_ya_reg:
                        try:
                            _dst_p = os.path.join(CARPETA_PROCESADOS, f)
                            if os.path.exists(_dst_p):
                                _b_p, _e_p = os.path.splitext(f)
                                _dst_p = os.path.join(CARPETA_PROCESADOS, f"{_b_p}_{int(time.time())}{_e_p}")
                            shutil.move(os.path.join(carpeta, f), _dst_p)
                        except Exception:
                            pass
                        continue
                    archivos_en_cola.append((carpeta, f))

    # Métricas Dinámicas (KPIs) - Visibles exclusivamente en Radar de Albaranes
    total_albaranes = len(archivos_en_cola)

    total_recetas = 0
    if os.path.isfile(ARCHIVO_RECETAS):
        try:
            df_r_kpi = pd.read_csv(ARCHIVO_RECETAS, encoding='utf-8-sig')
            total_recetas = len(df_r_kpi["Plato"].dropna().unique())
        except Exception:
            pass

    total_maestros = 0
    if os.path.isfile(ARCHIVO_EQUIVALENCIAS):
        try:
            df_e_kpi = pd.read_csv(ARCHIVO_EQUIVALENCIAS, encoding='utf-8-sig')
            total_maestros = len(df_e_kpi["Producto_Maestro_Blitz"].dropna().unique())
        except Exception:
            pass

    col_k1, col_k2, col_k3, col_k4 = st.columns(4)
    col_k1.markdown(f'<div class="kpi-card"><div class="kpi-title">📥 Albaranes en Cola</div><div class="kpi-value">{total_albaranes}</div></div>', unsafe_allow_html=True)
    col_k2.markdown(f'<div class="kpi-card"><div class="kpi-title">🍔 Platos en Carta</div><div class="kpi-value">{total_recetas}</div></div>', unsafe_allow_html=True)
    col_k3.markdown(f'<div class="kpi-card"><div class="kpi-title">📚 Artículos Diccionario</div><div class="kpi-value">{total_maestros}</div></div>', unsafe_allow_html=True)
    col_k4.markdown(f'<div class="kpi-card"><div class="kpi-title">⚡ Motor IA Vision</div><div class="kpi-value" style="color:#10b981;font-size:1.4rem;margin-top:6px;">ACTIVO (v3.8)</div></div>', unsafe_allow_html=True)
    st.write("")
    
    # 🕒 Ordenar SIEMPRE por fecha/hora más reciente primero (enteros para que '(1)' y '(2)' queden contiguos)
    def _parse_nombre_escaneo(nombre):
        m_dt = re.search(r'(\d{8})[-_]?(\d{4,6})?', str(nombre))
        m_cp = re.search(r'\((\d+)\)', str(nombre))
        f_num = int(m_dt.group(1)) if m_dt else 0
        h_raw = (m_dt.group(2) or "0") if m_dt else "0"
        h_num = int(h_raw[:4]) if len(h_raw) >= 4 else int(h_raw)
        c_num = int(m_cp.group(1)) if m_cp else 0
        return (f_num, h_num, c_num, str(nombre))

    def _minutos_escaneo(nombre):
        f_num, h_num, _, _ = _parse_nombre_escaneo(nombre)
        if f_num >= 20000101:
            try:
                y, m, d = f_num // 10000, (f_num // 100) % 100, f_num % 100
                hh, mm = h_num // 100, h_num % 100
                return int(datetime.datetime(y, m, d, min(hh, 23), min(mm, 59)).timestamp() // 60)
            except Exception:
                return 0
        return 0

    archivos_en_cola.sort(key=lambda it: _parse_nombre_escaneo(it[1]), reverse=True)
    
    if len(archivos_en_cola) == 0:
        st.info("Bandeja limpia. Esperando nuevos albaranes...")
        if st.button("🔄 Buscar y Descargar Albaranes Nuevos de la Nube", type="primary", use_container_width=True):
            with st.spinner("Buscando albaranes en GitHub..."):
                try:
                    import importlib
                    import sync_repo
                    importlib.reload(sync_repo)
                    sync_repo.descargar_csvs_maestros(force=True)
                    nuevos = sync_repo.descargar_archivos_de_github(["Entrada_Juan_Borbon", "Entrada_Ronda_Sur", "Entrada_FoodTruck_1", "Entrada_FoodTruck_2", "Albaranes_Pendientes"])
                    if nuevos:
                        st.success(f"¡Se han descargado {len(nuevos)} albarán(es) nuevo(s)!")
                    else:
                        st.info("Todo al día, no hay albaranes pendientes en la nube.")
                except Exception as e_desc:
                    st.error(f"Error al sincronizar: {e_desc}")
                time.sleep(0.5)
                st.rerun()
    else:
        if len(archivos_en_cola) > 1:
            opciones_cola = [f"📍 {os.path.basename(c).replace('Entrada_', '').replace('_', ' ')} ➔ {f}" for c, f in archivos_en_cola]
            sel_idx = st.selectbox("📑 Selecciona el albarán que deseas revisar:", range(len(archivos_en_cola)), format_func=lambda i: opciones_cola[i])
            carpeta_origen, archivo_actual = archivos_en_cola[sel_idx]
        else:
            carpeta_origen, archivo_actual = archivos_en_cola[0]

        ruta_origen = os.path.join(carpeta_origen, archivo_actual)
        
        st.warning(f"Tienes {len(archivos_en_cola)} albarán(es) pendiente(s).")
        
        if st.session_state.archivo_actual != ruta_origen:
            st.session_state.ia_procesada = False
            st.session_state.articulos_ia = []
            st.session_state.proveedor_ia = ""
            st.session_state.centro_destino = ""
            st.session_state.num_albaran_ia = ""
            st.session_state.fecha_albaran_ia = ""
            st.session_state.pagina_actual_ia = 1
            st.session_state.total_paginas_ia = 1
            st.session_state.archivo_segunda_pagina = ""
            st.session_state.archivos_paginas_extra = []
            st.session_state.desajuste_paginas_msg = ""
            st.session_state.archivo_actual = ruta_origen

        col_foto, col_datos = st.columns([1, 2])
        with col_foto:
            # 🛡️ Comprobación previa de imagen idéntica (Hash MD5)
            es_dup_img, motivo_dup_img, _ = verificar_albaran_duplicado(ruta_origen, "", "", "", 0.0)
            if es_dup_img:
                st.error(f"🚨 **FOTO DUPLICADA DETECTADA:**\n\n{motivo_dup_img}")
                if st.button("🗑️ Descartar Foto Duplicada", type="secondary", key=f"btn_desc_foto_{archivo_actual}", use_container_width=True):
                    rutas_extra_desc = [st.session_state.get("archivo_segunda_pagina", "")] + list(st.session_state.get("archivos_paginas_extra", []))
                    _descartar_archivos_albaran(ruta_origen, rutas_extra_desc)
                    st.warning(f"🗑️ Albarán descartado y movido a descartes ({archivo_actual}).")
                    time.sleep(0.6)
                    st.rerun()

            # 📑 GESTIÓN DE ALBARANES DE 2 O MÁS PÁGINAS (MAKRO, COCA-COLA, ETC.)
            # Al escanearse juntos van seguidos en cola: priorizar el vecino más cercano en hora de escaneo
            archivos_mismo_centro = [f for c, f in archivos_en_cola if c == carpeta_origen]
            idx_en_centro = archivos_mismo_centro.index(archivo_actual) if archivo_actual in archivos_mismo_centro else -1
            vecino_anterior = archivos_mismo_centro[idx_en_centro - 1] if idx_en_centro > 0 else None
            vecino_siguiente = archivos_mismo_centro[idx_en_centro + 1] if (0 <= idx_en_centro and idx_en_centro + 1 < len(archivos_mismo_centro)) else None

            ts_actual = _minutos_escaneo(archivo_actual)
            candidatos_vecinos = []
            etiquetas_vecinos = {}
            if vecino_siguiente:
                candidatos_vecinos.append((abs(_minutos_escaneo(vecino_siguiente) - ts_actual), 0, vecino_siguiente))
                etiquetas_vecinos[vecino_siguiente] = f"➡️ Siguiente escaneo: {vecino_siguiente}"
            if vecino_anterior:
                candidatos_vecinos.append((abs(_minutos_escaneo(vecino_anterior) - ts_actual), 1, vecino_anterior))
                etiquetas_vecinos[vecino_anterior] = f"⬅️ Escaneo anterior: {vecino_anterior}"
            candidatos_vecinos.sort(key=lambda x: (x[0], x[1]))
            vecinos_prioritarios = [x[2] for x in candidatos_vecinos]

            otros_restantes = [f for f in archivos_mismo_centro if f != archivo_actual and f not in vecinos_prioritarios]
            otros_archivos = vecinos_prioritarios + otros_restantes
            segunda_pag_sugerida = otros_archivos[0] if otros_archivos else None

            chk_nitidez = st.checkbox(
                "✨ Mejorar Nitidez y Contraste (Foto borrosa / tinta tenue)",
                value=False,
                key=f"chk_nitidez_{archivo_actual}",
                help="Aumenta la resolución (2500px), el contraste y el enfoque de la foto antes de enviarla a la IA."
            )

            key_chk_multi = f"chk_multi_{archivo_actual}"
            key_sel_pag2 = f"sel_pag2_{archivo_actual}"
            key_extra_pags = f"sel_pags_extra_{archivo_actual}"
            if st.session_state.pop(f"desmarcar_multi_{archivo_actual}", False):
                st.session_state[key_chk_multi] = False
            vecina_pend = st.session_state.pop(f"activar_multi_{archivo_actual}", None)
            if vecina_pend:
                st.session_state[key_chk_multi] = True
                st.session_state[key_sel_pag2] = vecina_pend
            extra_pend = st.session_state.pop(f"activar_multi_extra_{archivo_actual}", None)
            if extra_pend is not None:
                st.session_state[key_extra_pags] = [f for f in extra_pend if f in otros_archivos]

            chk_multipagina = st.checkbox(
                "📑 Este albarán tiene 2 o más páginas (unir escaneos seguidos)",
                value=bool(st.session_state.get("archivo_segunda_pagina")),
                key=key_chk_multi,
                help="Actívalo para unir esta hoja con la página anterior/siguiente (o varias páginas seguidas: 1/3, 2/3, 3/3...) y procesarlas juntas."
            )

            ruta_segunda_pag = None
            rutas_paginas_extra = []
            if chk_multipagina and otros_archivos:
                idx_def = 0
                if segunda_pag_sugerida and segunda_pag_sugerida in otros_archivos:
                    idx_def = otros_archivos.index(segunda_pag_sugerida)
                sel_pag2 = st.selectbox(
                    "📄 Selecciona la otra página (escaneo consecutivo):",
                    otros_archivos,
                    index=idx_def,
                    format_func=lambda f_op: etiquetas_vecinos.get(f_op, f_op),
                    key=key_sel_pag2
                )
                ruta_segunda_pag = os.path.join(carpeta_origen, sel_pag2)
                st.session_state.archivo_segunda_pagina = ruta_segunda_pag

                opciones_extra = [f for f in otros_archivos if f != sel_pag2]
                if opciones_extra:
                    sel_extra = st.multiselect(
                        "📚 Si tiene 3 o más páginas, añade las hojas extra (3/3, 4/4...):",
                        opciones_extra,
                        format_func=lambda f_op: etiquetas_vecinos.get(f_op, f_op),
                        key=key_extra_pags
                    )
                    rutas_paginas_extra = [os.path.join(carpeta_origen, f_ex) for f_ex in sel_extra]
                    st.session_state.archivos_paginas_extra = rutas_paginas_extra
                else:
                    st.session_state.archivos_paginas_extra = []
            elif not chk_multipagina:
                st.session_state.archivo_segunda_pagina = ""
                st.session_state.archivos_paginas_extra = []

            rutas_adjuntas = [r for r in ([ruta_segunda_pag] + rutas_paginas_extra) if r and os.path.isfile(r)]
            if rutas_adjuntas:
                titulos_tabs = ["📄 Hoja actual"] + [f"📄 Página {idx_p + 2}" for idx_p in range(len(rutas_adjuntas))]
                tabs_prev = st.tabs(titulos_tabs)
                with tabs_prev[0]:
                    _render_preview_albaran(ruta_origen, caption=f"Hoja actual: {archivo_actual}", mejorar_nitidez=chk_nitidez)
                for idx_p, r_adj in enumerate(rutas_adjuntas):
                    with tabs_prev[idx_p + 1]:
                        _render_preview_albaran(r_adj, caption=f"Página {idx_p + 2}: {os.path.basename(r_adj)}", mejorar_nitidez=chk_nitidez)
            else:
                _render_preview_albaran(ruta_origen, caption=f"En cola: {archivo_actual}" + (" (Nitidez Mejorada)" if chk_nitidez else ""), mejorar_nitidez=chk_nitidez)
            
        with col_datos:
            centros_blitz = [
                "Blitz Juan de Borbón", 
                "Blitz Ronda Sur", 
                "Food Truck Grande", 
                "Food Truck Pequeña"
            ]
            
            # 🛡️ Detectar centro automáticamente desde la carpeta de origen
            carpeta_norm = os.path.normpath(carpeta_origen)
            if "Entrada_Ronda_Sur" in carpeta_norm or "Ronda_Sur" in carpeta_norm:
                idx_centro = 1
            elif "Entrada_FoodTruck_1" in carpeta_norm or "FoodTruck_1" in carpeta_norm:
                idx_centro = 2
            elif "Entrada_FoodTruck_2" in carpeta_norm or "FoodTruck_2" in carpeta_norm:
                idx_centro = 3
            elif "Entrada_Juan_Borbon" in carpeta_norm or "Juan_Borbon" in carpeta_norm:
                idx_centro = 0
            else:
                idx_centro = 0
                
            centro_seleccionado = st.selectbox(
                "📍 Centro de Recepción (Autodetectado por carpeta):", 
                centros_blitz, 
                index=idx_centro,
                key=f"centro_{archivo_actual}"
            )
            st.session_state.centro_destino = centro_seleccionado
            st.info(f"📁 Origen del escaneo: **{carpeta_origen}**")

            
            clave_activa_check = obtener_api_key_gemini()
            if not clave_activa_check:
                st.error("🔑 **Falta configurar la clave API de Google Gemini (Google AI Studio)**")
                st.markdown("""
                Para leer albaranes con Inteligencia Artificial se requiere una clave gratuita de **Google AI Studio** (empieza siempre por `AIzaSy...`).
                
                👉 **[Consigue tu clave gratis en 15 segundos aquí](https://aistudio.google.com/app/apikey)** (Inicia sesión con tu cuenta de Google y pulsa *Create API key*).
                """)
                c_k1, c_k2 = st.columns([3, 1])
                with c_k1:
                    k_input = st.text_input("Pega tu API Key de Gemini aquí:", type="password", placeholder="AIzaSy...", label_visibility="collapsed", key=f"input_k_{archivo_actual}")
                with c_k2:
                    if st.button("💾 Guardar Clave", key=f"btn_save_k_{archivo_actual}", use_container_width=True):
                        if len(k_input.strip()) >= 15:
                            st.session_state.gemini_api_key = k_input.strip()
                            try:
                                sec_file = os.path.join(BASE_DIR, ".streamlit", "secrets.toml")
                                os.makedirs(os.path.dirname(sec_file), exist_ok=True)
                                txt = ""
                                if os.path.exists(sec_file):
                                    with open(sec_file, "r", encoding="utf-8") as sf:
                                        txt = sf.read()
                                lines = [l for l in txt.splitlines() if not l.startswith("GEMINI_API_KEY")]
                                lines.append(f'GEMINI_API_KEY = "{k_input.strip()}"')
                                with open(sec_file, "w", encoding="utf-8") as sf:
                                    sf.write("\n".join(lines) + "\n")
                            except Exception:
                                pass
                            st.success("✅ ¡Clave guardada con éxito!")
                            st.rerun()
                        else:
                            st.error("Por favor, introduce una clave API válida de Google.")

            col_proc, col_desc_top = st.columns([2, 1])
            _pulsar_ia = col_proc.button("🧠 Procesar con Inteligencia Artificial", type="primary", use_container_width=True)
            if col_desc_top.button("🗑️ Descartar foto", type="secondary", key=f"btn_desc_top_{archivo_actual}", use_container_width=True, help="Mueve la imagen a Albaranes_Descartados sin procesarla ni sumar stock."):
                rutas_extra_desc = [st.session_state.get("archivo_segunda_pagina", "")] + list(st.session_state.get("archivos_paginas_extra", []))
                _descartar_archivos_albaran(ruta_origen, rutas_extra_desc)
                st.warning(f"🗑️ Archivo descartado ({archivo_actual}).")
                time.sleep(0.6)
                st.rerun()

            if _pulsar_ia or st.session_state.pop("auto_procesar_multi", False):
                st.session_state.centro_destino = centro_seleccionado
                with st.spinner('Analizando documento con Visión Artificial...'):
                    try:
                        clave_activa = obtener_api_key_gemini()
                        if not clave_activa:
                            raise ValueError("Clave API de Google no configurada.")

                        cliente_ia_activo = genai.Client(api_key=clave_activa)
                        img = _preparar_contenido_ia(ruta_origen, mejorar_nitidez=chk_nitidez)
                        
                        prompt_estricto = """
                        Eres un OCR experto de facturas y albaranes de hostelería. Lee este documento con máxima precisión.
                        Reglas de extracción obligatorias:
                        1. Ignora líneas de agrupaciones o categorías. Solo extrae productos reales.
                        2. Si la cantidad tiene formato '12/12' extrae el número entregado (el primero; si pone '0/8' y el importe es 0,00 €, son 0 entregados).
                        3. Extrae la unidad exacta (ej. CAJA, BOTE, KG, etc.).
                        4. Prohibido traducir los nombres de los productos.
                        5. REGLA DE PRECIO UNITARIO VS IMPORTE TOTAL (CRÍTICO EN TODOS LOS PROVEEDORES): Extrae SIEMPRE el PRECIO UNITARIO NETO de 1 sola unidad/caja/bulto, JAMÁS el 'Importe' total de la línea multiplicado por la cantidad. Si la cantidad es 5 cajas y el Importe total es 41.76 € (siendo el precio de 1 caja 8.35 €), pon OBLIGATORIAMENTE precio_final: 8.35 (NUNCA 41.76). Comprueba SIEMPRE que cantidad * precio_final ≈ Importe total de la línea. Si la línea tiene columna de descuento en porcentaje (DTO %) o descuento en euros (DTO €), APLICA SIEMPRE EL DESCUENTO AL PRECIO UNITARIO: si es DTO %, precio_final = precio * (1 - dto/100) — ejemplo real LA VACA ROSA: si Precio es 15.50 y DTO % es 25.80 para 29.00 kg con Total 333.53 €, pon OBLIGATORIAMENTE precio_final: 11.50 (333.53 / 29.00 = 11.50, JAMÁS 15.50 sin descuento); si es DTO € (descuento en euros), resta el descuento al precio: precio_final = precio - dto_euros (ejemplo: si Precio es 12.25 y Dto € es 0.90, el precio_final neto es 11.35). Pon siempre el precio unitario neto resultante.
                        6. REGLA DE PESO Y UNIDADES: Si un artículo está facturado por peso (la columna de cantidad son kilos, ej. "58.8" o "58.8 KG" a un precio por kilo como 11.50 €), extrae la unidad "KG" y cantidad exacta de kilos (58.8). NO pongas unidad "CAJA" si la cantidad son kilos (58.8 kilos no son 58.8 cajas). Solo si la línea indica explícitamente el número de bultos/cajas facturadas (ej. "6 CAJAS"), pon "CAJA".
                        7. REGLA DE LÍNEAS DE REGALO / PROMOCIONES: Si un albarán tiene líneas del mismo producto con precio 0.00 € (ej. regalo, promoción 10+1), extráelas también con su cantidad real y precio 0.00.
                        8. REGLA DE COMPROBACIÓN MATEMÁTICA Y LEGIBILIDAD (DOBLE CHECK OBLIGATORIO): En albaranes con impresión matricial, números poco nítidos o tinta tenue (como albaranes de MORALES, Hermanos Morales, tickets de caja, etc.), verifica SIEMPRE matemáticamente con las columnas de Importe: precio_final = importe_linea / cantidad (o precio x cantidad = importe). Si el número impreso es ambiguo (por ejemplo parece 4.05 pero 12 x 4.50 = 54.00), usa SIEMPRE el precio matemáticamente coherente con el importe total (4.50).
                        9. REGLA DE CONTEXTO DE HAMBURGUESERÍA (NUNCA SALMÓN): Este negocio es una hamburguesería gourmet (Blitz Burger). En albaranes de charcutería/embutidos (como MORALES, etc.) donde aparezca LITERALMENTE una palabra cortada o poco nítida terminada en 'AHUMADO LONCHAS' (ej. '[...]ON AHUMADO LONCHAS' o '...N AHUMADO LONCHAS', con IVA 10% y precio ~4.50 €/kg), se trata SIEMPRE de 'BACON AHUMADO LONCHAS', JAMÁS de salmón. El salmón no se utiliza en hamburguesería y tiene un precio muy superior. PROHIBIDO aplicar esta regla a líneas que NO contengan 'AHUMADO'/'LONCHAS', que estén tachadas por encima de palabras de gestión/logística, que tengan código '110191000', IVA 21% o precio 4.13 € (en MORALES eso es 'CARGO POR GESTION DISTRIBUCION Y LOGISTICA', NUNCA bacon).
                        10. REGLA DE NÚMERO DE PÁGINA (ESPECIAL MAKRO Y COCA-COLA): En proveedores como MAKRO, COCA-COLA (y en cualquier otro albarán), busca en la esquina superior derecha la numeración de página. MAKRO suele poner 'Página: 1/2', 'Página: 2/2', etc. COCA-COLA suele poner en el cuadro superior derecho 'Página: 1/2', 'Página: 2/2', etc. Extrae el número de página actual (pagina_actual) como entero y el total de páginas (total_paginas) como entero. Si solo hay 1 página o no indica nada, pon pagina_actual: 1 y total_paginas: 1.
                        11. REGLA DE MÚLTIPLES IMÁGENES / PÁGINAS ADJUNTAS: Si se proporcionan 2 o más imágenes juntas, verifica PRIMERO que todas correspondan al MISMO proveedor y al MISMO número de albarán. Si corresponden al mismo documento, combina y extrae TODOS los artículos de todas las páginas en 'articulos' y pon "paginas_coinciden": true.
                        12. REGLA ANTI-MEZCLA OBLIGATORIA: Si se proporcionan 2 o más imágenes juntas pero alguna pertenece a un PROVEEDOR DISTINTO (ej. Coca-Cola y La Vaca Rosa) o a un NÚMERO DE ALBARÁN DISTINTO, pon OBLIGATORIAMENTE "paginas_coinciden": false, explica los documentos distintos en "motivo_desajuste" (ej. "Hoja 1 es de COCA-COLA Nº 4539017000 y Hoja 2 es de LA VACA ROSA Nº 1-005392"), y extrae ÚNICAMENTE los artículos de la primera imagen sin mezclar productos de las demás.
                        13. REGLA MAKRO (UNIDADES VS FORMATO E IMPORTE UNITARIO VS TOTAL): En albaranes de MAKRO extrae SIEMPRE "importe_neto_linea" = columna 'Importe total' (0.0 si pone 0,00 €). Si la columna 'Formato' empieza por '1 ' (ej. '1 BOLSA', '1 FRASCO', '1 RETRACTIL', '1 KILO'), "cantidad" = Unidades entregadas (ej. en '40/40' pon 40; si Unidades trae peso decimal tipo '1,46/1,35' con '1 KILO', pon 1.46 y "unidad": "KG") y "precio_final" = 'Importe unitario (neto)'. PERO si 'Formato' lleva un multiplicador > 1 (ej. '2 FRASCO', '3 FRASCO', '2 BOLSA', '4 RETRACTIL', '2 RETRACTIL'), 'Importe unitario (neto)' es el precio de 1 unidad suelta y 'Importe total' = Unidades × N_Formato × Importe unitario (ej. 3/3 con '2 FRASCO' a 1.90 € son 6 frascos = 11.40 €; 1/1 con '4 RETRACTIL' a 1.33 € son 4 retractiles = 5.30 €; 1/1 con '2 BOLSA' a 1.60 € son 2 bolsas = 3.19 €). Pon OBLIGATORIAMENTE "cantidad" = Unidades × N_Formato (6, 4, 3, 2...), "subunidades_neto" = ese total (6, 4, 3, 2...), "precio_neto_subunidad" = Importe unitario (neto), y "precio_final" = importe_neto_linea / cantidad, verificando SIEMPRE que cantidad * precio_final ≈ Importe total. Si la línea está bajo 'ARTÍCULOS NO ENTREGADOS' con '0/8' e 'Importe total' = '0,00 €', pon "cantidad": 0.0, "importe_neto_linea": 0.0, "tachado": true y "motivo_tachado": "No entregado (0/8, ya 0.00 € en albarán)".
                        14. REGLA DE FECHA REAL Y CLIENTE (PROHIBIDO INVENTAR O CONFUNDIR CÓDIGOS): En MAKRO el código '16/785321' bajo 'Datos del cliente' es el CÓDIGO DE CLIENTE, JAMÁS una fecha. Busca la fecha real en 'Fecha de entrega: DD/MM/AAAA' (o 'Fecha de pedido' si no hay entrega) mirando TODAS las páginas adjuntas (la página 1 suele traer la fecha aunque se haya puesto detrás). Si el documento NO trae fecha legible en ninguna hoja, devuelve "fecha_albaran": "" (NUNCA pongas la fecha de hoy). NUNCA pongas 'BLITZ FOOD', 'BLITZ BURGER' ni el nombre del destinatario como 'proveedor'.
                        15. REGLA DE LÍNEAS TACHADAS O MODIFICADAS A MANO (CRÍTICO PARA CONCILIAR FACTURAS): Si ves una línea de artículo TACHADA a bolígrafo/lápiz o con anotación manual de incidencia/no entrega (como 'E.P', 'NO', 'FALTA', cantidad corregida a mano o tachada), EXTRÁELA igualmente en 'articulos' poniendo OBLIGATORIAMENTE "tachado": true y "motivo_tachado": "<descripción corta, ej. 'Línea tachada a bolígrafo (E.P)'>". Si el artículo está normal y sin tachaduras pon "tachado": false y "motivo_tachado": "".
                        16. REGLA ESPECIAL COCA-COLA EUROPACIFIC PARTNERS (SUBUNIDADES/NETO — PROHIBIDO USAR EL PRECIO BRUTO DE ARRIBA): En los albaranes de COCA-COLA, el 'PRECIO' e 'IMPORTE' de la primera fila de cada artículo son BRUTOS sin descuentos (ej. 18.24 / 145.92, ¡JAMÁS usarlos!). Cada artículo incluye debajo 'Dto. Base', 'Punto Verde' y una última línea llamada 'SUBUNIDADES/NETO' con 3 números: subunidades servidas, precio neto unitario tras descuentos, e importe neto total de la línea (ej.: 'SUBUNIDADES/NETO   192   0,348   66,81'). Extrae SIEMPRE: "cantidad" = las cajas/bultos de la primera fila (ej. 8.0), "unidad": "CAJA", "subunidades_neto": 192, "precio_neto_subunidad": 0.348, "importe_neto_linea": 66.81, y "precio_final" = importe_neto_linea / cantidad (precio NETO de 1 caja con descuento y Punto Verde incluidos, ej. 66.81 / 8 = 8.3513). Para otros proveedores que no tengan fila SUBUNIDADES/NETO, pon 0 en esos 3 campos opcionales.
                        17. REGLA ESPECIAL LUCAS CABALLERO SL (CAJAS vs UNIDADES/KGRS y NETO): Estos albaranes tienen columnas 'CAJAS | UNIDADES | KGRS | PRECIO | %DTO | NETO | IMPORTE'. Si la columna 'KGRS' tiene peso (> 0, ej. '20,000'), extrae "cantidad" = KGRS (20.0) y "unidad": "KG". Si 'KGRS' está vacía, extrae SIEMPRE la columna 'UNIDADES' (ej. '12,00' o '6,00', NUNCA el número de 'CAJAS') con "unidad": "UNIDADES" (o "BOTE"/"BOTELLA"/"BANDEJAS", nunca "CAJA"). En ambos casos usa SIEMPRE la columna 'NETO' como "precio_final" (comprobando que cantidad * precio_final ≈ IMPORTE, ej. 12.0 * 3.88 = 46.56 €). Ignora líneas informativas 'GENERICO' con importe 0.00 €.
                        18. REGLA ESPECIAL JOAQUÍN AYORA / JASA (CANTIDAD '0 - 5', U.MED. 'CAJA' vs 'CAJA-U', U/UD.MED., P.V.P e IMPORTE): En estos albaranes, 'P.V.P' es el precio de 1 subunidad suelta (ej. 8.85 € por bote de Cheddar o 4.75 € por bote de Smokey) e 'IMPORTE' es el total neto de la línea. Rellena SIEMPRE "importe_neto_linea" = columna IMPORTE, "subunidades_neto" = columna U/UD.MED. (ej. 3, 6, 10, 2) y "precio_neto_subunidad" = columna P.V.P. Si U.MED. es 'CAJA' y CANTIDAD es entero (ej. 1), pon OBLIGATORIAMENTE "cantidad": 1.0, "unidad": "CAJA" y "precio_final" = IMPORTE / CANTIDAD (ej. 26.55 € para 1 caja de 3 botes de Cheddar, 41.43 € para Salchicha, 35.60 € para Pollo). Si U.MED. es 'CAJA-U' o CANTIDAD tiene guion (ej. '0 - 5' con U/UD.MED. 6.00 e IMPORTE 23.75 €), son botes/unidades sueltas: calcula total = cajas * U/UD.MED. + sueltas (ej. 5.0), pon "cantidad": 5.0, "unidad": "BOTE" (NUNCA "CAJA" ni "CAJA-U") y "precio_final" = P.V.P (4.75 €).
                        19. REGLA ESPECIAL MORALES (CARGO POR GESTIÓN DISTRIBUCIÓN Y LOGÍSTICA — CÓDIGO 110191000, IVA 21%): En los albaranes de MORALES, cuando no se alcanza pedido mínimo suele aparecer una línea (normalmente TACHADA a bolígrafo) con código '110191000', unidad 'UND', IVA '21%' e importe ~'4.13 €' cuyo texto real es 'CARGO POR GESTION DISTRIBUCION Y LOGISTICA'. Lee SIEMPRE el texto impreso real (bajo el trazo del bolígrafo) y devuelve "nombre": "CARGO POR GESTION DISTRIBUCION Y LOGISTICA", "unidad": "UND", "tachado": true y "motivo_tachado": "Cargo por gestión Morales (no aplicable / tachado)". JAMÁS lo sustituyas por 'BACON AHUMADO LONCHAS' ni por ningún otro alimento (el Bacon lleva código 056826100, precio 4.50 € e IVA 10%, nunca 110191000 ni 4.13 € ni IVA 21%).
                        
                        Devuelve ÚNICAMENTE un bloque JSON. Prohibido texto explicativo. Formato:
                        {
                            "proveedor": "Nombre del proveedor",
                            "cif_proveedor": "CIF/NIF del proveedor emisor (NUNCA B75760785 que es Blitz Food) o cadena vacía",
                            "numero_albaran": "Número COMPLETO del albarán o factura incluyendo serie/prefijo sin omitir dígitos ni prefijos (ej. '1 007755', 'A26/52234', 'ALV261201676') o cadena vacía si no aparece",
                            "numero_secundario": "Si el documento indica otro nº vinculado (ej. Factura '1 007755' con 'Albarán: 1-005699'), pon aquí ese segundo nº; si no hay otro, cadena vacía",
                            "fecha_albaran": "Fecha que figura en el albarán en formato DD/MM/AAAA o cadena vacía",
                            "pagina_actual": 1,
                            "total_paginas": 1,
                            "paginas_coinciden": true,
                            "motivo_desajuste": "",
                            "base_imponible_documento": 0.0,
                            "articulos": [
                                {"nombre": "Producto Ejemplo", "cantidad": 1.0, "unidad": "CAJA", "precio_final": 4.75, "subunidades_neto": 0, "precio_neto_subunidad": 0.0, "importe_neto_linea": 0.0, "tachado": false, "motivo_tachado": ""}
                            ]
                        }
                        """
                        
                        contents_ia = [prompt_estricto, img]
                        ruta_segunda_pag = st.session_state.get("archivo_segunda_pagina", "")
                        if ruta_segunda_pag and os.path.isfile(ruta_segunda_pag):
                            img2 = _preparar_contenido_ia(ruta_segunda_pag, mejorar_nitidez=chk_nitidez)
                            contents_ia.append(img2)
                        rutas_extra_ia = [r for r in st.session_state.get("archivos_paginas_extra", []) if r and os.path.isfile(r) and r != ruta_segunda_pag]
                        for r_ex_ia in rutas_extra_ia:
                            contents_ia.append(_preparar_contenido_ia(r_ex_ia, mejorar_nitidez=chk_nitidez))
                        
                        import time
                        # Cadena de modelos reales activos (Gemini 3.x con fallback de alta disponibilidad)
                        if chk_nitidez:
                            modelos_a_probar = [
                                'gemini-3.8-flash', 'gemini-3.7-flash', 'gemini-3.6-flash',
                                'gemini-3-flash-preview', 'gemini-3.5-flash',
                                'gemini-3.1-flash-lite', 'gemini-3.5-flash-lite', 'gemini-flash-latest'
                            ]
                        else:
                            modelos_a_probar = [
                                'gemini-3.5-flash-lite', 'gemini-3.1-flash-lite', 'gemini-3-flash-preview',
                                'gemini-3.8-flash', 'gemini-3.7-flash', 'gemini-3.6-flash',
                                'gemini-3.5-flash', 'gemini-flash-latest'
                            ]
                        respuesta = None
                        ultimo_error = None
                        
                        for mod in modelos_a_probar:
                            for intento in range(2):
                                try:
                                    respuesta = cliente_ia_activo.models.generate_content(
                                        model=mod,
                                        contents=contents_ia
                                    )
                                    if respuesta and respuesta.text:
                                        break
                                except Exception as api_error:
                                    ultimo_error = api_error
                                    err_msg = str(api_error).lower()
                                    if any(s in err_msg for s in ['404', 'not_found']):
                                        break
                                    # Si la cuota diaria está agotada (429/quota), saltar de inmediato al siguiente modelo
                                    if any(s in err_msg for s in ['429', 'resourceexhausted', 'quota']):
                                        break
                                    # Si es pico de saturación temporal (503/demand), esperar y reintentar
                                    if any(s in err_msg for s in ['503', 'unavailable', 'demand']) and intento == 0:
                                        time.sleep(1.5)
                                        continue
                                    break
                            if respuesta and respuesta.text:
                                break
                                
                        if not respuesta or not respuesta.text:
                            if ultimo_error:
                                raise ultimo_error
                            raise ValueError("Respuesta vacía de la IA.")
                            
                        match = re.search(r'\{.*\}', respuesta.text, re.DOTALL)
                        if not match:
                            raise ValueError(f"No se encontró un JSON válido. Respuesta cruda: {respuesta.text}")
                            
                        datos_ia = json.loads(match.group(0))
                        prov_crudo = datos_ia.get("proveedor", "Desconocido")
                        cif_crudo = str(datos_ia.get("cif_proveedor", "") or "").strip()
                        prov_canonico = normalizar_proveedor(prov_crudo, cif_crudo=cif_crudo)
                        st.session_state.proveedor_ia = prov_canonico
                        st.session_state.num_albaran_ia = str(datos_ia.get("numero_albaran", "") or "").strip()
                        st.session_state.num_secundario_ia = str(datos_ia.get("numero_secundario", "") or "").strip()
                        st.session_state.fecha_albaran_ia = str(datos_ia.get("fecha_albaran", "") or "").strip()
                        
                        # Manejo inteligente de páginas (1/2, 2/2, etc.)
                        try:
                            p_act = int(datos_ia.get("pagina_actual", 1) or 1)
                        except Exception:
                            p_act = 1
                        try:
                            p_tot = int(datos_ia.get("total_paginas", 1) or 1)
                        except Exception:
                            p_tot = 1
                            
                        if ruta_segunda_pag and os.path.isfile(ruta_segunda_pag):
                            if datos_ia.get("paginas_coinciden") is False:
                                motivo_des = str(datos_ia.get("motivo_desajuste") or "Las hojas adjuntas pertenecen a proveedores o albaranes distintos.")
                                st.session_state.desajuste_paginas_msg = motivo_des
                                st.session_state.archivo_segunda_pagina = ""
                                st.session_state.archivos_paginas_extra = []
                                st.session_state[f"desmarcar_multi_{archivo_actual}"] = True
                            else:
                                st.session_state.desajuste_paginas_msg = ""
                                p_act = 1
                                p_tot = max(p_tot, 2 + len(rutas_extra_ia))
                        else:
                            st.session_state.desajuste_paginas_msg = ""
                            
                        st.session_state.pagina_actual_ia = p_act
                        st.session_state.total_paginas_ia = p_tot
                        try:
                            st.session_state.base_imponible_doc_ia = float(datos_ia.get("base_imponible_documento", 0.0) or 0.0)
                        except Exception:
                            st.session_state.base_imponible_doc_ia = 0.0
                        
                        # CÁLCULO INTELIGENTE DE PROMOCIONES CIELO DE BOCA (OK)
                        articulos_crudos = datos_ia.get("articulos", [])
                        prov_nombre = str(prov_canonico).upper()
                        articulos_procesados = procesar_articulos_albaran_ia(articulos_crudos, prov_nombre)
                        st.session_state.articulos_ia = articulos_procesados
                        st.session_state.ia_procesada = True
                        
                    except Exception as e:
                        err_str = str(e)
                        if any(s in err_str.lower() for s in ['503', 'unavailable', 'demand', 'high demand']):
                            st.error("⚠️ **Los servidores de Google Gemini están experimentando un pico temporal de saturación (Error 503).**")
                            st.info("💡 Este aviso es momentáneo debido a sobrecarga en los servidores mundiales de Google. Simplemente espera 5-10 segundos y vuelve a pulsar **🧠 Procesar con Inteligencia Artificial**.")
                        elif any(s in err_str.lower() for s in ['401', 'unauthenticated', 'access_token_type_unsupported', 'api key not valid']):
                            st.error("🛑 **DIAGNÓSTICO DE ERROR: 401 UNAUTHENTICATED (Clave rechazada por Google).**")
                            st.warning("Google ha rechazado la clave configurada (`ACCESS_TOKEN_TYPE_UNSUPPORTED`). La clave debe ser una API Key oficial de **Google AI Studio** que empiece por **`AIzaSy...`**.")
                            st.info("👉 Puedes generar tu clave gratuita en 15 segundos en: [aistudio.google.com/app/apikey](https://aistudio.google.com/app/apikey)")
                        else:
                            st.error(f"🛑 DIAGNÓSTICO DE ERROR: {err_str}")
                        st.session_state.ia_procesada = False

            # ==========================================
            # 4. RED DE SEGURIDAD (HUMAN-IN-THE-LOOP)
            # ==========================================
            if st.session_state.ia_procesada:
                st.divider()
                
                # Cabecera con metadatos del albarán (Nº de Albarán, Fecha y Páginas)
                col_enc1, col_enc2, col_enc3 = st.columns([1.2, 1, 1])
                with col_enc1:
                    num_alb_val = st.text_input(
                        "📄 Nº de Albarán / Documento:", 
                        value=st.session_state.get("num_albaran_ia", ""), 
                        key=f"input_num_alb_{archivo_actual}",
                        placeholder="Ej: 48291 o A-2026/894"
                    )
                    st.session_state.num_albaran_ia = num_alb_val.strip()
                with col_enc2:
                    fec_alb_val = st.text_input(
                        "📅 Fecha del Documento:", 
                        value=st.session_state.get("fecha_albaran_ia", ""), 
                        placeholder="DD/MM/AAAA",
                        key=f"input_fec_alb_{archivo_actual}"
                    )
                    import modulo_consumos as _mc_val
                    _f_parsed = _mc_val._parsear_fecha_o_none(fec_alb_val.strip())
                    if _f_parsed is not None:
                        st.session_state.fecha_albaran_ia = _f_parsed.strftime("%d/%m/%Y")
                        _dias_diff = (datetime.date.today() - _f_parsed).days
                        if _dias_diff > 45 or _dias_diff < -15:
                            _chk_fec_ant = st.checkbox(
                                f"Confirmar fecha lejana ({st.session_state.fecha_albaran_ia})",
                                value=False,
                                key=f"chk_fec_ant_{archivo_actual}_{st.session_state.fecha_albaran_ia}"
                            )
                            if not _chk_fec_ant:
                                st.session_state["fecha_albaran_valida"] = False
                                st.error(f"🚨 Fecha sospechosa leída por IA (`{st.session_state.fecha_albaran_ia}`, dif {_dias_diff} días respecto a hoy). Revisa si es un error de lectura (ej. `01/12` leído como `01/02`) o marca la casilla para confirmarla.")
                            else:
                                st.session_state["fecha_albaran_valida"] = True
                        else:
                            st.session_state["fecha_albaran_valida"] = True
                    else:
                        st.session_state.fecha_albaran_ia = fec_alb_val.strip()
                        st.session_state["fecha_albaran_valida"] = False
                        st.error("⚠️ Falta la Fecha del Documento o no es válida. Escríbela en formato DD/MM/AAAA para asignar bien la semana.")
                with col_enc3:
                    pag_act_val = st.session_state.get("pagina_actual_ia", 1)
                    pag_tot_val = st.session_state.get("total_paginas_ia", 1)
                    if st.session_state.get("archivo_segunda_pagina"):
                        pag_display = "Págs 1 y 2 (Completo)"
                    else:
                        pag_display = f"Página {pag_act_val} de {pag_tot_val} ({pag_act_val}/{pag_tot_val})"
                    st.text_input(
                        "📑 Páginas Reconocidas:", 
                        value=pag_display, 
                        disabled=True, 
                        key=f"input_pag_val_{archivo_actual}",
                        help="Numeración detectada arriba a la derecha (ej. 1/2, 2/2)."
                    )

                # Alertas visuales para albaranes multipágina
                if st.session_state.get("desajuste_paginas_msg"):
                    st.error(
                        f"🚨 **ATENCIÓN — PÁGINAS DE ALBARANES DISTINTOS:**\n\n"
                        f"{st.session_state.desajuste_paginas_msg}\n\n"
                        f"Se ha desvinculado automáticamente la segunda foto para no mezclar proveedores ni sacarla de la cola. Estás viendo únicamente los productos de la hoja 1."
                    )
                if st.session_state.get("archivo_segunda_pagina"):
                    n_pags_tot = 2 + len(st.session_state.get("archivos_paginas_extra", []))
                    st.success(f"📑 **Albarán Completo ({n_pags_tot} Páginas Procesadas Juntas):** Se han extraído e integrado los artículos de las {n_pags_tot} hojas de {st.session_state.proveedor_ia}.")
                elif pag_tot_val > 1:
                    if pag_act_val == 1:
                        st.info(f"📑 **Albarán Multipágina Detectado (Página 1/{pag_tot_val}):** En la parte superior derecha figura **1/{pag_tot_val}**.")
                    elif pag_act_val > 1:
                        st.info(f"📑 **Albarán Multipágina Detectado (Página {pag_act_val}/{pag_tot_val}):** En la parte superior derecha figura **{pag_act_val}/{pag_tot_val}**.")
                    if otros_archivos:
                        c_unir1, c_unir2 = st.columns([2, 1])
                        sel_vecina = c_unir1.selectbox(
                            "🔗 Unir con el escaneo consecutivo más cercano (página 2):",
                            otros_archivos,
                            index=0,
                            format_func=lambda f_op: etiquetas_vecinos.get(f_op, f_op),
                            key=f"sel_vecina_post_{archivo_actual}"
                        )
                        sel_vecinas_extra = []
                        if pag_tot_val > 2:
                            opciones_post_extra = [f for f in otros_archivos if f != sel_vecina]
                            if opciones_post_extra:
                                sel_vecinas_extra = c_unir1.multiselect(
                                    f"📚 Añade las páginas restantes (3/{pag_tot_val}...):",
                                    opciones_post_extra,
                                    default=opciones_post_extra[:max(0, pag_tot_val - 2)],
                                    format_func=lambda f_op: etiquetas_vecinos.get(f_op, f_op),
                                    key=f"sel_vecinas_extra_post_{archivo_actual}"
                                )
                        if c_unir2.button("🔗 Unir y Procesar Juntas", key=f"btn_unir_post_{archivo_actual}", use_container_width=True):
                            st.session_state[f"activar_multi_{archivo_actual}"] = sel_vecina
                            st.session_state[f"activar_multi_extra_{archivo_actual}"] = sel_vecinas_extra
                            st.session_state.archivo_segunda_pagina = os.path.join(carpeta_origen, sel_vecina)
                            st.session_state.archivos_paginas_extra = [os.path.join(carpeta_origen, f_ex) for f_ex in sel_vecinas_extra]
                            st.session_state.auto_procesar_multi = True
                            st.rerun()

                st.subheader(f"🏢 Proveedor: **{st.session_state.proveedor_ia}** ➔ 📍 Destino: **{st.session_state.centro_destino}**")

                # Sincronizar correcciones manuales de líneas antes de calcular totales y mapear
                for idx_sync, art_sync in enumerate(st.session_state.articulos_ia):
                    k_c = f"ed_cant_{archivo_actual}_{idx_sync}"
                    k_u = f"ed_ud_{archivo_actual}_{idx_sync}"
                    k_p = f"ed_prec_{archivo_actual}_{idx_sync}"
                    k_ign = f"chk_ign_{archivo_actual}_{idx_sync}"
                    if k_c in st.session_state:
                        art_sync["cantidad"] = st.session_state[k_c]
                    if k_u in st.session_state and str(st.session_state[k_u]).strip():
                        art_sync["unidad"] = str(st.session_state[k_u]).strip().upper()
                    if k_p in st.session_state:
                        art_sync["precio_final"] = st.session_state[k_p]
                    if k_ign in st.session_state:
                        art_sync["ignorado"] = bool(st.session_state[k_ign])

                # Calcular Base Imponible estimada para comprobación de duplicados y mostrar modificaciones
                total_bi_preview = 0.0
                arts_excluidos_prev = []
                arts_no_facturados_orig = []
                for art in st.session_state.articulos_ia:
                    sub_a = calcular_subtotal_linea_albaran(art)
                    if not art.get("ignorado", False):
                        total_bi_preview += sub_a
                    elif art.get("no_facturado_origen", False) or sub_a <= 0.0:
                        arts_no_facturados_orig.append((str(art.get("nombre", "")), str(art.get("motivo_tachado") or "No entregado (0,00 € en albarán)")))
                    else:
                        arts_excluidos_prev.append((str(art.get("nombre", "")), sub_a, str(art.get("motivo_tachado") or "Excluido manualmente")))
                total_bi_preview = round(total_bi_preview, 2)

                if arts_no_facturados_orig:
                    res_nf = ", ".join(f"{nom} (0.00 € en albarán)" for nom, _ in arts_no_facturados_orig)
                    st.info(
                        f"📌 **Artículos no entregados anotados a 0.00 € en el albarán (ya NO sumados en el total de origen):** **{res_nf}**.\n\n"
                        f"• Total albarán a contabilizar: **{total_bi_preview:.2f} €** (no suman stock ni importe)."
                    )

                if arts_excluidos_prev:
                    res_excl = ", ".join(f"{nom} (-{sub:.2f} €)" for nom, sub, _ in arts_excluidos_prev)
                    st.warning(
                        f"✏️ **MODIFICACIÓN DETECTADA EN EL ALBARÁN — CONFIRMA SI ES CORRECTA:**\n\n"
                        f"Artículos excluidos de stock y total: **{res_excl}**.\n\n"
                        f"• Total albarán ajustado a contabilizar: **{total_bi_preview:.2f} €**.\n"
                        f"• Quedará anotado automáticamente en compras para comprobar que en la **factura/relación mensual** venga descontado (abono/no facturado). Si realmente sí llegó algún artículo, desmarca su casilla debajo."
                    )

                _base_doc_ia = float(st.session_state.get("base_imponible_doc_ia", 0.0) or 0.0)
                if _base_doc_ia > 0.0:
                    _base_esperada = round(_base_doc_ia - sum(s for _, s, _ in arts_excluidos_prev), 2)
                    _diff_bi = round(total_bi_preview - _base_esperada, 2)
                    if abs(_diff_bi) <= 0.25:
                        st.caption(f"💶 Total líneas calculado: **{total_bi_preview:.2f} €** · Base imponible impresa en el documento: **{_base_doc_ia:.2f} €** ✅ Cuadra")
                    else:
                        st.warning(
                            f"⚠️ **POSIBLE DESCUADRE VS TOTAL DEL DOCUMENTO:** Las líneas suman **{total_bi_preview:.2f} €**, "
                            f"pero en el albarán figura Base Imponible **{_base_esperada:.2f} €** (diferencia **{_diff_bi:+.2f} €**). "
                            f"Revisa si alguna línea tiene formato múltiple (ej. `2 FRASCO`, `3 FRASCO`, `2 BOLSA`) o cantidad errónea."
                        )

                # 🛡️ COMPROBACIÓN INTELIGENTE DE DUPLICADOS (5 NIVELES CON DATOS FRESCOS)
                try:
                    from sync_repo import descargar_csvs_maestros
                    descargar_csvs_maestros(["Registro_Albaranes_Compras.csv", "Historico_Precios.csv", "auditoria_completa_albaranes.json"], ttl_segundos=10)
                except Exception:
                    pass
                es_dup, motivo_dup, tipo_dup = verificar_albaran_duplicado(
                    ruta_origen=ruta_origen,
                    proveedor=st.session_state.proveedor_ia,
                    num_albaran=st.session_state.get("num_albaran_ia", ""),
                    centro=st.session_state.centro_destino,
                    total_bi=total_bi_preview,
                    fecha_doc=st.session_state.get("fecha_albaran_ia", ""),
                    pagina_actual=st.session_state.get("pagina_actual_ia", 1),
                    total_paginas=st.session_state.get("total_paginas_ia", 1),
                    articulos=st.session_state.articulos_ia,
                    numeros_extra=[st.session_state.get("num_secundario_ia", "")]
                )

                if es_dup:
                    st.error(f"🚨 **ALERTA DE ALBARÁN DUPLICADO:**\n\n{motivo_dup}")
                    st.warning("⚠️ **Atención:** Para evitar duplicar stock e importe de compras, utiliza el botón de descartar al final.")
                elif tipo_dup == "POSIBLE_DUPLICADO_AVISO" and motivo_dup:
                    st.warning(f"👀 **POSIBLE COINCIDENCIA (NÚMERO DE ALBARÁN DISTINTO):**\n\n{motivo_dup}")
                elif not st.session_state.get("num_albaran_ia"):
                    st.warning("⚠️ **Aviso de Seguridad:** No se ha indicado el Nº de Albarán. Es muy recomendable escribirlo arriba para que el sistema pueda detectar si este documento se vuelve a escanear en el futuro.")
                

                diccionario_eq, indice_norm = cargar_equivalencias()
                formatos_unidades = ["KG", "BANDEJAS", "BOLSAS", "BOTELLAS", "ESTUCHE", "BOTE", "GARRAFA", "ROLLOS", "UNIDADES", "CAJAS"]
                
                for i, articulo in enumerate(st.session_state.articulos_ia):
                    prod = str(articulo.get("nombre", ""))
                    cant = str(articulo.get("cantidad", "0"))
                    ud_leida = str(articulo.get("unidad", "KG")).upper()
                    precio_detectado = float(articulo.get("precio_final", 0.0))
                    
                    prov_key = st.session_state.proveedor_ia.strip().lower()
                    prod_key = prod.strip().lower()
                    
                    _info_sub = ""
                    if float(articulo.get("precio_neto_subunidad", 0) or 0) > 0:
                        _sub_ud_txt = f"{int(round(float(articulo['subunidades_neto'])))}" if float(articulo.get("subunidades_neto", 0) or 0) > 0 else ""
                        _info_sub = f" *(Neto ud: **{_fmt_precio_unit(articulo['precio_neto_subunidad'])} €**" + (f" · {_sub_ud_txt} uds" if _sub_ud_txt else "") + ")*"
                    st.write(f"📦 **Extraído:** {cant} *{prod}* - Precio leído: **{precio_detectado:.2f} €**{_info_sub}" + (" *(🚫 EXCLUIDO POR TACHADO)*" if articulo.get("ignorado") else ""))
                    _sub_linea = calcular_subtotal_linea_albaran(articulo)
                    _es_tach = bool(articulo.get("tachado", False))
                    if _es_tach:
                        _mot_t = str(articulo.get("motivo_tachado") or "Línea tachada/modificada")
                        if articulo.get("no_facturado_origen", False) or _sub_linea <= 0.0:
                            st.info(f"📌 **No entregado en el documento ({_mot_t}):** **{prod}** figura a **0.00 €** en el albarán.")
                            _val_ign = st.checkbox(
                                f"🚫 No entregado (0.00 € en albarán — no sumar stock ni importe)",
                                value=bool(articulo.get("ignorado", True)),
                                key=f"chk_ign_{archivo_actual}_{i}"
                            )
                        else:
                            st.warning(f"✂️ **Tachado/Modificación detectada ({_mot_t}):** ¿Confirmas excluir **{prod}** (`-{_sub_linea:.2f} €`) del albarán?")
                            _val_ign = st.checkbox(
                                f"🚫 Sí, excluir del total y del stock ({_sub_linea:.2f} €) y anotar para revisar en factura",
                                value=bool(articulo.get("ignorado", True)),
                                key=f"chk_ign_{archivo_actual}_{i}"
                            )
                        articulo["ignorado"] = _val_ign
                    with st.expander("✏️ Corregir cantidad o precio manualmente (si algún dígito salió borroso)", expanded=False):
                        c_ed1, c_ed2, c_ed3 = st.columns([1, 1, 1])
                        try: c_init = float(articulo.get("cantidad", 0.0) or 0.0)
                        except: c_init = 0.0
                        try: p_init = float(articulo.get("precio_final", 0.0) or 0.0)
                        except: p_init = 0.0
                        c_ed1.number_input("Cantidad:", min_value=0.0, value=c_init, step=0.1, format="%.2f", key=f"ed_cant_{archivo_actual}_{i}")
                        c_ed2.text_input("Unidad albarán:", value=ud_leida, key=f"ed_ud_{archivo_actual}_{i}")
                        key_ed_prec = f"ed_prec_{archivo_actual}_{i}"
                        prec_pend = st.session_state.pop(f"set_prec_{archivo_actual}_{i}", None)
                        if prec_pend is not None:
                            st.session_state[key_ed_prec] = float(prec_pend)
                        c_ed3.number_input("Precio neto (€):", min_value=0.0, value=p_init, step=0.01, format="%.2f", key=key_ed_prec)
                        if not _es_tach:
                            _val_ign_m = st.checkbox(
                                f"🚫 Artículo no recibido / tachado — excluir del stock y del total (-{_sub_linea:.2f} €)",
                                value=bool(articulo.get("ignorado", False)),
                                key=f"chk_ign_{archivo_actual}_{i}"
                            )
                            articulo["ignorado"] = _val_ign_m
                    if articulo.get("ignorado", False):
                        st.info(f"⏭️ **{prod}** excluido: no sumará stock ni importe (`-{_sub_linea:.2f} €`), pero quedará registrado para verificar abono en la factura mensual.")
                        continue
                    
                    if ("AYORA" in prov_key or "JASA" in prov_key) and ud_leida in ("CAJA", "CAJAS") and not articulo.get("_jasa_suelto") and float(articulo.get("importe_neto_linea", 0) or 0) <= 0 and precio_detectado > 0:
                        _eq_j, _ok_j = buscar_equivalencia(diccionario_eq, indice_norm, prov_key, prod_key, ud_leida="CAJA", precio_detectado=None)
                        if _ok_j:
                            _vj = _eq_j.get("variantes", [_eq_j])
                            _vc = next((v for v in _vj if str(v.get("unidad_compra", "")).strip().upper() in ("CAJA", "CAJAS") and float(v.get("factor", 1.0) or 1.0) > 1.0 and float(v.get("precio_actual", 0) or 0) > 0), None)
                            _vu = next((v for v in _vj if float(v.get("factor", 1.0) or 1.0) == 1.0 and float(v.get("precio_actual", 0) or 0) > 0), None)
                            if _vc and _vu:
                                _pu = float(_vu["precio_actual"])
                                _pc = float(_vc["precio_actual"])
                                _fc = float(_vc["factor"])
                                if _pc > _pu * 1.5 and abs(precio_detectado - _pu) <= max(0.25, _pu * 0.15):
                                    precio_detectado = round(precio_detectado * _fc, 4)

                    eq_info, encontrado = buscar_equivalencia(diccionario_eq, indice_norm, prov_key, prod_key, ud_leida, precio_detectado)
                    if encontrado:
                        try:
                            cant_float = float(cant) if float(cant) > 0 else 1.0
                            m_nombre = eq_info.get("producto_maestro", "").strip().upper()
                            ref_str = f"[{eq_info['referencia']}] " if eq_info.get('referencia') else ""
                            uinv = str(eq_info.get("unidad_inv", "KG")).strip().upper()
                            factor = float(eq_info.get("factor", 1.0)) if float(eq_info.get("factor", 1.0)) > 0 else 1.0
                            precio_guardado = float(eq_info.get("precio_actual", 0.0))
                            rendimiento = float(eq_info.get("rendimiento", 1.0) or 1.0)
                            urec = str(eq_info.get("unidad_receta", "")).strip().upper()
                            
                            # 1. IDENTIFICACIÓN Y VARIANTES DEL PRODUCTO
                            variantes = eq_info.get("variantes", [eq_info])
                            p_kilo_guardado = None
                            p_envase_guardado = None
                            factor_kg = None
                            
                            for v in variantes:
                                u_c = str(v.get("unidad_compra", "")).strip().upper()
                                f_v = float(v.get("factor", 1.0))
                                p_v = float(v.get("precio_actual", 0.0))
                                if u_c in ["KG", "KGS", "KILO", "KILOS"]:
                                    if f_v > 0 and f_v != 1.0:
                                        factor_kg = f_v
                                    if p_v > 0.0:
                                        p_kilo_guardado = p_v
                                elif float(v.get("factor", 1.0)) == 1.0 or u_c == uinv:
                                    if p_v > 0.0:
                                        p_envase_guardado = p_v
                                        
                            # 2. DETERMINAR SI ES PRODUCTO DE PESO/KILO (kilos_por_uinv)
                            # Las unidades discretas (botes, botellas, garrafas, tarrinas, bolsas, bandejas, etc.) se gestionan por unidades físicas exactas
                            UNIDADES_DISCRETAS_ESTRICTAS = ["BOTE", "BOTES", "BOTELLAS", "BOTELLA", "GARRAFA", "GARRAFAS", "ROLLOS", "ESTUCHE", "UNIDADES", "PACK", "CUBO", "TARRINA", "TARRINAS", "FRASCO", "FRASCOS", "BANDEJA", "BANDEJAS", "BRIK", "PAQUETES", "PQ"]
                            
                            kilos_por_uinv = None
                            if uinv in UNIDADES_DISCRETAS_ESTRICTAS:
                                es_producto_peso = False
                            elif uinv in ["KG", "KGS", "KILO", "KILOS"]:
                                kilos_por_uinv = 1.0
                                es_producto_peso = True
                            elif factor_kg is not None and factor_kg > 0:
                                kilos_por_uinv = round(1.0 / factor_kg, 4)
                                es_producto_peso = True
                            elif m_nombre in ["BONIATO", "PATATAS FRITAS"]:
                                kilos_por_uinv = 2.5
                                es_producto_peso = True
                            elif m_nombre in ["BACON DADOS", "CEBOLLA CRISPY"]:
                                kilos_por_uinv = 2.0
                                es_producto_peso = True
                            elif m_nombre in ["CARNE BURGUER 90 GRS", "CARNE BURGUER"]:
                                kilos_por_uinv = 9.54
                                es_producto_peso = True
                            elif m_nombre in ["NUGGETS POLLO", "NUGGETS"]:
                                kilos_por_uinv = 4.5
                                es_producto_peso = True
                            elif ud_leida in ["KG", "KGS", "KILO", "KILOS"] and uinv in ["CAJAS", "CAJA", "BOLSAS", "BOLSA"]:
                                if urec == "GRS" and rendimiento > 0:
                                    kilos_por_uinv = rendimiento / 1000.0
                                elif urec in ["KG", "KGS", "KILO", "KILOS"] and rendimiento > 0:
                                    kilos_por_uinv = rendimiento
                                es_producto_peso = (kilos_por_uinv is not None and kilos_por_uinv > 0)
                            else:
                                es_producto_peso = False
                                
                            if es_producto_peso and kilos_por_uinv and p_kilo_guardado and not p_envase_guardado:
                                p_envase_guardado = round(p_kilo_guardado * kilos_por_uinv, 2)
                            elif es_producto_peso and kilos_por_uinv and p_envase_guardado and not p_kilo_guardado:
                                p_kilo_guardado = round(p_envase_guardado / kilos_por_uinv, 2)
                            
                            # =========================================================================
                            # [BLOQUE PROTEGIDO]: CONVERSIÓN DE KILOS A CAJAS/BOLSAS Y PRECIOS HOMOGÉNEOS
                            # ESTA LÓGICA ESTÁ BLINDADA: NO MODIFICAR SIN PERMISO EXPLÍCITO DEL USUARIO
                            # =========================================================================
                            if es_producto_peso and kilos_por_uinv and kilos_por_uinv != 1.0:
                                # Comprobar matemáticamente si la línea viene facturada en KILOS o en CAJAS/BOLSAS
                                if p_kilo_guardado and p_envase_guardado and p_kilo_guardado > 0 and p_envase_guardado > 0 and p_envase_guardado != p_kilo_guardado:
                                    diff_kilo = abs(precio_detectado - p_kilo_guardado)
                                    diff_envase = abs(precio_detectado - p_envase_guardado)
                                    linea_en_kilos = (diff_kilo < diff_envase) or (ud_leida in ["KG", "KGS", "KILO", "KILOS"])
                                else:
                                    linea_en_kilos = (ud_leida in ["KG", "KGS", "KILO", "KILOS"]) or \
                                                     (p_kilo_guardado and abs(precio_detectado - p_kilo_guardado) <= 0.5) or \
                                                     (cant_float > (kilos_por_uinv * 2.0) and precio_detectado < (p_envase_guardado or 999.0) / 2.0)
                                                     
                                if linea_en_kilos:
                                    # FACTURADO POR KILO (ej. 58.8 KG a 11.50 €/kg -> 6 cajas a 109.71 €)
                                    precio_kilo_albaran = round(precio_detectado, 2)
                                    precio_unitario_real = round(precio_kilo_albaran * kilos_por_uinv, 2)
                                    val_calc = cant_float / kilos_por_uinv
                                else:
                                    # FACTURADO POR ENVASE/CAJA (ej. 6 CAJAS a 109.71 €/caja)
                                    if factor > 1.0 and ud_leida in ["CAJA", "CAJAS", "BULTO", "BULTOS"] and precio_detectado > ((p_envase_guardado or 0) * 1.5):
                                        precio_unitario_real = round(precio_detectado / factor, 2)
                                    else:
                                        precio_unitario_real = round(precio_detectado, 2)
                                    precio_kilo_albaran = round(precio_unitario_real / kilos_por_uinv, 2)
                                    val_calc = cant_float * factor
                                    
                                unidades_discretas = ["CAJAS", "BANDEJAS", "BOLSAS", "BOTELLAS", "ESTUCHE", "BOTE", "GARRAFA", "ROLLOS", "UNIDADES"]
                                if uinv in unidades_discretas:
                                    val_calc = int(round(val_calc))
                                else:
                                    val_calc = round(val_calc, 2)
                                    
                                precio_kilo_dict = p_kilo_guardado if p_kilo_guardado is not None else 0.0
                                precio_envase_dict = p_envase_guardado if p_envase_guardado is not None else precio_guardado
                                
                                articulo["val_calc_final"] = val_calc
                                articulo["precio_unitario_final"] = precio_unitario_real
                                
                                st.success(f"✅ Mapeado a **{ref_str}{eq_info['producto_maestro']}** ({val_calc} {eq_info['unidad_inv']}) • Precio: **{precio_kilo_albaran:.2f} €/KG** ({precio_unitario_real:.2f} €/{eq_info['unidad_inv']})")
                                
                                # Comparar SIEMPRE por PRECIO KILO
                                if precio_kilo_albaran > 0.0 and precio_kilo_dict > 0.0 and abs(precio_kilo_albaran - precio_kilo_dict) > 0.02:
                                    st.warning(
                                        f"⚠️ **PRECIO DISTINTO AL DEL DICCIONARIO**\n\n"
                                        f"• **Precio en Diccionario:** {precio_kilo_dict:.2f} €/KG ({precio_envase_dict:.2f} €/{eq_info['unidad_inv']})\n\n"
                                        f"• **Precio en este Albarán:** {precio_kilo_albaran:.2f} €/KG ({precio_unitario_real:.2f} €/{eq_info['unidad_inv']})"
                                    )
                                    col_p1, col_p2 = st.columns([1, 1])
                                    if col_p1.button(f"🔄 Actualizar Diccionario ({precio_kilo_albaran:.2f} €/KG • {precio_unitario_real:.2f} €/{eq_info['unidad_inv']})", key=f"btn_act_p_{i}"):
                                        actualizar_precio_en_csv(
                                            st.session_state.proveedor_ia, 
                                            eq_info.get("sinonimo_orig", prod), 
                                            precio_unitario_real, 
                                            referencia=eq_info.get("referencia", ""),
                                            precio_kilo=precio_kilo_albaran
                                        )
                                        st.success(f"✅ Precio del diccionario actualizado a {precio_kilo_albaran:.2f} €/KG ({precio_unitario_real:.2f} €/{eq_info['unidad_inv']}).")
                                        import time; time.sleep(0.6)
                                        st.rerun()
                                    if col_p2.button(f"❌ Ignorar (Compra puntual / Mantener {precio_kilo_dict:.2f} €/KG)", key=f"btn_ign_p_{i}"):
                                        st.info("ℹ️ Precio del diccionario mantenido sin cambios.")
                                elif precio_kilo_dict == 0.0 and precio_kilo_albaran > 0.0:
                                    actualizar_precio_en_csv(
                                        st.session_state.proveedor_ia, 
                                        eq_info.get("sinonimo_orig", prod), 
                                        precio_unitario_real, 
                                        referencia=eq_info.get("referencia", ""),
                                        precio_kilo=precio_kilo_albaran
                                    )
                                    st.info(f"💾 Precio inicial de {precio_kilo_albaran:.2f} €/KG ({precio_unitario_real:.2f} €/{eq_info['unidad_inv']}) guardado.")
                            else:
                                # PRODUCTOS DISCRETOS O NO PESADOS (LITROS, ROLLOS, BANDEJAS, UNIDADES, ETC.)
                                if uinv in ["KG", "L", "LITROS", "LITRO"]:
                                    es_directa = (uinv == "KG" and ud_leida in ["KG", "KGS", "KILO", "KILOS"]) or \
                                                 (uinv in ["L", "LITROS", "LITRO"] and ud_leida in ["L", "LTS", "LITRO", "LITROS"])
                                    val_calc = round(cant_float if es_directa else cant_float * factor, 2)
                                else:
                                    _ya_en_subuds = (
                                        factor > 1.0
                                        and ud_leida in ["BOTELLA", "BOTELLAS", "BOTE", "BOTES", "FRASCO", "FRASCOS", "BOLSA", "BOLSAS", "PAQUETE", "PAQUETES", "RETRACTIL", "RETRACTILES", "UNIDAD", "UNIDADES", "UD", "UDS"]
                                        and float(articulo.get("subunidades_neto", 0) or 0) > 0
                                        and abs(cant_float - float(articulo.get("subunidades_neto", 0) or 0)) < 0.01
                                    )
                                    val_calc = cant_float if _ya_en_subuds else (cant_float * factor)
                                    unidades_discretas = ["CAJAS", "BANDEJAS", "BOLSAS", "BOTELLAS", "ESTUCHE", "BOTE", "GARRAFA", "ROLLOS", "UNIDADES", "TARRINA", "TARRINAS", "FRASCO", "FRASCOS", "CUBO", "BRIK", "PAQUETES", "PQ", "RETRACTIL", "RETRACTILES"]
                                    if uinv in unidades_discretas:
                                        val_calc = int(round(val_calc))
                                    else:
                                        val_calc = round(val_calc, 2)
                                if factor > 1.0:
                                    cand_directo = precio_detectado
                                    cand_envase = precio_detectado / factor
                                    
                                    p_unit_dict = p_kilo_guardado or p_envase_guardado
                                    if not p_unit_dict and precio_guardado > 0.0:
                                        p_unit_dict = precio_guardado / factor if precio_guardado > (cand_directo / 2.0) else precio_guardado
                                    p_caja_dict = p_unit_dict * factor if p_unit_dict else precio_guardado
                                    
                                    diff_caja = abs(cand_directo - p_caja_dict) if p_caja_dict else 999999.0
                                    diff_unit = abs(cand_directo - p_unit_dict) if p_unit_dict else 999999.0
                                    
                                    if diff_caja < diff_unit or ud_leida in ["CAJA", "CAJAS", "BULTO", "BULTOS", "GARRAFA", "PACK", "ESTUCHE"]:
                                        _p_sub_art = float(articulo.get("precio_neto_subunidad", 0) or 0)
                                        if _p_sub_art > 0 and abs(cand_envase - _p_sub_art) <= 0.05:
                                            precio_unitario_real = round(_p_sub_art, 3)
                                        elif abs(cand_envase) < 5.0 and abs(round(cand_envase, 3) - round(cand_envase, 2)) >= 0.0005:
                                            precio_unitario_real = round(cand_envase, 3)
                                        else:
                                            precio_unitario_real = round(cand_envase, 2)
                                    else:
                                        if abs(cand_directo) < 5.0 and abs(round(cand_directo, 3) - round(cand_directo, 2)) >= 0.0005:
                                            precio_unitario_real = round(cand_directo, 3)
                                        else:
                                            precio_unitario_real = round(cand_directo, 2)
                                    _pg_comp = p_unit_dict if p_unit_dict else (precio_guardado / factor)
                                    precio_guardado_comparar = round(_pg_comp, 3) if abs(_pg_comp) < 5.0 else round(_pg_comp, 2)
                                else:
                                    if abs(precio_detectado) < 5.0 and abs(round(precio_detectado, 3) - round(precio_detectado, 2)) >= 0.0005:
                                        precio_unitario_real = round(precio_detectado, 3)
                                    else:
                                        precio_unitario_real = round(precio_detectado, 2)
                                    precio_guardado_comparar = precio_guardado
                                        
                                articulo["val_calc_final"] = val_calc
                                articulo["precio_unitario_final"] = precio_unitario_real
                                    
                                st.success(f"✅ Mapeado a **{ref_str}{eq_info['producto_maestro']}** ({val_calc} {eq_info['unidad_inv']}) • Precio: **{_fmt_precio_unit(precio_unitario_real)} €/{eq_info['unidad_inv']}**")
                                
                                if precio_unitario_real > 0.0 and abs(precio_unitario_real - precio_guardado_comparar) > 0.015:
                                    if precio_guardado_comparar > 0.0:
                                        if cant_float > 1.0 and precio_unitario_real > (precio_guardado_comparar * 1.5):
                                            p_div_cant = round(precio_unitario_real / cant_float, 2)
                                            if abs(p_div_cant - precio_guardado_comparar) <= max(0.15, precio_guardado_comparar * 0.30):
                                                p_linea_div = round(precio_detectado / cant_float, 2)
                                                st.error(
                                                    f"🚨 **POSIBLE TOTAL DE LÍNEA LEÍDO EN LUGAR DEL UNITARIO:** "
                                                    f"La IA ha leído **{precio_detectado:.2f} €** con cantidad **{cant_float:g}**. "
                                                    f"Si {precio_detectado:.2f} € es el total de las {cant_float:g} unidades, el precio unitario real es **{p_linea_div:.2f} €** (**{p_div_cant:.2f} €/{eq_info['unidad_inv']}**)."
                                                )
                                                if st.button(f"🔧 Corregir a precio unitario ({p_linea_div:.2f} € ➔ {p_div_cant:.2f} €/{eq_info['unidad_inv']})", key=f"btn_fix_tot_{archivo_actual}_{i}"):
                                                    st.session_state[f"set_prec_{archivo_actual}_{i}"] = p_linea_div
                                                    st.session_state.articulos_ia[i]["precio_final"] = p_linea_div
                                                    st.rerun()
                                        st.warning(
                                            f"⚠️ **PRECIO DISTINTO AL DEL DICCIONARIO**\n\n"
                                            f"• **Precio en Diccionario:** {_fmt_precio_unit(precio_guardado_comparar)} €/{eq_info['unidad_inv']}\n\n"
                                            f"• **Precio en este Albarán:** {_fmt_precio_unit(precio_unitario_real)} €/{eq_info['unidad_inv']}"
                                        )
                                        col_p1, col_p2 = st.columns([1, 1])
                                        if col_p1.button(f"🔄 Actualizar Diccionario ({_fmt_precio_unit(precio_unitario_real)} €)", key=f"btn_act_p_{i}"):
                                            actualizar_precio_en_csv(
                                                st.session_state.proveedor_ia, 
                                                eq_info.get("sinonimo_orig", prod), 
                                                precio_unitario_real, 
                                                referencia=eq_info.get("referencia", "")
                                            )
                                            st.success(f"✅ Precio del diccionario actualizado a {_fmt_precio_unit(precio_unitario_real)} €/{eq_info['unidad_inv']}.")
                                            import time; time.sleep(0.6)
                                            st.rerun()
                                        if col_p2.button(f"❌ Ignorar (Compra puntual / Mantener {_fmt_precio_unit(precio_guardado_comparar)} €)", key=f"btn_ign_p_{i}"):
                                            st.info("ℹ️ Precio del diccionario mantenido sin cambios.")
                                    else:
                                        # Primer registro del precio
                                        actualizar_precio_en_csv(
                                            st.session_state.proveedor_ia, 
                                            eq_info.get("sinonimo_orig", prod), 
                                            precio_unitario_real, 
                                            referencia=eq_info.get("referencia", "")
                                        )
                                        st.info(f"💾 Precio inicial de {_fmt_precio_unit(precio_unitario_real)} €/{eq_info['unidad_inv']} guardado.")
                                    
                        except ValueError:
                            st.error("Error matemático en la cantidad.")
                    else:
                        st.warning(f"🛑 ALERTA: Producto nuevo detectado en albarán.")
                        
                        # Extraer lista de productos maestros ya existentes en el diccionario (con ref, unidad y escandallo)
                        maestros_unicos = {}
                        maestros_meta = {}
                        for data in diccionario_eq.values():
                            m = data.get("producto_maestro", "").strip()
                            r = data.get("referencia", "").strip()
                            if m:
                                maestros_unicos[m] = r
                                if m not in maestros_meta:
                                    maestros_meta[m] = {
                                        "uinv": str(data.get("unidad_inv", "")).strip().upper(),
                                        "rend": float(data.get("rendimiento", 1.0) or 1.0),
                                        "urec": str(data.get("unidad_receta", "")).strip().upper(),
                                    }
                                
                        opciones = ["➕ Crear Producto Completamente Nuevo"] + sorted(list(maestros_unicos.keys()))
                        
                        c_sel, c_ref, c_fact, c_uni = st.columns([2, 1, 1, 1])
                        
                        busqueda = c_sel.text_input(f"🔍 Escribe para Buscar o Crear (y pulsa Enter):", key=f"busq_{i}", help="Escribe el nombre. Si no existe, se preparará como nuevo automáticamente.")
                        
                        es_nuevo = False
                        maestro_final = ""
                        ref_final = ""
                        
                        if busqueda:
                            busqueda_limpia = busqueda.strip().upper()
                            coincidencias = [m for m in maestros_unicos.keys() if busqueda_limpia in m.upper()]
                            
                            if busqueda_limpia in [m.upper() for m in maestros_unicos.keys()]:
                                maestro_final = next(m for m in maestros_unicos.keys() if m.upper() == busqueda_limpia)
                                ref_final = maestros_unicos[maestro_final]
                                c_sel.success(f"✅ Vinculado a: {maestro_final}")
                            elif len(coincidencias) > 0:
                                opcion_radio = c_sel.radio(
                                    "Sugerencias encontradas:",
                                    ["➕ Crear como NUEVO: " + busqueda_limpia] + coincidencias,
                                    key=f"radio_{i}"
                                )
                                if opcion_radio.startswith("➕ Crear"):
                                    es_nuevo = True
                                    maestro_final = busqueda_limpia
                                else:
                                    maestro_final = opcion_radio
                                    ref_final = maestros_unicos[opcion_radio]
                            else:
                                es_nuevo = True
                                maestro_final = busqueda_limpia
                                c_sel.info(f"✨ Se creará como producto nuevo")
                        else:
                            opciones = ["(Despliega para ver catálogo)"] + sorted(list(maestros_unicos.keys()))
                            seleccion_lista = c_sel.selectbox("O vincula desde la lista completa:", opciones, key=f"sel_{i}")
                            if seleccion_lista != "(Despliega para ver catálogo)":
                                maestro_final = seleccion_lista
                                ref_final = maestros_unicos[seleccion_lista]
                        
                        if es_nuevo:
                            # Auto-generar la siguiente referencia
                            max_ref = 0
                            for data in diccionario_eq.values():
                                ref_str = data.get("referencia", "")
                                if ref_str.isdigit():
                                    max_ref = max(max_ref, int(ref_str))
                            ref_final = f"{max_ref + 1:04d}"
                            c_ref.text_input("Ref. Auto:", value=ref_final, disabled=True, key=f"ref_nuevo_{i}_{maestro_final}")
                        else:
                            c_ref.text_input("Ref. Blitz:", value=ref_final, disabled=True, key=f"ref_existente_{i}_{ref_final}")
                            
                        meta_sel = maestros_meta.get(maestro_final, {}) if (not es_nuevo and maestro_final) else {}
                        uinv_def = meta_sel.get("uinv") if meta_sel.get("uinv") in formatos_unidades else (ud_leida if ud_leida in formatos_unidades else formatos_unidades[0])
                        factor_nuevo = c_fact.number_input("Mult.:", min_value=0.0001, value=1.0, format="%.4f", key=f"fact_{i}_{maestro_final}")
                        idx = formatos_unidades.index(uinv_def) if uinv_def in formatos_unidades else 0
                        unidad_inv_nueva = c_uni.selectbox("Unidad:", formatos_unidades, index=idx, key=f"uinv_{i}_{maestro_final}")
                        
                        with st.expander("🍔 Datos para Escandallos (Camarero10) - Opcional"):
                            col_r1, col_r2 = st.columns(2)
                            rend_def = meta_sel.get("rend", 1.0) if meta_sel else 1.0
                            rend_nuevo = col_r1.number_input("Unidades por envase (Rendimiento):", min_value=0.01, value=float(rend_def), key=f"rend_{i}_{maestro_final}")
                            
                            opciones_receta = ["UNIDADES", "LONCHAS", "GRS", "KG", "ML", "L", "CAJAS", "BANDEJAS", "BOLSAS"]
                            if unidad_inv_nueva not in opciones_receta:
                                opciones_receta.append(unidad_inv_nueva)
                            urec_def = meta_sel.get("urec") if (meta_sel and meta_sel.get("urec") in opciones_receta) else unidad_inv_nueva
                            idx_receta = opciones_receta.index(urec_def)
                            urec_nueva = col_r2.selectbox("Unidad de consumo:", opciones_receta, index=idx_receta, key=f"urec_{i}_{maestro_final}")
                        
                        if st.button("Guardar en Diccionario", key=f"btn_guardar_{i}"):
                            if maestro_final:
                                precio_norm = precio_detectado / factor_nuevo if factor_nuevo > 0 else precio_detectado
                                
                                if es_nuevo:
                                    confirmar_nueva_referencia(
                                        st.session_state.proveedor_ia, prod, 
                                        maestro_final, ref_final, ud_leida, 
                                        factor_nuevo, unidad_inv_nueva, precio_norm, rend_nuevo, urec_nueva
                                    )
                                else:
                                    ud_compra_guardar = unidad_inv_nueva if ud_leida in ["UNID", "UND", "UDS", "UD", ""] and unidad_inv_nueva == "CAJAS" else ud_leida
                                    guardar_nueva_equivalencia(st.session_state.proveedor_ia, prod, maestro_final, ref_final, ud_compra_guardar, factor_nuevo, unidad_inv_nueva, precio_norm, rend_nuevo, urec_nueva)
                                    st.success("¡Vinculado con éxito!")
                                    import time
                                    time.sleep(0.5)
                                    st.rerun()
                            else:
                                st.error("Debes indicar un nombre o seleccionarlo.")
                
                st.divider()
                accion_archivar = False
                
                if es_dup:
                    confirmar_forzar = st.checkbox(
                        "🔐 Confirmo bajo mi responsabilidad que he comprobado el Nº de factura/albarán y NO es un duplicado",
                        value=False,
                        key=f"chk_force_dup_{archivo_actual}"
                    )
                    col_b1, col_b2 = st.columns([1, 1])
                    with col_b1:
                        if st.button("🗑️ Descartar Albarán (Es un duplicado)", type="primary", key=f"btn_desc_bot_{archivo_actual}", use_container_width=True):
                            rutas_extra_desc = [st.session_state.get("archivo_segunda_pagina", "")] + list(st.session_state.get("archivos_paginas_extra", []))
                            _descartar_archivos_albaran(ruta_origen, rutas_extra_desc)
                            st.warning(f"🗑️ Albarán duplicado descartado y movido a descartes ({archivo_actual}). No se sumó stock ni compras.")
                            time.sleep(0.7)
                            st.rerun()
                    with col_b2:
                        accion_archivar = st.button("⚠️ Forzar Archivo (No es duplicado)", type="secondary", disabled=not confirmar_forzar, key=f"btn_forzar_{archivo_actual}", use_container_width=True)
                else:
                    confirmar_descuadre = True
                    if _base_doc_ia > 0.0 and abs(_diff_bi) > 0.50:
                        confirmar_descuadre = st.checkbox(
                            f"🔐 El total calculado ({total_bi_preview:.2f} €) descuadra {_diff_bi:+.2f} € respecto al documento ({_base_esperada:.2f} €). Confirmo que he revisado las líneas antes de archivar",
                            value=False,
                            key=f"chk_confirmar_descuadre_{archivo_actual}",
                        )
                    accion_archivar = st.button("✅ Archivar Albarán", type="primary", disabled=not confirmar_descuadre, key=f"btn_arch_normal_{archivo_actual}", use_container_width=True)

                if accion_archivar and not st.session_state.get("fecha_albaran_valida", True):
                    st.error("🛑 Corrige la Fecha del Documento (DD/MM/AAAA) antes de archivar para evitar errores en consumos.")
                elif accion_archivar:
                    # Refrescar CSVs vivos desde GitHub justo antes de modificarlos (evita que Cloud pise cambios recientes)
                    try:
                        from sync_repo import descargar_csvs_maestros
                        descargar_csvs_maestros(["Stock_Actual.csv", "Historico_Precios.csv", "Registro_Albaranes_Compras.csv", "Equivalencias.csv", "auditoria_completa_albaranes.json"], force=True)
                    except Exception:
                        pass
                    articulos_sumar = {}
                    diccionario_eq, indice_norm = cargar_equivalencias()
                    for art in st.session_state.articulos_ia:
                        if art.get("ignorado", False):
                            continue
                        prod = str(art.get("nombre", "")).strip().lower()
                        try:
                            cant = float(art.get("cantidad", 0))
                        except (ValueError, TypeError):
                            cant = 0.0
                        prov_key = st.session_state.proveedor_ia.strip().lower()
                        eq_info, encontrado = buscar_equivalencia(diccionario_eq, indice_norm, prov_key, prod, art.get("unidad", ""))
                        if encontrado:
                            m = eq_info["producto_maestro"]
                            if "val_calc_final" in art:
                                val_calc = art["val_calc_final"]
                            else:
                                uinv = str(eq_info.get("unidad_inv", "KG")).strip().upper()
                                factor = float(eq_info.get("factor", 1.0)) if float(eq_info.get("factor", 1.0)) > 0 else 1.0
                                if uinv in ["KG", "L", "LITROS", "LITRO"]:
                                    ud_l = str(art.get("unidad", "")).upper()
                                    es_directa_arch = (uinv == "KG" and ud_l in ["KG", "KGS", "KILO", "KILOS"]) or \
                                                      (uinv in ["L", "LITROS", "LITRO"] and ud_l in ["L", "LTS", "LITRO", "LITROS"])
                                    if es_directa_arch:
                                        val_calc = round(cant, 2)
                                    else:
                                        val_calc = round(cant * factor, 2)
                                else:
                                    val_calc = cant * factor
                                    unidades_discretas = ["CAJAS", "BANDEJAS", "BOLSAS", "BOTELLAS", "ESTUCHE", "BOTE", "GARRAFA", "ROLLOS", "UNIDADES", "TARRINA", "TARRINAS", "FRASCO", "FRASCOS", "CUBO", "BRIK", "PAQUETES", "PQ", "RETRACTIL", "RETRACTILES"]
                                    if uinv in unidades_discretas:
                                        val_calc = int(round(val_calc))
                                    else:
                                        val_calc = round(val_calc, 2)
                            articulos_sumar[m] = articulos_sumar.get(m, 0.0) + val_calc
                    
                    if articulos_sumar and st.session_state.centro_destino:
                        sumar_stock_albaran(st.session_state.centro_destino, articulos_sumar)
                        
                    for art in st.session_state.articulos_ia:
                        if not art.get("ignorado", False):
                            eq_info, encontrado = buscar_equivalencia(diccionario_eq, indice_norm, st.session_state.proveedor_ia.strip().lower(), art.get("nombre", ""), art.get("unidad", ""))
                            m_nom = eq_info.get("producto_maestro", art.get("nombre", "")) if encontrado else art.get("nombre", "")
                            ref_nom = eq_info.get("referencia", "") if encontrado else ""
                            p_final = art.get("precio_unitario_final", art.get("precio_final", 0.0))
                            u_final = eq_info.get("unidad_inv", art.get("unidad", "")) if encontrado else art.get("unidad", "")
                            registrar_en_historico_precios(st.session_state.proveedor_ia, art.get("nombre", ""), m_nom, ref_nom, p_final, u_final, st.session_state.centro_destino)
                            
                    ruta_destino = os.path.join(CARPETA_PROCESADOS, archivo_actual)
                    if os.path.exists(ruta_destino):
                        base_n, ext_n = os.path.splitext(archivo_actual)
                        ruta_destino = os.path.join(CARPETA_PROCESADOS, f"{base_n}_{int(time.time())}{ext_n}")
                    shutil.move(ruta_origen, ruta_destino)
                    
                    # Si se procesó con páginas adjuntas (2 o más), archivar también todas las hojas extra
                    ruta_pag2 = st.session_state.get("archivo_segunda_pagina", "")
                    rutas_extra_arch = [r for r in st.session_state.get("archivos_paginas_extra", []) if r and os.path.isfile(r) and r != ruta_pag2]
                    rutas_adj_arch = ([ruta_pag2] if ruta_pag2 and os.path.isfile(ruta_pag2) else []) + rutas_extra_arch
                    for r_adj_m in rutas_adj_arch:
                        nom_adj = os.path.basename(r_adj_m)
                        ruta_dst_adj = os.path.join(CARPETA_PROCESADOS, nom_adj)
                        if os.path.exists(ruta_dst_adj):
                            b2, e2 = os.path.splitext(nom_adj)
                            ruta_dst_adj = os.path.join(CARPETA_PROCESADOS, f"{b2}_{int(time.time())}{e2}")
                        shutil.move(r_adj_m, ruta_dst_adj)
                    
                    # Imputar albarán a Control de Consumos y Compras vs Ventas
                    total_bi_albaran = 0.0
                    for art in st.session_state.articulos_ia:
                        if not art.get("ignorado", False):
                            total_bi_albaran += calcular_subtotal_linea_albaran(art)
                    total_bi_albaran = round(total_bi_albaran, 2)

                    f_doc = str(st.session_state.get("fecha_albaran_ia", "")).strip()
                    fecha_registro = f_doc if f_doc else datetime.date.today().strftime("%d/%m/%Y")
                    num_alb = str(st.session_state.get("num_albaran_ia", "")).strip()
                    p_act_reg = st.session_state.get("pagina_actual_ia", 1)
                    p_tot_reg = st.session_state.get("total_paginas_ia", 1)
                    if rutas_adj_arch:
                        n_tot_adj = 1 + len(rutas_adj_arch)
                        sufijo_pag = f" (Completo {n_tot_adj} Págs)"
                        archivo_guardado = " + ".join([archivo_actual] + [os.path.basename(r_adj_m) for r_adj_m in rutas_adj_arch])
                    elif p_tot_reg > 1:
                        sufijo_pag = f" (Pág {p_act_reg}/{p_tot_reg})"
                        archivo_guardado = archivo_actual
                    else:
                        sufijo_pag = ""
                        archivo_guardado = archivo_actual

                    mods_txt = []
                    for art in st.session_state.articulos_ia:
                        if art.get("ignorado", False) and not art.get("no_facturado_origen", False):
                            _sub_m = calcular_subtotal_linea_albaran(art)
                            if _sub_m > 0.0:
                                mods_txt.append(f"{str(art.get('nombre', '')).strip()} (-{_sub_m:.2f}€)")
                    sufijo_mod = f" [Modificado albarán/tachado: {', '.join(mods_txt)} -> comprobar en factura]" if mods_txt else ""
                    num_sec = str(st.session_state.get("num_secundario_ia", "")).strip()
                    extra_num = f" / Alb. {num_sec}" if (num_sec and not _numeros_albaran_equivalentes(num_alb, num_sec)) else ""
                    notas_alb = f"Albarán escaneado de {st.session_state.proveedor_ia}" + (f" (Nº {num_alb}{extra_num}{sufijo_pag})" if num_alb else sufijo_pag) + sufijo_mod

                    try:
                        import importlib
                        import modulo_consumos
                        importlib.reload(modulo_consumos)
                        
                        filas_prev = 0
                        if os.path.isfile(ARCHIVO_COMPRAS_ALBARANES):
                            with open(ARCHIVO_COMPRAS_ALBARANES, "r", newline="", encoding="utf-8-sig") as f_cnt:
                                filas_prev = sum(1 for _ in csv.reader(f_cnt))
                        ok_cons = modulo_consumos.registrar_albaran_archivado(
                            fecha=fecha_registro,
                            proveedor=st.session_state.proveedor_ia,
                            centro=st.session_state.centro_destino,
                            base_imponible=total_bi_albaran,
                            archivo=archivo_guardado,
                            notas=notas_alb,
                            num_albaran=num_alb
                        )
                        filas_post = 0
                        if os.path.isfile(ARCHIVO_COMPRAS_ALBARANES):
                            with open(ARCHIVO_COMPRAS_ALBARANES, "r", newline="", encoding="utf-8-sig") as f_cnt2:
                                filas_post = sum(1 for _ in csv.reader(f_cnt2))
                        if not ok_cons or filas_post <= filas_prev:
                            # Respaldo directo leyendo y reescribiendo todo el CSV de forma atómica
                            ciclo_fb = modulo_consumos.calcular_ciclo_operativo(fecha_registro)
                            centro_fb = modulo_consumos.normalizar_nombre_centro(st.session_state.centro_destino)
                            ahora_fb = datetime.datetime.now()
                            id_fb = f"ALB-{ahora_fb.strftime('%y%m%d%H%M%S')}-{ahora_fb.microsecond // 1000:03d}"
                            filas_fb = []
                            if os.path.isfile(ARCHIVO_COMPRAS_ALBARANES) and os.path.getsize(ARCHIVO_COMPRAS_ALBARANES) > 0:
                                with open(ARCHIVO_COMPRAS_ALBARANES, "r", newline="", encoding="utf-8-sig") as fr_fb:
                                    filas_fb = list(csv.reader(fr_fb))
                            if not filas_fb:
                                filas_fb = [["Id_Albaran", "Fecha", "Proveedor", "Centro", "Base_Imponible", "Semana_Operativa", "Archivo", "Num_Albaran", "Notas"]]
                            filas_fb.append([
                                id_fb, fecha_registro, str(st.session_state.proveedor_ia).strip(),
                                centro_fb, f"{float(total_bi_albaran):.2f}", ciclo_fb["id_semana"],
                                archivo_guardado, num_alb, notas_alb
                            ])
                            with open(ARCHIVO_COMPRAS_ALBARANES, "w", newline="", encoding="utf-8-sig") as f_fb:
                                csv.writer(f_fb).writerows(filas_fb)
                    except Exception as e_cons:
                        print(f"Error registrando compra en consumos: {e_cons}")
                        st.session_state["error_consumos_persistente"] = f"⚠️ El stock se actualizó, pero falló el registro en Registro_Albaranes_Compras.csv: {e_cons}"

                    # Registrar también en auditoria_completa_albaranes.json (blindaje anti-duplicados entre centros y tras purga de imágenes)
                    try:
                        registrar_en_auditoria_albaran(
                            ruta_origen=ruta_destino,
                            proveedor=st.session_state.proveedor_ia,
                            num_albaran=num_alb,
                            centro=st.session_state.centro_destino,
                            total_bi=total_bi_albaran,
                            fecha_doc=fecha_registro,
                            pagina_actual=st.session_state.get("pagina_actual_ia", 1),
                            total_paginas=st.session_state.get("total_paginas_ia", 1),
                            archivo_guardado=archivo_guardado,
                            numeros_extra=[st.session_state.get("num_secundario_ia", "")],
                        )
                    except Exception as e_aud:
                        print(f"Error actualizando auditoria_completa_albaranes.json: {e_aud}")

                    # Capturar en RAM todos los archivos modificados ANTES de llamar a GitHub (inmune a resets de Cloud)
                    archivos_csv_arch = ["Stock_Actual.csv", "Historico_Precios.csv", "Registro_Albaranes_Compras.csv", "Equivalencias.csv"]
                    blobs_arch = {}
                    for _nom_csv in archivos_csv_arch + ["auditoria_completa_albaranes.json"]:
                        _p_csv = os.path.join(BASE_DIR, _nom_csv)
                        if os.path.isfile(_p_csv):
                            with open(_p_csv, "rb") as _fr:
                                blobs_arch[_nom_csv] = _fr.read()

                    # Guardia pre-commit en RAM: garantizar que Registro_Albaranes_Compras.csv incluya este archivo antes de subir
                    _arch_needle = str(archivo_guardado or archivo_actual).encode("utf-8")
                    if _arch_needle and _arch_needle not in blobs_arch.get("Registro_Albaranes_Compras.csv", b""):
                        import io as _io_g
                        import modulo_consumos as _mc_g
                        _ciclo_g = _mc_g.calcular_ciclo_operativo(fecha_registro)
                        _centro_g = _mc_g.normalizar_nombre_centro(st.session_state.centro_destino)
                        _ahora_g = datetime.datetime.now()
                        _id_g = f"ALB-{_ahora_g.strftime('%y%m%d%H%M%S')}-{_ahora_g.microsecond // 1000:03d}"
                        _raw_g = blobs_arch.get("Registro_Albaranes_Compras.csv", b"").decode("utf-8-sig", errors="replace")
                        _filas_g = list(csv.reader(_io_g.StringIO(_raw_g))) if _raw_g.strip() else []
                        if not _filas_g:
                            _filas_g = [["Id_Albaran", "Fecha", "Proveedor", "Centro", "Base_Imponible", "Semana_Operativa", "Archivo", "Num_Albaran", "Notas"]]
                        _filas_g.append([
                            _id_g, fecha_registro, str(st.session_state.proveedor_ia).strip(),
                            _centro_g, f"{float(total_bi_albaran):.2f}", _ciclo_g["id_semana"],
                            archivo_guardado, num_alb, notas_alb
                        ])
                        _buf_g = _io_g.StringIO()
                        csv.writer(_buf_g).writerows(_filas_g)
                        _bytes_g = _buf_g.getvalue().encode("utf-8-sig")
                        blobs_arch["Registro_Albaranes_Compras.csv"] = _bytes_g
                        with open(ARCHIVO_COMPRAS_ALBARANES, "wb") as _fw_g:
                            _fw_g.write(_bytes_g)

                    # Unir en UN SOLO commit atómico los 4 CSVs + el borrado del archivo origen (evita resets intermedios en Streamlit Cloud)
                    fallos_sync_arch = []
                    with st.spinner("Archivando y sincronizando datos con la nube..."):
                        try:
                            from sync_repo import sync_files_batch
                            rel_origen = os.path.relpath(ruta_origen, BASE_DIR).replace("\\", "/")
                            rutas_del_gh = [rel_origen] + [os.path.relpath(r_adj_del, BASE_DIR).replace("\\", "/") for r_adj_del in rutas_adj_arch]
                            if not sync_files_batch(blobs_arch, eliminar_rutas=rutas_del_gh, commit_msg="Archivar " + " + ".join(rutas_del_gh)):
                                fallos_sync_arch.extend(list(blobs_arch.keys()))
                        except Exception as e_sync:
                            print(f"Error sincronizando archivo a GitHub: {e_sync}")
                            fallos_sync_arch.append(str(e_sync))
                    if fallos_sync_arch:
                        st.session_state["error_consumos_persistente"] = (
                            f"⚠️ Albarán archivado en disco, pero falló la sincronización en GitHub de: {', '.join(fallos_sync_arch)}"
                        )
                    
                    # Notificación instantánea en tiempo real por Telegram
                    enviar_notificacion_telegram(st.session_state.proveedor_ia, st.session_state.centro_destino, st.session_state.articulos_ia)
                    
                    st.session_state.archivo_actual = ""
                    st.session_state.ia_procesada = False
                    st.session_state.centro_destino = ""
                    st.session_state.archivo_segunda_pagina = ""
                    st.session_state.archivos_paginas_extra = []
                    st.success("✅ Albarán archivado, stock sumado, imputado a compras y aviso enviado por Telegram.")
                    import time; time.sleep(0.8)
                    st.rerun()

elif seccion_activa == "🧾 Facturas":
    try:
        import importlib
        import modulo_facturas
        importlib.reload(modulo_facturas)
        modulo_facturas.render_modulo_facturas()
    except Exception as e_facturas:
        import traceback
        st.error(f"⚠️ Incidencia al cargar el módulo de Facturas: {e_facturas}")
        st.code(traceback.format_exc(), language="python")

elif seccion_activa == "💰 Beneficios":
    try:
        import importlib
        import modulo_beneficios
        importlib.reload(modulo_beneficios)
        modulo_beneficios.render_modulo_beneficios()
    except Exception as e_beneficios:
        import traceback
        st.error(f"⚠️ Incidencia al cargar el módulo de Beneficios: {e_beneficios}")
        st.code(traceback.format_exc(), language="python")

elif seccion_activa == "🏢 Proveedores":
    try:
        import importlib
        import modulo_proveedores
        importlib.reload(modulo_proveedores)
        modulo_proveedores.render_modulo_proveedores()
    except Exception as e_proveedores:
        import traceback
        st.error(f"⚠️ Incidencia al cargar el módulo de Proveedores: {e_proveedores}")
        st.code(traceback.format_exc(), language="python")

elif seccion_activa == "📋 Pedidos Centros":
    import importlib
    import gestion_pedidos_centros
    importlib.reload(gestion_pedidos_centros)
    gestion_pedidos_centros.render_panel_admin_pedidos()

elif seccion_activa == "🔄 Traspasos entre Centros":
    try:
        import importlib
        import modulo_traspasos
        importlib.reload(modulo_traspasos)
        modulo_traspasos.render_modulo_traspasos()
    except Exception as e_traspasos:
        import traceback
        st.error(f"⚠️ Incidencia al cargar el módulo de traspasos: {e_traspasos}")
        st.code(traceback.format_exc(), language="python")

elif seccion_activa == "📊 Ratio Compras vs Ventas":
    try:
        import importlib
        import modulo_consumos
        importlib.reload(modulo_consumos)
        modulo_consumos.render_modulo_consumos()
    except Exception as e_mod_cons:
        import traceback
        st.error(f"⚠️ Incidencia temporal al cargar el panel de Ratio Compras vs Ventas: {e_mod_cons}")
        st.code(traceback.format_exc(), language="python")

elif seccion_activa == "🚚 Food Truck Eventos":
    try:
        import importlib
        import modulo_eventos
        importlib.reload(modulo_eventos)
        modulo_eventos.render_modulo_eventos()
    except Exception as e_eventos:
        import traceback
        st.error(f"⚠️ Incidencia al cargar el módulo de Food Truck y Eventos: {e_eventos}")
        st.code(traceback.format_exc(), language="python")

elif seccion_activa == "📚 Gestor de Diccionario":
    st.subheader("🛠️ Panel de Control y Auditoría del Diccionario")
    if os.path.isfile(ARCHIVO_EQUIVALENCIAS) and os.path.getsize(ARCHIVO_EQUIVALENCIAS) > 0:
        try:
            df_diccionario = pd.read_csv(ARCHIVO_EQUIVALENCIAS, encoding='utf-8-sig', dtype=str, index_col=False, on_bad_lines='skip')
            if isinstance(df_diccionario.index, pd.MultiIndex):
                df_diccionario = df_diccionario.reset_index(drop=True)
            df_diccionario = df_diccionario.fillna("")
            
            df_diccionario.insert(0, "Seleccionar", False)
            
            st.info("💡 Haz doble clic en cualquier celda para editarla. Marca la casilla 'Seleccionar' para borrar un producto.")
            
            # Usar un contenedor para el botón de borrar justo encima de la tabla a la derecha
            col_izq, col_der = st.columns([3, 1])
            
            # Configurar las columnas para que sea súper fácil editar los escandallos en línea
            columnas_configuradas = {
                "Unidad_Receta": st.column_config.SelectboxColumn(
                    "Unidad Receta",
                    help="Unidad de consumo para escandallos",
                    options=["UNIDADES", "LONCHAS", "GRS", "KG", "ML", "L", "CAJAS", "BANDEJAS", "BOLSAS"]
                ),
                "Rendimiento": st.column_config.NumberColumn(
                    "Rendimiento",
                    help="Unidades por envase",
                    format="%.2f"
                )
            }
            
            datos_editados = st.data_editor(
                df_diccionario, 
                num_rows="fixed", 
                use_container_width=True, 
                key="editor_diccionario",
                column_config=columnas_configuradas
            )
            
            filas_a_borrar = datos_editados[datos_editados["Seleccionar"] == True]
            
            with col_der:
                if not filas_a_borrar.empty:
                    if st.button("🗑️ Borrar Seleccionados", type="primary"):
                        confirmar_borrado_diccionario(datos_editados)
            
            st.divider()
            if st.button("💾 Guardar Cualquier Cambio (Edición manual)"):
                df_final = datos_editados.drop(columns=["Seleccionar"])
                df_final.to_csv(ARCHIVO_EQUIVALENCIAS, index=False, encoding='utf-8-sig')
                _sincronizar_equivalencias_nube("Edicion manual de Equivalencias.csv")
                st.success("✅ Diccionario guardado y sincronizado con la nube.")
                
        except Exception as e:
            st.error(f"⚠️ Error CSV: {e}")
    else:
        st.info("Aún no hay productos guardados.")

# ==========================================
# PESTAÑA 3: GESTOR DE ESCANDALLOS Y RECETAS
# ==========================================
elif seccion_activa == "📖 Gestión de Menú y Recetas":
    st.subheader("📖 Escandallos y Recetas de Platos")
    st.info("💡 Consulta o modifica las recetas de los platos de venta. Los ingredientes coinciden con tus productos maestros del diccionario.")
    
    if os.path.isfile(ARCHIVO_RECETAS):
        df_recetas = pd.read_csv(ARCHIVO_RECETAS, encoding='utf-8-sig', dtype=str).fillna("")
        
        platos_disponibles = sorted(list(df_recetas["Plato"].dropna().unique()))
        plato_filtro = st.selectbox("🔍 Filtrar por plato de venta:", ["(Todos los Platos)"] + platos_disponibles)
        
        if plato_filtro != "(Todos los Platos)":
            df_mostrar = df_recetas[df_recetas["Plato"] == plato_filtro].copy()
        else:
            df_mostrar = df_recetas.copy()
            
        df_mostrar.insert(0, "Seleccionar", False)
        
        col_r_izq, col_r_der = st.columns([3, 1])
        
        recetas_editadas = st.data_editor(
            df_mostrar,
            use_container_width=True,
            num_rows="fixed",
            key=f"editor_recetas_{plato_filtro}",
            column_config={
                "Plato": st.column_config.TextColumn("Plato de Venta"),
                "Ingrediente": st.column_config.TextColumn("Ingrediente (Producto Maestro)"),
                "Cantidad": st.column_config.NumberColumn("Cantidad", format="%.2f"),
                "Unidad": st.column_config.SelectboxColumn("Unidad", options=["GRS", "LONCHAS", "UNIDADES", "DISCOS", "ML", "L", "KG"])
            }
        )
        
        filas_rec_borrar = recetas_editadas[recetas_editadas["Seleccionar"] == True]
        with col_r_der:
            if not filas_rec_borrar.empty:
                if st.button("🗑️ Borrar Líneas Seleccionadas", type="primary"):
                    indices_borrar = filas_rec_borrar.index
                    df_rec_final = df_recetas.drop(indices_borrar, errors='ignore')
                    df_rec_final.to_csv(ARCHIVO_RECETAS, index=False, encoding='utf-8-sig')
                    _sincronizar_archivos_nube(["Recetas.csv"], "Eliminar líneas de Recetas.csv")
                    st.success("Líneas eliminadas y sincronizadas.")
                    import time; time.sleep(0.5); st.rerun()
            
        st.divider()
        if st.button("💾 Guardar Cambios en Recetas"):
            if plato_filtro != "(Todos los Platos)":
                df_otras = df_recetas[df_recetas["Plato"] != plato_filtro]
                df_actualizadas = recetas_editadas.drop(columns=["Seleccionar"], errors='ignore')
                df_final_rec = pd.concat([df_otras, df_actualizadas], ignore_index=True)
            else:
                df_final_rec = recetas_editadas.drop(columns=["Seleccionar"], errors='ignore')
            df_final_rec.to_csv(ARCHIVO_RECETAS, index=False, encoding='utf-8-sig')
            _sincronizar_archivos_nube(["Recetas.csv"], "Edición de Recetas.csv")
            st.success("✅ Recetas guardadas y sincronizadas correctamente.")
            import time; time.sleep(0.5); st.rerun()
            
        with st.expander("➕ Añadir Ingrediente o Nueva Receta"):
            with st.form("form_nueva_receta"):
                c1, c2, c3, c4 = st.columns([2, 2, 1, 1])
                rend_info = cargar_rendimientos_maestros()
                maestros_lista = sorted(list(rend_info.keys()))
                
                nuevo_plato = c1.text_input("Nombre del Plato (ej. BRUTAL CRUNCH):")
                nuevo_ingrediente = c2.selectbox("Ingrediente (Producto Maestro):", maestros_lista if maestros_lista else [""])
                nueva_cantidad = c3.number_input("Cantidad:", min_value=0.01, value=1.0)
                nueva_unidad = c4.selectbox("Unidad:", ["GRS", "LONCHAS", "UNIDADES", "DISCOS", "ML", "L", "KG"])
                
                if st.form_submit_button("Añadir a la Receta"):
                    if nuevo_plato and nuevo_ingrediente:
                        nueva_fila = pd.DataFrame([{
                            "Plato": nuevo_plato.strip().upper(),
                            "Ingrediente": nuevo_ingrediente.strip().upper(),
                            "Cantidad": str(nueva_cantidad),
                            "Unidad": nueva_unidad
                        }])
                        df_total = pd.concat([df_recetas, nueva_fila], ignore_index=True)
                        df_total.to_csv(ARCHIVO_RECETAS, index=False, encoding='utf-8-sig')
                        _sincronizar_archivos_nube(["Recetas.csv"], f"Añadir ingrediente a {nuevo_plato.upper()}")
                        st.success(f"Añadido {nuevo_ingrediente} a {nuevo_plato.upper()}.")
                        import time; time.sleep(0.5); st.rerun()
                    else:
                        st.error("Debes indicar el plato y el ingrediente.")
    else:
        st.warning("No se encontró el archivo Recetas.csv.")

# ==========================================
# PESTAÑA 4: VENTAS Y CIERRE CAMARERO10
# ==========================================
elif seccion_activa == "⚡ Ventas y Cierre (Camarero10)":
    st.subheader("⚡ Ventas y Cierre de Caja (Camarero10)")
    modo_c10 = st.radio(
        "Modo Camarero 10:",
        ["🔌 Ventas Diarias API (Vista Previa)", "📦 Cierre Stock por Platos (Manual)"],
        horizontal=True,
        key="radio_modo_c10",
        label_visibility="collapsed",
    )
    if modo_c10 == "🔌 Ventas Diarias API (Vista Previa)":
        try:
            import importlib
            import modulo_camarero10
            importlib.reload(modulo_camarero10)
            modulo_camarero10.render_vista_previa_camarero10()
        except Exception as e_c10:
            import traceback
            st.error(f"⚠️ Incidencia al cargar la vista previa de Camarero 10: {e_c10}")
            st.code(traceback.format_exc(), language="python")
    else:
        st.info("Introduce las unidades vendidas en el cierre de caja. El sistema calculará el consumo de cada ingrediente según los escandallos y descontará automáticamente el stock del local seleccionado.")
        
        centro_ventas = st.selectbox("📍 Centro para aplicar el cierre:", centros_blitz, key="sel_centro_ventas")
        
        if os.path.isfile(ARCHIVO_RECETAS) and os.path.isfile(ARCHIVO_STOCK):
            df_rec = pd.read_csv(ARCHIVO_RECETAS, encoding='utf-8-sig', dtype=str).fillna("")
            platos_lista = sorted(list(df_rec["Plato"].dropna().unique()))
            
            # Tabla de introducción de ventas
            df_input_ventas = pd.DataFrame({
                "Plato": platos_lista,
                "Unidades Vendidas": [0] * len(platos_lista)
            })
            
            ventas_editadas = st.data_editor(
                df_input_ventas,
                column_config={
                    "Plato": st.column_config.TextColumn("Plato de Venta (Camarero10)", disabled=True),
                    "Unidades Vendidas": st.column_config.NumberColumn("Unidades Vendidas", min_value=0, step=1)
                },
                use_container_width=True,
                key="editor_ventas_camarero10"
            )
            
            ventas_reales = ventas_editadas[ventas_editadas["Unidades Vendidas"] > 0]
            
            if not ventas_reales.empty:
                st.divider()
                st.write(f"📊 **Resumen de Consumo Calculado ({len(ventas_reales)} platos vendidos):**")
                
                rend_maestros = cargar_rendimientos_maestros()
                consumos_calculados = {}
                
                for _, fila_v in ventas_reales.iterrows():
                    plato = fila_v["Plato"]
                    uds_vendidas = float(fila_v["Unidades Vendidas"])
                    
                    receta_plato = df_rec[df_rec["Plato"] == plato]
                    for _, fila_r in receta_plato.iterrows():
                        ingrediente = fila_r["Ingrediente"].strip().upper()
                        try:
                            cant_r = float(fila_r["Cantidad"] or 0.0)
                        except ValueError:
                            cant_r = 0.0
                        ud_r = fila_r["Unidad"].strip().upper()
                        
                        consumo_total_rec = uds_vendidas * cant_r
                        
                        info_rend = rend_maestros.get(ingrediente, {"rendimiento": 1.0, "unidad_inv": "UNIDADES"})
                        rendimiento = info_rend["rendimiento"] if info_rend["rendimiento"] > 0 else 1.0
                        uinv = info_rend["unidad_inv"] or "UNIDADES"
                        
                        consumo_inv = consumo_total_rec / rendimiento
                        
                        if ingrediente not in consumos_calculados:
                            consumos_calculados[ingrediente] = {
                                "consumo_receta": consumo_total_rec,
                                "unidad_receta": ud_r,
                                "consumo_inv": consumo_inv,
                                "unidad_inv": uinv
                            }
                        else:
                            consumos_calculados[ingrediente]["consumo_receta"] += consumo_total_rec
                            consumos_calculados[ingrediente]["consumo_inv"] += consumo_inv

                df_stock_act = pd.read_csv(ARCHIVO_STOCK, encoding='utf-8-sig', dtype=str).fillna("0.0")
                df_stock_centro = df_stock_act[df_stock_act["Centro"] == centro_ventas].copy()
                
                filas_comparativa = []
                for ing, data in consumos_calculados.items():
                    mask_stock = df_stock_centro["Producto_Maestro"].str.upper() == ing
                    stock_previo = float(df_stock_centro.loc[mask_stock, "Cantidad_Stock"].values[0]) if mask_stock.any() else 0.0
                    cons_inv = round(data["consumo_inv"], 3)
                    stock_resultante = round(stock_previo - cons_inv, 3)
                    
                    filas_comparativa.append({
                        "Producto Maestro": ing,
                        "Stock Previo": stock_previo,
                        "Consumo en Ventas": cons_inv,
                        "Stock Resultante": stock_resultante,
                        "Unidad Stock": data["unidad_inv"],
                        "Desglose Receta": f"{round(data['consumo_receta'], 1)} {data['unidad_receta']}"
                    })
                    
                df_comp = pd.DataFrame(filas_comparativa)
                st.dataframe(df_comp, use_container_width=True)
                
                negativos = df_comp[df_comp["Stock Resultante"] < 0]
                if not negativos.empty:
                    st.warning(f"⚠️ Hay {len(negativos)} artículos que quedarán con stock negativo.")
                    
                if st.button("⚡ CONFIRMAR Y DESCONTAR DEL STOCK", type="primary"):
                    for _, fila_c in df_comp.iterrows():
                        m = fila_c["Producto Maestro"]
                        consumo = float(fila_c["Consumo en Ventas"])
                        mask_update = (df_stock_act["Centro"] == centro_ventas) & (df_stock_act["Producto_Maestro"].str.upper() == m)
                        if mask_update.any():
                            val_act = float(df_stock_act.loc[mask_update, "Cantidad_Stock"].values[0] or 0.0)
                            df_stock_act.loc[mask_update, "Cantidad_Stock"] = str(round(val_act - consumo, 3))
                        else:
                            df_stock_act = pd.concat([df_stock_act, pd.DataFrame([{
                                "Centro": centro_ventas,
                                "Producto_Maestro": m,
                                "Referencia": "",
                                "Cantidad_Stock": str(round(-consumo, 3)),
                                "Unidad_Inventario": fila_c["Unidad Stock"]
                            }])], ignore_index=True)
                            
                    df_stock_act.to_csv(ARCHIVO_STOCK, index=False, encoding='utf-8-sig')
                    _sincronizar_archivos_nube(["Stock_Actual.csv"], f"Descuento stock cierre Camarero10 ({centro_ventas})")
                    try:
                        df_alertas_cierre = modulo_alertas_stock.obtener_articulos_bajo_minimo(centro=centro_ventas)
                        if not df_alertas_cierre.empty:
                            modulo_alertas_stock.enviar_alerta_windows_stock(df_alertas_cierre)
                            modulo_alertas_stock.enviar_alerta_telegram_stock(df_alertas_cierre, origen=f"Cierre {centro_ventas}")
                    except Exception:
                        pass
                    st.success(f"✅ ¡Stock descontado y actualizado con éxito para {centro_ventas}!")
                    import time; time.sleep(1.2); st.rerun()
            else:
                st.caption("Escribe las cantidades vendidas de los platos para previsualizar el descuento.")

# ==========================================
# PESTAÑA 5: CONTROL DE STOCK EN VIVO
# ==========================================
elif seccion_activa == "📦 Control de Inventario":
    st.subheader("📦 Control de Stock en Vivo")
    st.info("💡 Consulta y ajusta manualmente el inventario de cada centro (ideal para inventarios físicos de recuento o ajustes de mermas).")
    
    centro_ver_stock = st.selectbox("📍 Selecciona el Centro:", centros_blitz, key="sel_centro_control_stock")
    
    if os.path.isfile(ARCHIVO_STOCK):
        df_stock_todos = pd.read_csv(ARCHIVO_STOCK, encoding='utf-8-sig', dtype=str).fillna("0.0")
        df_stock_filtro = df_stock_todos[df_stock_todos["Centro"] == centro_ver_stock].copy()
        
        if not df_stock_filtro.empty:
            df_stock_filtro["Cantidad_Stock"] = pd.to_numeric(df_stock_filtro["Cantidad_Stock"], errors='coerce').fillna(0.0)
            
            stock_editado = st.data_editor(
                df_stock_filtro[["Producto_Maestro", "Referencia", "Cantidad_Stock", "Unidad_Inventario"]],
                use_container_width=True,
                key=f"editor_stock_{centro_ver_stock}",
                column_config={
                    "Producto_Maestro": st.column_config.TextColumn("Producto Maestro", disabled=True),
                    "Referencia": st.column_config.TextColumn("Ref.", disabled=True),
                    "Cantidad_Stock": st.column_config.NumberColumn("Cantidad en Stock", format="%.2f"),
                    "Unidad_Inventario": st.column_config.TextColumn("Unidad", disabled=True)
                }
            )
            
            if st.button("💾 Guardar Ajuste de Stock en Vivo"):
                for _, row in stock_editado.iterrows():
                    m = row["Producto_Maestro"]
                    cant_nueva = row["Cantidad_Stock"]
                    mask = (df_stock_todos["Centro"] == centro_ver_stock) & (df_stock_todos["Producto_Maestro"] == m)
                    if mask.any():
                        df_stock_todos.loc[mask, "Cantidad_Stock"] = str(cant_nueva)
                df_stock_todos.to_csv(ARCHIVO_STOCK, index=False, encoding='utf-8-sig')
                _sincronizar_archivos_nube(["Stock_Actual.csv"], f"Ajuste manual de inventario ({centro_ver_stock})")
                st.success(f"✅ Stock de {centro_ver_stock} guardado y sincronizado correctamente.")
                import time; time.sleep(0.5); st.rerun()
        else:
            st.warning(f"No hay registros de stock para {centro_ver_stock}.")

# ==========================================
# PESTAÑA 6: RENTABILIDAD Y FOOD COST
# ==========================================
elif seccion_activa == "💰 Rentabilidad y Food Cost":
    st.subheader("💰 Rentabilidad y Food Cost por Plato")
    st.markdown('<p style="color:#64748b; font-size:0.95rem; margin-top:-10px;">Monitorización de márgenes brutos, coste de ingredientes y rentabilidad en tiempo real sobre tu carta de ventas.</p>', unsafe_allow_html=True)
    
    if os.path.isfile(ARCHIVO_RECETAS) and os.path.isfile(ARCHIVO_EQUIVALENCIAS):
        df_rec = pd.read_csv(ARCHIVO_RECETAS, encoding='utf-8-sig', dtype=str).fillna("")
        df_eq = pd.read_csv(ARCHIVO_EQUIVALENCIAS, encoding='utf-8-sig', dtype=str).fillna("")
        
        # Cargar precios de venta PVP
        if os.path.isfile(ARCHIVO_PRECIOS_VENTA):
            df_pvp = pd.read_csv(ARCHIVO_PRECIOS_VENTA, encoding='utf-8-sig', dtype=str).fillna("")
            dict_pvp = dict(zip(df_pvp["Plato"].str.strip().str.upper(), df_pvp["PVP"].astype(float)))
        else:
            dict_pvp = {}
            
        def get_coste_unitario_ing(ingrediente, ud_receta):
            res = resolver_tarifa_unitaria_equivalencia(df_eq, ingrediente, ud_receta)
            if not res:
                return 0.0, "Sin equivalencia", 1.0, 0.0
            return res["coste_receta"], res["proveedor"], res["rendimiento"], res["precio_unit"]

        # Calcular métricas por plato
        platos_lista = sorted(list(df_rec["Plato"].dropna().unique()))
        datos_platos = []
        desglose_ingredientes = {}
        
        for p in platos_lista:
            sub = df_rec[df_rec['Plato'] == p]
            coste_total_materia = 0.0
            items_ing = []
            
            for _, r in sub.iterrows():
                ing = r['Ingrediente'].strip().upper()
                try: cant = float(r['Cantidad'] or 0.0)
                except: cant = 0.0
                ud = r['Unidad'].strip().upper()
                coste_ud, prov, rend, p_base = get_coste_unitario_ing(ing, ud)
                coste_ing = cant * coste_ud
                coste_total_materia += coste_ing
                items_ing.append({
                    "Ingrediente": ing,
                    "Cantidad": cant,
                    "Unidad": ud,
                    "Proveedor": prov,
                    "Coste_Unitario": coste_ud,
                    "Coste_Total": coste_ing
                })
                
            desglose_ingredientes[p] = items_ing
            
            # PVP venta
            pvp_venta = float(dict_pvp.get(p.strip().upper(), 11.50))
            pvp_neto = round(pvp_venta / 1.10, 2)  # 10% IVA hostelería
            margen_bruto = round(pvp_neto - coste_total_materia, 2)
            food_cost_pct = round((coste_total_materia / pvp_neto * 100), 1) if pvp_neto > 0 else 0.0
            margen_pct = round(100.0 - food_cost_pct, 1)
            
            # Semáforo de salud financiera
            if food_cost_pct <= 28.0:
                estado = "🟢 Óptimo (<28%)"
            elif food_cost_pct <= 35.0:
                estado = "🟡 Moderado (28-35%)"
            else:
                estado = "🔴 Alerta (>35%)"
                
            datos_platos.append({
                "Plato": p,
                "Coste_Materia": round(coste_total_materia, 2),
                "PVP": pvp_venta,
                "PVP_Neto": pvp_neto,
                "Margen_Bruto": margen_bruto,
                "Food_Cost_Pct": food_cost_pct,
                "Margen_Pct": margen_pct,
                "Estado": estado
            })
            
        df_kpis = pd.DataFrame(datos_platos)
        
        # 1. TARJETAS KPIS GENERALES
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("🍔 Platos en Carta", len(df_kpis))
        coste_medio = df_kpis["Coste_Materia"].mean() if not df_kpis.empty else 0.0
        c2.metric("💵 Coste Medio Ingredientes", f"{coste_medio:.2f} €")
        margen_medio = df_kpis["Margen_Bruto"].mean() if not df_kpis.empty else 0.0
        fc_medio = df_kpis["Food_Cost_Pct"].mean() if not df_kpis.empty else 0.0
        c3.metric("📈 Margen Bruto Medio", f"{margen_medio:.2f} €", f"Food Cost: {fc_medio:.1f}%", delta_color="inverse")
        alertas_cnt = len(df_kpis[df_kpis["Food_Cost_Pct"] > 32.0])
        c4.metric("⚠️ Platos en Alerta Margen", alertas_cnt, delta="Revisar PVP" if alertas_cnt > 0 else "Todo en rango", delta_color="inverse")
        
        st.divider()
        
        # PESTAÑAS DE VISUALIZACIÓN
        tab_tabla, tab_detalle, tab_simulador = st.tabs([
            "📊 Tabla General y Edición de PVP", 
            "🔍 Radiografía de Escandallo por Plato", 
            "🎛️ Simulador de Precios y Costes"
        ])
        
        with tab_tabla:
            st.write("💡 Modifica el **PVP** de cualquier plato directamente en la tabla y pulsa **Guardar Cambios de PVP** para actualizar tus márgenes:")
            
            df_editor_pvp = df_kpis[["Plato", "Coste_Materia", "PVP", "PVP_Neto", "Margen_Bruto", "Food_Cost_Pct", "Estado"]].copy()
            
            edicion_pvp = st.data_editor(
                df_editor_pvp,
                use_container_width=True,
                column_config={
                    "Plato": st.column_config.TextColumn("Plato de Venta", disabled=True),
                    "Coste_Materia": st.column_config.NumberColumn("Coste Materia Prima", format="%.2f €", disabled=True),
                    "PVP": st.column_config.NumberColumn("PVP Venta (IVA inc.)", format="%.2f €", min_value=0.0, step=0.10),
                    "PVP_Neto": st.column_config.NumberColumn("PVP Neto (s/IVA)", format="%.2f €", disabled=True),
                    "Margen_Bruto": st.column_config.NumberColumn("Margen (€)", format="%.2f €", disabled=True),
                    "Food_Cost_Pct": st.column_config.NumberColumn("Food Cost (%)", format="%.1f %%", disabled=True),
                    "Estado": st.column_config.TextColumn("Semáforo Rentabilidad", disabled=True)
                },
                key="editor_tabla_pvp"
            )
            
            if st.button("💾 Guardar Cambios de PVP en Carta", type="primary"):
                rows_save = []
                for _, r in edicion_pvp.iterrows():
                    rows_save.append({"Plato": r["Plato"], "PVP": f"{float(r['PVP']):.2f}"})
                pd.DataFrame(rows_save).to_csv(ARCHIVO_PRECIOS_VENTA, index=False, encoding='utf-8-sig')
                _sincronizar_archivos_nube(["Precios_Venta.csv"], "Actualizar Precios_Venta.csv desde panel")
                st.success("✅ ¡Precios de venta actualizados y sincronizados correctamente!")
                import time; time.sleep(0.6); st.rerun()
                
        with tab_detalle:
            col_sel1, col_sel2 = st.columns([2, 1])
            plato_sel = col_sel1.selectbox("Selecciona un plato para ver el desglose:", platos_lista, key="sel_plato_escandallo")
            
            if plato_sel in desglose_ingredientes:
                items_p = desglose_ingredientes[plato_sel]
                df_ing = pd.DataFrame(items_p)
                
                info_p = df_kpis[df_kpis["Plato"] == plato_sel].iloc[0]
                
                with col_sel2:
                    st.metric("Coste Total del Plato", f"{info_p['Coste_Materia']:.2f} €")
                    st.metric("Food Cost Actual", f"{info_p['Food_Cost_Pct']:.1f} %", info_p['Estado'])
                    
                if not df_ing.empty:
                    df_ing["% del Coste"] = (df_ing["Coste_Total"] / info_p["Coste_Materia"] * 100).round(1)
                    
                    st.subheader(f"📊 Desglose de Ingredientes: {plato_sel}")
                    
                    # Gráfico de barras de coste por ingrediente
                    chart_data = df_ing.set_index("Ingrediente")[["Coste_Total"]].rename(columns={"Coste_Total": "Coste (€)"})
                    st.bar_chart(chart_data)
                    
                    st.dataframe(
                        df_ing[["Ingrediente", "Cantidad", "Unidad", "Proveedor", "Coste_Unitario", "Coste_Total", "% del Coste"]],
                        use_container_width=True,
                        column_config={
                            "Coste_Unitario": st.column_config.NumberColumn("Coste Unit.", format="%.4f €"),
                            "Coste_Total": st.column_config.NumberColumn("Coste en Plato", format="%.2f €"),
                            "% del Coste": st.column_config.NumberColumn("% del Coste", format="%.1f %%")
                        }
                    )
                    
        with tab_simulador:
            st.subheader("🎛️ Simulador de Margen e Inflación")
            st.write("Evalúa cómo afecta a tu beneficio una subida de costes de proveedores o un cambio de precios en carta:")
            
            sim_col1, sim_col2 = st.columns(2)
            subida_costes = sim_col1.slider("Impacto de Inflación / Subida Proveedores (%):", min_value=0, max_value=40, value=5, step=1)
            ajuste_pvp = sim_col2.slider("Ajuste general en PVP de platos (€):", min_value=-2.0, max_value=3.0, value=0.5, step=0.10)
            
            df_sim = df_kpis.copy()
            df_sim["Coste_Simulado"] = (df_sim["Coste_Materia"] * (1 + subida_costes / 100.0)).round(2)
            df_sim["PVP_Simulado"] = (df_sim["PVP"] + ajuste_pvp).clip(lower=0.5).round(2)
            df_sim["PVP_Neto_Sim"] = (df_sim["PVP_Simulado"] / 1.10).round(2)
            df_sim["Margen_Sim"] = (df_sim["PVP_Neto_Sim"] - df_sim["Coste_Simulado"]).round(2)
            df_sim["Food_Cost_Sim"] = ((df_sim["Coste_Simulado"] / df_sim["PVP_Neto_Sim"]) * 100).round(1)
            
            m1, m2, m3 = st.columns(3)
            diff_margen = (df_sim["Margen_Sim"].mean() - df_kpis["Margen_Bruto"].mean())
            m1.metric("Margen Medio Simulado", f"{df_sim['Margen_Sim'].mean():.2f} €", f"{diff_margen:+.2f} €/plato")
            m2.metric("Food Cost Medio Simulado", f"{df_sim['Food_Cost_Sim'].mean():.1f} %")
            m3.metric("Beneficio Estimado por cada 1000 ventas", f"{(df_sim['Margen_Sim'].mean() * 1000):,.0f} €", f"{(diff_margen * 1000):+,.0f} €")
            
            st.dataframe(
                df_sim[["Plato", "Coste_Materia", "Coste_Simulado", "PVP", "PVP_Simulado", "Margen_Bruto", "Margen_Sim", "Food_Cost_Pct", "Food_Cost_Sim"]],
                use_container_width=True,
                column_config={
                    "Coste_Materia": st.column_config.NumberColumn("Coste Actual", format="%.2f €"),
                    "Coste_Simulado": st.column_config.NumberColumn("Coste Simulado", format="%.2f €"),
                    "PVP": st.column_config.NumberColumn("PVP Actual", format="%.2f €"),
                    "PVP_Simulado": st.column_config.NumberColumn("PVP Simulado", format="%.2f €"),
                    "Margen_Bruto": st.column_config.NumberColumn("Margen Actual", format="%.2f €"),
                    "Margen_Sim": st.column_config.NumberColumn("Margen Simulado", format="%.2f €"),
                    "Food_Cost_Pct": st.column_config.NumberColumn("FC Actual (%)", format="%.1f %%"),
                    "Food_Cost_Sim": st.column_config.NumberColumn("FC Simulado (%)", format="%.1f %%")
                }
            )
    else:
        st.warning("Faltan archivos de Recetas o Diccionario para calcular la rentabilidad.")

# ==========================================
# PESTAÑA 7: ASISTENTE DE COMPRAS Y PEDIDOS
# ==========================================
elif seccion_activa == "🛒 Asistente de Compras y Pedidos":
    st.subheader("🛒 Asistente Inteligente de Compras y Pedidos")
    st.markdown('<p style="color:#64748b; font-size:0.95rem; margin-top:-10px;">Detección automática de roturas, sugerencia de reposición según stock mínimo y generación instantánea de pedidos para WhatsApp.</p>', unsafe_allow_html=True)
    
    if os.path.isfile(ARCHIVO_STOCK) and os.path.isfile(ARCHIVO_EQUIVALENCIAS):
        df_stock_todos = pd.read_csv(ARCHIVO_STOCK, encoding='utf-8-sig', dtype=str).fillna("")
        df_eq = pd.read_csv(ARCHIVO_EQUIVALENCIAS, encoding='utf-8-sig', dtype=str).fillna("")
        
        # Cargar niveles mínimos
        if os.path.isfile(ARCHIVO_STOCK_MINIMO):
            df_minimos = pd.read_csv(ARCHIVO_STOCK_MINIMO, encoding='utf-8-sig', dtype=str).fillna("0.0")
        else:
            df_minimos = pd.DataFrame(columns=["Centro", "Producto_Maestro", "Stock_Minimo"])
            
        dict_minimos = {}
        for _, r in df_minimos.iterrows():
            c = r["Centro"].strip()
            m = r["Producto_Maestro"].strip().upper()
            try: dict_minimos[(c, m)] = float(r["Stock_Minimo"] or 0.0)
            except: dict_minimos[(c, m)] = 0.0
            
        # Diccionario de proveedor habitual y unidad de compra (priorizando tarifa unitaria real, nunca cajas ni ceros)
        info_proveedor = {}
        for m in df_eq["Producto_Maestro_Blitz"].dropna().astype(str).str.strip().str.upper().unique():
            if not m:
                continue
            res_p = resolver_tarifa_unitaria_equivalencia(df_eq, m)
            if res_p:
                info_proveedor[m] = {
                    "proveedor": res_p["proveedor"],
                    "ud_compra": res_p["ud_compra"],
                    "factor": 1.0 if res_p["factor"] == 1.0 else res_p["factor"],
                    "precio": res_p["precio_unit"]
                }
                
        # FILTROS (solo centros fijos con almacén)
        centros_con_almacen = [c for c in centros_blitz if "truck" not in c.lower() and "evento" not in c.lower()]
        f_col1, f_col2, f_col3 = st.columns([1.5, 1.5, 2])
        centro_pedido = f_col1.selectbox("📍 Centro para realizar el pedido:", centros_con_almacen, key="sel_centro_asistente_pedidos")
        
        todos_provs = sorted(list(set(df_eq["Proveedor"].dropna().unique())))
        filtro_prov = f_col2.selectbox("🏢 Filtrar por Proveedor:", ["(Todos los Proveedores)"] + todos_provs, key="filtro_prov_pedido")
        
        filtro_estado = f_col3.radio(
            "Ver:", 
            ["🔴 Solo artículos bajo mínimos (Sugeridos para pedir)", "📋 Ver inventario completo"], 
            index=0, 
            horizontal=True
        )
        
        # Filtrar stock del centro
        df_stock_c = df_stock_todos[df_stock_todos["Centro"] == centro_pedido].copy()
        
        filas_pedido = []
        for _, r in df_stock_c.iterrows():
            m = r["Producto_Maestro"].strip().upper()
            try: cant_stock = float(r["Cantidad_Stock"] or 0.0)
            except: cant_stock = 0.0
            ud_inv = r.get("Unidad_Inventario", "")
            
            s_min = dict_minimos.get((centro_pedido, m), 5.0)
            prov_data = info_proveedor.get(m, {"proveedor": "Varios", "ud_compra": ud_inv, "factor": 1.0, "precio": 0.0})
            
            # Filtro por proveedor si aplica
            if filtro_prov != "(Todos los Proveedores)":
                if prov_data["proveedor"].strip().lower() != filtro_prov.strip().lower():
                    continue
                    
            deficit = s_min - cant_stock
            bajo_minimos = (cant_stock <= s_min)
            
            if filtro_estado.startswith("🔴") and not bajo_minimos:
                continue
                
            # Cantidad sugerida
            if bajo_minimos:
                sugerida = max(1.0, round(deficit, 1))
            else:
                sugerida = 0.0
                
            estado_txt = "🔴 ROTURA CRÍTICA" if cant_stock <= 0 else ("🟡 BAJO MÍNIMOS" if bajo_minimos else "🟢 OK")
            
            filas_pedido.append({
                "Producto": m,
                "Proveedor": prov_data["proveedor"],
                "Stock_Actual": cant_stock,
                "Stock_Minimo": s_min,
                "Estado": estado_txt,
                "Cantidad_Pedir": sugerida,
                "Unidad_Compra": prov_data["ud_compra"],
                "Precio_Unit": prov_data["precio"],
                "Subtotal_Est": round(sugerida * prov_data["precio"], 2)
            })
            
        df_ped = pd.DataFrame(filas_pedido)
        
        if not df_ped.empty:
            # KPIS
            uds_pedir = df_ped[df_ped["Cantidad_Pedir"] > 0]
            k1, k2, k3 = st.columns(3)
            k1.metric("📦 Artículos para Pedir", len(uds_pedir))
            total_pedido_est = uds_pedir["Subtotal_Est"].sum()
            k2.metric("💰 Estimación Total Pedido", f"{total_pedido_est:,.2f} €")
            criticos = len(df_ped[df_ped["Stock_Actual"] <= 0])
            k3.metric("⚠️ Artículos Agotados (Stock 0)", criticos, delta="URGENTE" if criticos > 0 else "Normal", delta_color="inverse")
            
            st.divider()
            
            st.write("💡 Ajusta la columna **Cantidad a Pedir** y el **Stock Mínimo** deseado. Luego puedes generar el pedido para WhatsApp o guardar los mínimos:")
            
            editor_pedido = st.data_editor(
                df_ped,
                use_container_width=True,
                column_config={
                    "Producto": st.column_config.TextColumn("Producto Maestro", disabled=True),
                    "Proveedor": st.column_config.TextColumn("Proveedor", disabled=True),
                    "Stock_Actual": st.column_config.NumberColumn("Stock Actual", format="%.2f", disabled=True),
                    "Stock_Minimo": st.column_config.NumberColumn("Stock Mínimo Deseado", format="%.1f", min_value=0.0),
                    "Estado": st.column_config.TextColumn("Estado", disabled=True),
                    "Cantidad_Pedir": st.column_config.NumberColumn("Cantidad a Pedir", min_value=0.0, step=1.0),
                    "Unidad_Compra": st.column_config.TextColumn("Unidad Compra", disabled=True),
                    "Precio_Unit": st.column_config.NumberColumn("Precio Est. (€)", format="%.2f €", disabled=True),
                    "Subtotal_Est": st.column_config.NumberColumn("Subtotal (€)", format="%.2f €", disabled=True)
                },
                key="editor_tabla_pedidos"
            )
            
            col_b1, col_b2 = st.columns([1, 1])
            with col_b1:
                if st.button("💾 Guardar Ajustes de Stock Mínimo"):
                    # Actualizar memoria y guardar CSV
                    for _, r in editor_pedido.iterrows():
                        m = r["Producto"]
                        dict_minimos[(centro_pedido, m)] = float(r["Stock_Minimo"])
                    rows_out = [{"Centro": c, "Producto_Maestro": m, "Stock_Minimo": val} for (c, m), val in dict_minimos.items() if "truck" not in str(c).lower() and "evento" not in str(c).lower()]
                    pd.DataFrame(rows_out).to_csv(ARCHIVO_STOCK_MINIMO, index=False, encoding='utf-8-sig')
                    try:
                        from sync_repo import sync_file
                        sync_file("Stock_Minimo.csv", "Update: Guardar niveles de stock minimo desde panel")
                    except Exception:
                        pass
                    st.success("✅ ¡Niveles de stock mínimo guardados con éxito!")
                    import time; time.sleep(0.6); st.rerun()
                    
            st.divider()
            
            # GENERADOR DE MENSAJE PARA WHATSAPP
            st.subheader("📲 Generador de Pedido para WhatsApp")
            articulos_a_pedir = editor_pedido[editor_pedido["Cantidad_Pedir"] > 0]
            
            if not articulos_a_pedir.empty:
                prov_texto = filtro_prov if filtro_prov != "(Todos los Proveedores)" else "Proveedores Varios"
                fecha_actual = pd.Timestamp.now().strftime("%d/%m/%Y")
                
                lineas_articulos = []
                for _, r in articulos_a_pedir.iterrows():
                    cant = int(r['Cantidad_Pedir']) if float(r['Cantidad_Pedir']).is_integer() else r['Cantidad_Pedir']
                    lineas_articulos.append(f"• {cant} x {r['Producto']} ({r['Unidad_Compra']})")
                    
                total_ped_calculado = sum(float(r["Cantidad_Pedir"]) * float(r["Precio_Unit"]) for _, r in articulos_a_pedir.iterrows())
                
                texto_whatsapp = f"""🍔 *PEDIDO BLITZ FOOD*
📍 *Centro:* {centro_pedido}
📅 *Fecha:* {fecha_actual}
🏢 *Proveedor:* {prov_texto}
-------------------------------------
""" + "\n".join(lineas_articulos) + f"""
-------------------------------------
💰 *Total Estimado:* ~{total_ped_calculado:,.2f} €
🚚 *Entrega:* Por favor confirmar recepción de pedido.
¡Muchas gracias!"""

                st.write("Copia este texto y pégalo directamente en el chat con tu proveedor o comercial:")
                st.code(texto_whatsapp, language="markdown")
                
                import urllib.parse
                url_wa = f"https://api.whatsapp.com/send?text={urllib.parse.quote(texto_whatsapp)}"
                st.link_button("📲 Abrir y Enviar en WhatsApp Web", url_wa, type="primary")
            else:
                st.info("No hay artículos con cantidad a pedir superior a 0 en la tabla.")
        else:
            st.info(f"No hay artículos que coincidan con los filtros seleccionados para {centro_pedido}.")
    else:
        st.warning("Faltan archivos de Stock o Diccionario para generar pedidos.")

# ==========================================
# PESTAÑA 8: EVOLUCIÓN Y COMPARATIVA DE PRECIOS
# ==========================================
elif seccion_activa == "📈 Evolución y Comparativa de Precios":
    st.subheader("📈 Evolución y Comparativa de Precios de Compra")
    st.markdown('<p style="color:#64748b; font-size:0.95rem; margin-top:-10px;">Análisis de fluctuación de precios de materias primas en el tiempo y comparador de ahorro multiproveedor.</p>', unsafe_allow_html=True)
    
    if os.path.isfile(ARCHIVO_HISTORICO_PRECIOS) and os.path.isfile(ARCHIVO_EQUIVALENCIAS):
        df_hist = pd.read_csv(ARCHIVO_HISTORICO_PRECIOS, encoding='utf-8-sig').fillna("")
        df_eq = pd.read_csv(ARCHIVO_EQUIVALENCIAS, encoding='utf-8-sig').fillna("")
        
        df_hist["Precio"] = pd.to_numeric(df_hist["Precio"], errors='coerce').fillna(0.0)
        df_hist["Fecha"] = pd.to_datetime(df_hist["Fecha"], errors='coerce')
        df_hist = df_hist.sort_values(by="Fecha")
        # Filtrar únicamente a partir del 01/11/2026 (inicio del registro real de albaranes)
        df_hist = df_hist[df_hist["Fecha"] >= "2026-11-01"]
        
        tab_h1, tab_h2, tab_h3 = st.tabs([
            "📈 Curva de Precio por Producto",
            "⚖️ Radar de Ahorro Multiproveedor",
            "🏢 Catálogo y Tarifas por Proveedor"
        ])
        
        with tab_h1:
            st.write("Selecciona cualquier producto para ver su gráfica de precios y cómo le ha afectado la inflación:")
            
            maestros_hist = sorted(list(df_hist["Producto_Maestro"].dropna().unique()))
            col_m1, col_m2 = st.columns([2, 1])
            maestro_sel = col_m1.selectbox("Producto Maestro:", maestros_hist, key="sel_producto_historico")
            
            df_prod = df_hist[df_hist["Producto_Maestro"] == maestro_sel].copy()
            
            if not df_prod.empty:
                # Métricas
                p_actual = df_prod["Precio"].iloc[-1]
                p_min = df_prod["Precio"].min()
                p_max = df_prod["Precio"].max()
                p_inicial = df_prod["Precio"].iloc[0]
                
                var_pct = ((p_actual - p_inicial) / p_inicial * 100) if p_inicial > 0 else 0.0
                
                with col_m2:
                    delta_str = f"{var_pct:+.1f} %"
                    st.metric("Precio Actual", f"{p_actual:.2f} €", delta_str, delta_color="inverse")
                    
                m_c1, m_c2, m_c3 = st.columns(3)
                m_c1.metric("Precio Mínimo Histórico", f"{p_min:.2f} €")
                m_c2.metric("Precio Máximo Histórico", f"{p_max:.2f} €")
                m_c3.metric("Última Compra", df_prod["Fecha"].iloc[-1].strftime("%d/%m/%Y") if pd.notnull(df_prod["Fecha"].iloc[-1]) else "-")
                
                st.subheader(f"Evolución del precio: {maestro_sel}")
                
                # Selector de estilo para comparar Plotly vs Clásico
                col_tg1, col_tg2 = st.columns([2, 1])
                tipo_grafica = col_tg1.radio(
                    "Estilo de visualización:",
                    ["✨ Gráfica Interactiva Plotly", "📊 Gráfica Clásica Streamlit"],
                    horizontal=True,
                    key=f"tg_{maestro_sel}"
                )
                
                if "Plotly" in tipo_grafica:
                    try:
                        import plotly.express as px
                        
                        cols_custom = [c for c in ["Proveedor", "Sinonimo", "Centro"] if c in df_prod.columns]
                        fig = px.line(
                            df_prod,
                            x="Fecha",
                            y="Precio",
                            markers=True,
                            hover_data=cols_custom if cols_custom else None,
                            labels={"Precio": "Precio Unitario (€)", "Fecha": "Fecha Albarán"}
                        )
                        fig.update_traces(
                            line=dict(color="#2563eb", width=3),
                            marker=dict(size=9, color="#ef4444", symbol="circle")
                        )
                        fig.update_layout(
                            template="plotly_white",
                            hovermode="x unified",
                            margin=dict(l=10, r=10, t=20, b=20),
                            height=380
                        )
                        st.plotly_chart(fig, use_container_width=True)
                    except Exception as e:
                        chart_df = df_prod.set_index("Fecha")[["Precio"]]
                        st.line_chart(chart_df)
                else:
                    # Gráfica de línea clásica
                    chart_df = df_prod.set_index("Fecha")[["Precio"]]
                    st.line_chart(chart_df)
                
                st.write("📋 **Registro Histórico de Compras y Albaranes:**")
                df_prod_show = df_prod.copy()
                df_prod_show["Fecha"] = df_prod_show["Fecha"].dt.strftime("%d/%m/%Y")
                st.dataframe(
                    df_prod_show[["Fecha", "Proveedor", "Sinonimo", "Precio", "Unidad", "Centro"]],
                    use_container_width=True,
                    column_config={
                        "Precio": st.column_config.NumberColumn("Precio Pagado", format="%.2f €")
                    }
                )
                
        with tab_h2:
            st.subheader("⚖️ Comparador de Proveedores (¿Quién vende más barato?)")
            st.info("Compara el coste del mismo artículo entre diferentes proveedores para optimizar tus márgenes de compra.")
            
            # Buscar artículos con más de un proveedor válido (precio > 0) comparando unidad homogénea
            df_eq_val = df_eq.copy()
            df_eq_val["Precio_Actual"] = pd.to_numeric(df_eq_val["Precio_Actual"], errors='coerce').fillna(0.0)
            df_eq_pos = df_eq_val[df_eq_val["Precio_Actual"] > 0].copy()
            
            articulos_agrupados = df_eq_pos.groupby("Producto_Maestro_Blitz").filter(lambda x: len(x["Proveedor"].unique()) > 1)
            maestros_multi = sorted(list(articulos_agrupados["Producto_Maestro_Blitz"].dropna().unique()))
            
            if maestros_multi:
                sel_multi = st.selectbox("Selecciona un artículo con varios proveedores:", maestros_multi, key="sel_multi_proveedor")
                
                sub_raw = df_eq_pos[df_eq_pos["Producto_Maestro_Blitz"] == sel_multi].copy()
                filas_comp = []
                for prov_k, grp_p in sub_raw.groupby("Proveedor", sort=False):
                    res_comp = resolver_tarifa_unitaria_equivalencia(grp_p, sel_multi)
                    if res_comp and res_comp["precio_unit"] > 0:
                        filas_comp.append({
                            "Proveedor": prov_k,
                            "Sinonimo_Proveedor": grp_p.iloc[0].get("Sinonimo_Proveedor", ""),
                            "Precio_Actual": round(res_comp["precio_unit"], 4),
                            "Unidad_Compra": res_comp["ud_compra"],
                            "Rendimiento": res_comp["rendimiento"],
                            "Unidad_Receta": grp_p.iloc[0].get("Unidad_Receta", ""),
                        })
                sub_multi = pd.DataFrame(filas_comp)
                
                if not sub_multi.empty:
                    # Gráfico comparativo
                    st.bar_chart(sub_multi.set_index("Proveedor")[["Precio_Actual"]].rename(columns={"Precio_Actual": "Precio Actual (€)"}))
                    
                    # Tabla comparativa y cálculo de ahorro
                    p_menor = sub_multi["Precio_Actual"].min()
                    prov_menor = sub_multi[sub_multi["Precio_Actual"] == p_menor]["Proveedor"].iloc[0]
                    p_mayor = sub_multi["Precio_Actual"].max()
                    prov_mayor = sub_multi[sub_multi["Precio_Actual"] == p_mayor]["Proveedor"].iloc[0]
                    
                    ahorro_abs = p_mayor - p_menor
                    ahorro_pct = (ahorro_abs / p_mayor * 100) if p_mayor > 0 else 0.0
                    
                    if ahorro_abs > 0:
                        st.success(f"💡 **Oportunidad de Ahorro:** Comprando a **{prov_menor}** ({p_menor:.2f} €) en lugar de **{prov_mayor}** ({p_mayor:.2f} €) ahorras **{ahorro_abs:.2f} € por unidad ({ahorro_pct:.1f}%)**.")
                        
                    st.dataframe(
                        sub_multi[["Proveedor", "Sinonimo_Proveedor", "Precio_Actual", "Unidad_Compra", "Rendimiento", "Unidad_Receta"]],
                        use_container_width=True,
                        column_config={
                            "Precio_Actual": st.column_config.NumberColumn("Precio Actual", format="%.2f €")
                        }
                    )
            else:
                st.info("Actualmente tus productos están asignados a un único proveedor principal en el diccionario. Conforme agregues opciones de otros distribuidores para un mismo producto maestro, aparecerán automáticamente en esta comparativa.")
                
        with tab_h3:
            st.subheader("🏢 Catálogo y Tarifas Vigentes por Proveedor")
            provs_lista = sorted(list(df_eq["Proveedor"].dropna().unique()))
            prov_cat = st.selectbox("Selecciona un Distribuidor:", provs_lista, key="sel_catalogo_prov")
            
            sub_cat = df_eq[df_eq["Proveedor"] == prov_cat].copy()
            sub_cat["Precio_Actual"] = pd.to_numeric(sub_cat["Precio_Actual"], errors='coerce').fillna(0.0)
            
            k_c1, k_c2 = st.columns(2)
            k_c1.metric("Artículos Suministrados", len(sub_cat))
            k_c2.metric("Precio Medio de Catálogo", f"{sub_cat['Precio_Actual'].mean():.2f} €")
            
            st.dataframe(
                sub_cat[["Referencia_Blitz", "Producto_Maestro_Blitz", "Sinonimo_Proveedor", "Precio_Actual", "Unidad_Compra", "Factor_Multiplicador", "Unidad_Inventario"]],
                use_container_width=True,
                column_config={
                    "Referencia_Blitz": st.column_config.TextColumn("Ref."),
                    "Producto_Maestro_Blitz": st.column_config.TextColumn("Producto Maestro"),
                    "Sinonimo_Proveedor": st.column_config.TextColumn("Nombre en Albarán"),
                    "Precio_Actual": st.column_config.NumberColumn("Precio Tarifa (€)", format="%.2f €")
                }
            )
    else:
        st.warning("No se encontró el archivo de histórico de precios.")
