# -*- coding: utf-8 -*-
"""
MÓDULO: Validador de Facturas vs Albaranes (Perfil Facturación - Fase Piloto)
Blitz Burger / Blitz Food S.L.
"""

import os
import re
import csv
import io
import html
import time
import json
import hashlib
import ssl
import imaplib
import zipfile
import email
from email.header import decode_header
from email.utils import parsedate_to_datetime
import datetime
import unicodedata
try:
    import streamlit as st
except ImportError:
    st = None
try:
    import pandas as pd
except ImportError:
    pd = None
from PIL import Image, ImageOps

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CARPETA_ENTRADA_FACTURAS = os.path.join(BASE_DIR, "Entrada_Facturas")
ARCHIVO_COMPRAS_ALBARANES = os.path.join(BASE_DIR, "Registro_Albaranes_Compras.csv")
ARCHIVO_FACTURAS_VALIDADAS = os.path.join(BASE_DIR, "Registro_Facturas_Validadas.csv")
ARCHIVO_AUDITORIA_ALBARANES = os.path.join(BASE_DIR, "auditoria_completa_albaranes.json")
EXTENSIONES_FACTURA = (".pdf", ".png", ".jpg", ".jpeg", ".webp")
TOLERANCIA_EUROS = 0.05

os.makedirs(CARPETA_ENTRADA_FACTURAS, exist_ok=True)


def _norm_txt(texto):
    if not texto:
        return ""
    t = str(texto).strip().lower()
    t = unicodedata.normalize("NFD", t)
    t = "".join(c for c in t if unicodedata.category(c) != "Mn")
    t = re.sub(r"\b(s\.?a\.?u?\.?|s\.?l\.?u?\.?)\b", "", t)
    t = re.sub(r"[^\w\s]", "", t)
    return re.sub(r"\s+", " ", t).strip()


_MAPA_PROV = {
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
    "pacorosa": "La Vaca Rosa",
    "carnespacorosa": "La Vaca Rosa",
    "b05504725": "La Vaca Rosa",
    "aceites manzano": "Aceites Manzano",
    "manzano": "Aceites Manzano",
    "c05335": "Aceites Manzano",
    "c05341": "Aceites Manzano",
    "famosol": "Aceites Manzano",
    "cielo de boca": "Cielo de Boca",
    "coca cola": "Coca-Cola",
    "coca-cola": "Coca-Cola",
    "cocacola": "Coca-Cola",
    "andres marmol": "Andrés Mármol",
    "nicolas valero": "Nicolás y Valero",
    "nicolas y valero": "Nicolás y Valero",
    "riscales": "Riscales",
    "iris energia": "Iris Energía Eficiente",
    "iris energia eficiente": "Iris Energía Eficiente",
    "iberdrola": "Iberdrola",
    "galvez abogados": "Gálvez Abogados",
    "aguas de murcia": "Aguas de Murcia",
    "emuasa": "Aguas de Murcia",
    "avanta prevencion": "Avanta Prevención",
    "avanta prevencion integral": "Avanta Prevención",
    "avanta": "Avanta Prevención",
    "camarero 10": "Camarero 10",
    "camarero10": "Camarero 10",
    "digital restaurant": "Camarero 10",
    "b87965752": "Camarero 10",
    "b-87965752": "Camarero 10",
    "supra seguridad": "Supra Seguridad",
    "supra": "Supra Seguridad",
    "argot mediterraneo": "Argot Mediterráneo",
    "clinica veterinaria el carmen": "Clínica Veterinaria El Carmen",
    "ingeniatic": "Ingeniatic",
    "ubiot": "Ingeniatic",
    "telefonica": "Telefónica",
    "movistar": "Telefónica",
    "fernando mendez": "eifaro (Fernando Méndez)",
    "eifaro": "eifaro (Fernando Méndez)",
}

TOLERANCIAS_PROVEEDOR = {
    "La Vaca Rosa": 0.07,
}

PROVEEDORES_SIN_ALBARAN = {
    "iris energia eficiente",
    "iris energia",
    "iberdrola",
    "galvez abogados",
    "aguas de murcia",
    "emuasa",
    "avanta prevencion",
    "avanta",
    "camarero 10",
    "camarero10",
    "digital restaurant",
    "b87965752",
    "supra seguridad",
    "supra",
    "argot mediterraneo",
    "clinica veterinaria el carmen",
    "ingeniatic",
    "ubiot",
    "telefonica",
    "movistar",
    "fernando mendez",
    "eifaro",
}

_TIPO_GASTO_POR_PROVEEDOR = {
    "Iris Energía Eficiente": "Suministros",
    "Iberdrola": "Suministros",
    "Aguas de Murcia": "Suministros",
    "Gálvez Abogados": "Gasto fijo / Asesoría",
    "Avanta Prevención": "Personal / Prevención",
    "Camarero 10": "Suministros / Software TPV",
    "Supra Seguridad": "Suministros / Alarma",
    "Argot Mediterráneo": "Alquiler",
    "Clínica Veterinaria El Carmen": "Alquiler",
    "Ingeniatic": "Gasto fijo / Software",
    "Telefónica": "Suministros / Telefonía",
    "eifaro (Fernando Méndez)": "Marketing / Otros Fijos",
}

PROVEEDORES_MERCANCIA = {
    canon for canon in _MAPA_PROV.values()
    if _norm_txt(canon) not in PROVEEDORES_SIN_ALBARAN
}


def normalizar_proveedor_factura(nombre_crudo, cif_crudo=""):
    if not nombre_crudo and not cif_crudo:
        return "Varios"
    try:
        import modulo_proveedores as _mp
        res_dyn = _mp.resolver_proveedor_dinamico(nombre_crudo, cif_crudo=cif_crudo)
        if res_dyn:
            return res_dyn
    except Exception:
        pass
    if not nombre_crudo:
        return "Varios"
    n = _norm_txt(nombre_crudo)
    for k, canon in _MAPA_PROV.items():
        if k in n or n in k:
            return canon
    return str(nombre_crudo).strip()


def proveedores_equivalentes(prov_a, prov_b):
    a_can = _norm_txt(normalizar_proveedor_factura(prov_a))
    b_can = _norm_txt(normalizar_proveedor_factura(prov_b))
    if a_can and b_can and (
        a_can == b_can
        or (len(a_can) >= 4 and a_can in b_can)
        or (len(b_can) >= 4 and b_can in a_can)
    ):
        return True
    a_raw = _norm_txt(prov_a)
    b_raw = _norm_txt(prov_b)
    return bool(a_raw and b_raw and (a_raw in b_raw or b_raw in a_raw))


_ANOS_EXCLUIDOS = {"2024", "2025", "2026", "2027", "2028", "2029", "2030"}


def _parse_fecha_fac(valor):
    s = str(valor or "").strip()
    if not s:
        return None
    m = re.match(r"^(\d{1,4})[./-](\d{1,2})[./-](\d{1,4})$", s)
    if not m:
        return None
    a, b, c = m.groups()
    try:
        if len(a) == 4:
            return datetime.date(int(a), int(b), int(c))
        y = int(c)
        if y < 100:
            y += 2000
        return datetime.date(y, int(b), int(a))
    except ValueError:
        return None


def _ano_explicito_num(num_str):
    """Extrae el año explícito (2024..2030) si el código de factura/albarán lo incluye."""
    s = str(num_str or "").strip().lower()
    if not s:
        return None
    m4 = re.findall(r"(?:^|[^0-9])(202[4-9]|2030)(?:$|[^0-9])", s)
    if m4:
        return int(m4[-1])
    m2_sep = re.findall(r"[/-](2[4-9]|30)$", s)
    if m2_sep:
        return 2000 + int(m2_sep[-1])
    m2_pref = re.match(r"^[a-z]{0,3}(2[4-9]|30)[/-]", s)
    if m2_pref:
        return 2000 + int(m2_pref.group(1))
    return None


def _variantes_num(num_str):
    s = str(num_str or "").strip().lower()
    if not s:
        return set(), ""
    compact = re.sub(r"[^a-z0-9]", "", s)
    if compact in ("16785321", "16750420", "785321", "750420", "b75760785", "esb75760785", "1212"):
        return set(), ""
    variantes = set()
    if len(compact) >= 4:
        variantes.add(compact)
    # Quitar sufijo anual tipo '/26', '-26', '/2026' (ej. Morales MA-39256/26 <-> MA-39256)
    s_sin_ano = re.sub(r"[/-](?:20)?(?:2[4-9]|30)$", "", s).strip()
    if s_sin_ano and s_sin_ano != s:
        comp_sa = re.sub(r"[^a-z0-9]", "", s_sin_ano)
        if len(comp_sa) >= 4:
            variantes.add(comp_sa)
    # Aislar segmento final tras '/' para no confundir prefijos de tienda/serie (ej. Makro (016)0052 o OBRAMAT F0018)
    s_base = s_sin_ano or s
    partes_slash = [p.strip() for p in s_base.split("/") if p.strip()]
    seg_final = partes_slash[-1] if partes_slash else s_base
    comp_seg = re.sub(r"[^a-z0-9]", "", seg_final)
    if len(comp_seg) >= 4 and comp_seg not in _ANOS_EXCLUIDOS:
        variantes.add(comp_seg)
        sin_c_seg = comp_seg.lstrip("0")
        if len(sin_c_seg) >= 4 and sin_c_seg not in _ANOS_EXCLUIDOS:
            variantes.add(sin_c_seg)
        m_yr_pref = re.match(r"^(202[4-9]|2030)(\d{4,})$", comp_seg)
        if m_yr_pref:
            cola_num = m_yr_pref.group(2)
            variantes.add(cola_num)
            sin_c_cola = cola_num.lstrip("0")
            if len(sin_c_cola) >= 4 and sin_c_cola not in _ANOS_EXCLUIDOS:
                variantes.add(sin_c_cola)
    tokens = [re.sub(r"[^a-z0-9]", "", t) for t in re.split(r"[\s\-]+", seg_final) if t]
    tokens = [t for t in tokens if t and t not in _ANOS_EXCLUIDOS]
    if tokens:
        tok = tokens[-1]
        if len(tok) >= 4:
            variantes.add(tok)
            sin_c = tok.lstrip("0")
            if len(sin_c) >= 4 and sin_c not in _ANOS_EXCLUIDOS:
                variantes.add(sin_c)
    if len(compact) >= 5 and compact not in _ANOS_EXCLUIDOS:
        sin_c = compact.lstrip("0")
        if len(sin_c) >= 4 and sin_c not in _ANOS_EXCLUIDOS:
            variantes.add(sin_c)
    if len(compact) >= 7 and compact[0] in "123456789" and compact[1:].isdigit() and compact[1:].startswith("00"):
        variantes.add(compact[1:])
        sin_c2 = compact[1:].lstrip("0")
        if len(sin_c2) >= 4:
            variantes.add(sin_c2)
    return variantes, compact


def numeros_equivalentes(num_a, num_b):
    a_raw = str(num_a or "").strip().lower()
    b_raw = str(num_b or "").strip().lower()
    if not a_raw or not b_raw:
        return False
    ano_a = _ano_explicito_num(a_raw)
    ano_b = _ano_explicito_num(b_raw)
    if ano_a is not None and ano_b is not None and ano_a != ano_b:
        return False
    vars_a, comp_a = _variantes_num(a_raw)
    vars_b, comp_b = _variantes_num(b_raw)
    if not comp_a or not comp_b:
        return False
    if comp_a in _ANOS_EXCLUIDOS or comp_b in _ANOS_EXCLUIDOS:
        return a_raw == b_raw
    if a_raw == b_raw or (len(comp_a) >= 4 and comp_a == comp_b):
        return True
    # Soporte para numeraciones reiniciadas en 2027 desde 0/1 (ej. "1" vs "0001", "15" vs "0015", "MA-5" vs "MA-005")
    def _norm_bajo_f(s_in):
        s_t = re.sub(r"[/-](?:20)?(?:2[4-9]|3[0-5])$", "", s_in).strip()
        s_t = re.sub(r"^([a-z]{0,3})(?:20)?(?:2[4-9]|3[0-5])[/-]", r"\1", s_t).strip()
        c_t = re.sub(r"[^a-z0-9]", "", s_t)
        m_b = re.match(r"^([a-z]{0,3})0*(\d{1,4})$", c_t)
        return (m_b.group(1), m_b.group(2)) if m_b else (None, None)

    pref_a, dig_a = _norm_bajo_f(a_raw)
    pref_b, dig_b = _norm_bajo_f(b_raw)
    if dig_a and dig_b and dig_a == dig_b and pref_a == pref_b:
        return True
    return bool(vars_a & vars_b)


def _extraer_nums_de_notas(notas):
    txt = str(notas or "")
    hallados = []
    for m in re.finditer(r"(?:n[ºo°]:?\s*|alb\.?\s*|pv|alv|ma-|a26/)([a-z0-9\-/.,]{3,})", txt, re.IGNORECASE):
        full = m.group(0)
        part = m.group(1)
        for tok in (full, part):
            tok_c = tok.strip(".,;:()[] ")
            if len(tok_c) >= 4:
                hallados.append(tok_c)
    return hallados


def _indice_auditoria_secundarios():
    """Indexa números secundarios (y principales) por archivo/proveedor desde auditoria_completa_albaranes.json (O(N))."""
    por_archivo = {}
    por_prov_var = {}
    if not os.path.isfile(ARCHIVO_AUDITORIA_ALBARANES):
        return por_archivo, por_prov_var
    try:
        with open(ARCHIVO_AUDITORIA_ALBARANES, "r", encoding="utf-8") as f:
            data = json.load(f)
        for item in (data if isinstance(data, list) else []):
            nums = []
            for k in ("numero_albaran", "numero_secundario"):
                v = str(item.get(k, "") or "").strip()
                if v:
                    for tok in re.split(r"[,;]+", v):
                        ts = tok.strip()
                        if ts:
                            nums.append(ts)
            if not nums:
                continue
            arch = str(item.get("archivo", "") or "").strip()
            for a_part in arch.split("+"):
                ap = a_part.strip()
                if ap:
                    por_archivo.setdefault(ap, []).extend(nums)
            p_canon = _norm_txt(normalizar_proveedor_factura(item.get("proveedor", "") or ""))
            f_aud = str(item.get("fecha", "") or "").strip()
            if p_canon:
                bucket = por_prov_var.setdefault(p_canon, {})
                for na in nums:
                    vars_a, comp_a = _variantes_num(na)
                    keys_b = set(vars_a)
                    if comp_a:
                        keys_b.add(comp_a.lstrip("0") or comp_a)
                    for vk in keys_b:
                        bucket.setdefault(vk, []).append((na, f_aud, nums))
    except Exception:
        pass
    return por_archivo, por_prov_var


def cargar_albaranes_compras(ruta_csv=None):
    ruta = ruta_csv or ARCHIVO_COMPRAS_ALBARANES
    filas = []
    if not os.path.isfile(ruta):
        return filas
    aud_por_arch, aud_por_prov_var = _indice_auditoria_secundarios() if ruta == ARCHIVO_COMPRAS_ALBARANES else ({}, {})
    with open(ruta, "r", encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            try:
                bi = float(str(r.get("Base_Imponible", "0") or "0").replace(",", "."))
            except ValueError:
                bi = 0.0
            nums_extra = _extraer_nums_de_notas(r.get("Notas", ""))
            num_princ = str(r.get("Num_Albaran", "")).strip()
            if num_princ:
                nums_extra.insert(0, num_princ)
            prov_row = str(r.get("Proveedor", "")).strip()
            arch_row = str(r.get("Archivo", "")).strip()
            for a_part in arch_row.split("+"):
                ap = a_part.strip()
                if ap and ap in aud_por_arch:
                    nums_extra.extend(aud_por_arch[ap])
            if num_princ and aud_por_prov_var:
                p_canon_r = _norm_txt(normalizar_proveedor_factura(prov_row))
                bucket_r = aud_por_prov_var.get(p_canon_r) or {}
                vars_r, comp_r = _variantes_num(num_princ)
                keys_r = set(vars_r)
                if comp_r:
                    keys_r.add(comp_r.lstrip("0") or comp_r)
                ano_r_aud = _ano_fecha_str(r.get("Fecha", ""))
                for vk in keys_r:
                    for na, f_aud, nums_aud in bucket_r.get(vk, ()):
                        ano_aud_it = _ano_fecha_str(f_aud)
                        if ano_r_aud and ano_aud_it and ano_r_aud != ano_aud_it:
                            continue
                        if numeros_equivalentes(num_princ, na):
                            nums_extra.extend(nums_aud)
            # Deduplicar preservando orden
            nums_unicos = []
            for nx in nums_extra:
                if nx and nx not in nums_unicos:
                    nums_unicos.append(nx)
            notas_txt = str(r.get("Notas", ""))
            tiene_tachado = ("tachado" in notas_txt.lower()) or ("modificado albarán" in notas_txt.lower())
            filas.append({
                "id_albaran": str(r.get("Id_Albaran", "")).strip(),
                "fecha": str(r.get("Fecha", "")).strip(),
                "proveedor": prov_row,
                "centro": str(r.get("Centro", "")).strip(),
                "base_imponible": round(bi, 2),
                "semana": str(r.get("Semana_Operativa", "")).strip(),
                "archivo": arch_row,
                "num_albaran": num_princ,
                "numeros_busqueda": nums_unicos,
                "notas": notas_txt,
                "tiene_tachado": tiene_tachado,
            })
    return filas


def cargar_facturas_validadas(ruta_csv=None):
    ruta = ruta_csv or ARCHIVO_FACTURAS_VALIDADAS
    filas = []
    if not os.path.isfile(ruta):
        return filas
    with open(ruta, "r", encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            filas.append(dict(r))
    return filas


def _ano_fecha_str(fecha_str):
    s = str(fecha_str or "").strip()
    m = re.search(r"(20\d{2})", s)
    if m:
        return int(m.group(1))
    m2 = re.search(r"^\d{1,2}[./-]\d{1,2}[./-](\d{2})$", s)
    if m2:
        return 2000 + int(m2.group(1))
    return None


def _misma_factura_validada(prov_a, num_a, fecha_a, fv_dict):
    num_a_s = str(num_a or "").strip()
    num_b_s = str((fv_dict or {}).get("Num_Factura", "") or "").strip()
    if not num_a_s or not num_b_s:
        return False
    if not (proveedores_equivalentes(prov_a, fv_dict.get("Proveedor", "")) and numeros_equivalentes(num_a_s, num_b_s)):
        return False
    if _ano_explicito_num(num_a_s) is None and _ano_explicito_num(num_b_s) is None:
        ano_a = _ano_fecha_str(fecha_a)
        ano_b = _ano_fecha_str(fv_dict.get("Fecha_Factura", ""))
        if ano_a and ano_b and ano_a != ano_b:
            return False
    return True


def cruzar_factura_contra_albaranes(factura_ia, compras=None, validadas=None, tolerancia=TOLERANCIA_EUROS):
    """
    Cruza una factura extraída por IA contra Registro_Albaranes_Compras.csv.
    Principio 'cero falsos verdes': ante cualquier albarán faltante, diferencia > ±0,05 €
    o incidencia por tachado/conciliación previa, marca AMARILLO o ROJO.
    """
    if compras is None:
        compras = cargar_albaranes_compras()
    if validadas is None:
        validadas = cargar_facturas_validadas()

    try:
        import modulo_proveedores as _mp
        _reg_dyn = _mp.obtener_reglas_dinamicas()
    except Exception:
        _reg_dyn = {}

    cif_fac = str(factura_ia.get("cif_proveedor", "") or "").strip()
    prov_fac = normalizar_proveedor_factura(factura_ia.get("proveedor", ""), cif_crudo=cif_fac)
    num_fac = str(factura_ia.get("numero_factura", "") or "").strip()
    fecha_fac = str(factura_ia.get("fecha_factura", "") or "").strip()
    centro_fac = str(factura_ia.get("centro", "") or "").strip()
    _cf_low = _norm_txt(centro_fac)
    if "florencia" in _cf_low or "ronda sur" in _cf_low or "c05335" in _cf_low or re.search(r"\br\.?\s*s\.?\b", str(centro_fac or "").lower()):
        centro_fac = "Blitz Ronda Sur"
    elif "borbon" in _cf_low or "ortiz de zara" in _cf_low or "c05341" in _cf_low or re.search(r"\bj[\-.]?\s*b\.?\b", str(centro_fac or "").lower()):
        centro_fac = "Blitz Juan de Borbón"
    _c_def_dyn = (_reg_dyn.get("centro_defecto_map") or {}).get(prov_fac, "")
    if _c_def_dyn:
        if not centro_fac or centro_fac.lower() == "desconocido":
            centro_fac = _c_def_dyn
        elif _c_def_dyn == "General" and centro_fac not in ("Blitz Ronda Sur", "Blitz Juan de Borbón", "Eventos"):
            centro_fac = "General"

    _tol_dyn = (_reg_dyn.get("tolerancias_map") or {}).get(prov_fac)
    if _tol_dyn is not None and abs(tolerancia - TOLERANCIA_EUROS) < 1e-6:
        tol_eff = _tol_dyn
    else:
        tol_eff = TOLERANCIAS_PROVEEDOR.get(prov_fac, tolerancia) if abs(tolerancia - TOLERANCIA_EUROS) < 1e-6 else tolerancia

    es_abono = bool(factura_ia.get("es_abono", False))
    tipo_gasto = str(factura_ia.get("tipo_gasto", "") or "").strip()
    _prov_norm_sin = _norm_txt(prov_fac)
    _sin_dyn = _reg_dyn.get("sin_albaran_canons") or set()
    _merc_dyn = _reg_dyn.get("mercancia_canons") or set()
    if _prov_norm_sin in _sin_dyn:
        es_prov_fijo = True
        es_prov_mercancia = False
    elif _prov_norm_sin in _merc_dyn:
        es_prov_fijo = False
        es_prov_mercancia = True
    else:
        es_prov_fijo = (
            _prov_norm_sin in PROVEEDORES_SIN_ALBARAN
            or any(p in _prov_norm_sin for p in PROVEEDORES_SIN_ALBARAN)
        )
        es_prov_mercancia = prov_fac in PROVEEDORES_MERCANCIA
    es_sin_albaran = es_prov_fijo or (bool(factura_ia.get("sin_albaran", False)) and not es_prov_mercancia)

    try:
        bi_fac = round(float(factura_ia.get("base_imponible_total", 0.0) or 0.0), 2)
    except (ValueError, TypeError):
        bi_fac = 0.0
    try:
        tot_fac = round(float(factura_ia.get("total_factura", 0.0) or 0.0), 2)
    except (ValueError, TypeError):
        tot_fac = 0.0

    # Comprobar si la propia factura ya estaba validada previamente
    ya_validada = any(_misma_factura_validada(prov_fac, num_fac, fecha_fac, fv) for fv in validadas)

    # Caso especial: suministros / gastos fijos sin albarán asociado (ej. Iris Energía Eficiente)
    if es_sin_albaran and not es_abono and bi_fac > 0:
        if ya_validada:
            return {
                "proveedor": prov_fac,
                "numero_factura": num_fac,
                "fecha_factura": fecha_fac,
                "centro": centro_fac,
                "es_abono": False,
                "sin_albaran": True,
                "tipo_gasto": tipo_gasto or "Suministros / Gasto fijo",
                "base_imponible_factura": bi_fac,
                "total_factura": tot_fac,
                "base_albaranes_app": 0.0,
                "diferencia_total": 0.0,
                "semaforo": "ROJO",
                "motivos": [f"La factura Nº {num_fac} ya figuraba validada previamente en Registro_Facturas_Validadas.csv."],
                "detalles": [],
                "ids_conciliados": [],
                "resumen_albaranes": "Suministro / Gasto fijo sin albarán",
                "ya_validada": True,
            }
        _tipo_dyn_map = _reg_dyn.get("tipo_gasto_map") or {}
        etq_tipo = (
            tipo_gasto
            if (tipo_gasto and tipo_gasto.lower() != "mercancía" and tipo_gasto.lower() != "mercancia")
            else _tipo_dyn_map.get(prov_fac, _TIPO_GASTO_POR_PROVEEDOR.get(prov_fac, "Suministro / Gasto fijo"))
        )
        centro_azul = centro_fac or "Desconocido"
        _pn_deliv = _norm_txt(prov_fac)
        motivos_azul = [f"{etq_tipo} sin albarán asociado (no requiere cruce en Radar de Albaranes)."]
        if any(k in _pn_deliv for k in ("just eat", "justeat", "glovo", "uber eats", "ubereats", "uber portier")):
            motivos_azul.append("Comisión de plataforma delivery (ya calculada automáticamente sobre ventas en Beneficios; validarla aquí no la duplicará).")
        return {
            "proveedor": prov_fac,
            "numero_factura": num_fac,
            "fecha_factura": fecha_fac,
            "centro": centro_azul,
            "es_abono": False,
            "sin_albaran": True,
            "tipo_gasto": etq_tipo,
            "base_imponible_factura": bi_fac,
            "total_factura": tot_fac,
            "base_albaranes_app": 0.0,
            "diferencia_total": 0.0,
            "semaforo": "AZUL",
            "motivos": motivos_azul,
            "detalles": [{
                "Albarán Factura": "-",
                "Albarán App": "N/A (Sin albarán)",
                "Fecha": fecha_fac,
                "Base Factura (€)": bi_fac,
                "Base App (€)": 0.0,
                "Diferencia (€)": 0.0,
                "Centro App": centro_azul,
                "Estado": "🔵 Suministro / Gasto fijo sin albarán",
                "Notas / Incidencia": etq_tipo,
            }],
            "ids_conciliados": [],
            "resumen_albaranes": f"Suministro / Gasto fijo sin albarán · 📍 {centro_azul}",
            "ya_validada": False,
        }

    albs_in = [dict(a) for a in (factura_ia.get("albaranes_incluidos") or [])]
    num_alt_cab = str(factura_ia.get("numero_albaran_vinculado", "") or "").strip()
    # Si es factura directa 1-a-1 sin lista desglosada, construir línea única con nº factura / vinculado
    if not albs_in:
        albs_in = [{
            "num_albaran": num_alt_cab or num_fac,
            "num_alternativo": num_fac if num_alt_cab else "",
            "fecha": fecha_fac,
            "base_imponible": bi_fac,
        }]
    elif len(albs_in) == 1:
        # En facturas 1-a-1 (ej. La Vaca Rosa: Factura 1 007729 / Albarán 1-005658), aceptar ambos nº en el cruce
        extras_1 = [x for x in (albs_in[0].get("num_alternativo", ""), num_alt_cab, num_fac) if str(x or "").strip()]
        albs_in[0]["num_alternativo"] = extras_1

    albaranes_conciliados_prev = set()
    for fv in validadas:
        prov_fv = str(fv.get("Proveedor", "") or "").strip()
        if prov_fv and not proveedores_equivalentes(prov_fac, prov_fv):
            continue
        for tok in str(fv.get("Albaranes_Conciliados", "") or "").split(";"):
            t_clean = tok.strip()
            if t_clean:
                albaranes_conciliados_prev.add(t_clean.lower())

    detalles_cruce = []
    faltantes = 0
    tachados = 0
    reconciliados_duplicados = 0
    suma_bases_app = 0.0
    suma_bases_factura_lineas = 0.0
    ids_encontrados = []
    etiquetas_emparejados = []
    archivos_emparejados = []

    for alb in albs_in:
        n_alb = str(alb.get("num_albaran", "") or "").strip()
        raw_alt = alb.get("num_alternativo", "")
        if isinstance(raw_alt, (list, tuple, set)):
            lista_alt = [str(x or "").strip() for x in raw_alt if str(x or "").strip()]
        else:
            lista_alt = [str(raw_alt or "").strip()] if str(raw_alt or "").strip() else []
        try:
            bi_linea_fac = round(float(alb.get("base_imponible", 0.0) or 0.0), 2)
        except (ValueError, TypeError):
            bi_linea_fac = 0.0
        suma_bases_factura_lineas += bi_linea_fac

        match = None
        match_por_balance = False
        match_por_macanao = False
        dt_alb_ref = _parse_fecha_fac(alb.get("fecha") or fecha_fac)
        ano_alb_ref = dt_alb_ref.year if dt_alb_ref else _ano_fecha_str(alb.get("fecha") or fecha_fac)
        cands_exact = []
        cand_nums = [n for n in ([n_alb] + lista_alt) if n]
        for comp in compras:
            if comp["id_albaran"] in ids_encontrados:
                continue
            if not proveedores_equivalentes(prov_fac, comp["proveedor"]):
                continue
            if not any(numeros_equivalentes(c_n, comp_n) for c_n in cand_nums for comp_n in comp["numeros_busqueda"]):
                continue
            dt_comp = _parse_fecha_fac(comp.get("fecha"))
            ano_comp = dt_comp.year if dt_comp else _ano_fecha_str(comp.get("fecha"))
            if dt_alb_ref is not None and dt_comp is not None:
                dias_sep = abs((dt_alb_ref - dt_comp).days)
                if dt_alb_ref.year != dt_comp.year and dias_sep > 75:
                    continue
            elif ano_alb_ref is not None and ano_comp is not None and ano_alb_ref != ano_comp:
                continue
            cands_exact.append((comp, dt_comp))
        if cands_exact:
            cands_exact.sort(
                key=lambda item_c: (
                    1 if item_c[0]["id_albaran"].lower() in albaranes_conciliados_prev else 0,
                    abs((dt_alb_ref - item_c[1]).days) if (dt_alb_ref is not None and item_c[1] is not None) else 9999,
                    round(abs(item_c[0]["base_imponible"] - bi_linea_fac), 2),
                )
            )
            match = cands_exact[0][0]

        # Fallback controlado solo para filas antiguas de Balance semanal sin Nº de albarán (Octubre / Sem1 Nov)
        if match is None and bi_linea_fac > 0:
            dt_alb = _parse_fecha_fac(alb.get("fecha") or fecha_fac)
            cands_bal = []
            for comp in compras:
                if comp["num_albaran"] or comp["id_albaran"] in ids_encontrados:
                    continue
                if not proveedores_equivalentes(prov_fac, comp["proveedor"]):
                    continue
                if round(abs(comp["base_imponible"] - bi_linea_fac), 2) > tol_eff:
                    continue
                dt_c = _parse_fecha_fac(comp["fecha"])
                if dt_alb and dt_c:
                    dias_diff = (dt_c - dt_alb).days
                    # Las filas Balance semanal cierran en domingo (0..6 dias tras el albaran) o misma semana (±7)
                    if not (0 <= dias_diff <= 6):
                        if abs(dias_diff) > 7:
                            continue
                        # Descartar cierres de la semana anterior si la fecha del albaran es posterior al domingo
                        if dias_diff < 0 and ("bal" in comp["id_albaran"].lower() or "adj" in comp["id_albaran"].lower()):
                            continue
                cands_bal.append(comp)
            if len(cands_bal) == 1:
                match = cands_bal[0]
                match_por_balance = True
            elif len(cands_bal) > 1 and centro_fac:
                c_norm_f = _norm_txt(centro_fac)
                sub_c = [x for x in cands_bal if _norm_txt(x["centro"]) in c_norm_f or c_norm_f in _norm_txt(x["centro"])]
                if len(sub_c) == 1:
                    match = sub_c[0]
                    match_por_balance = True

        # Fallback controlado 1-a-1 para Macanao: su factura no cita el Nº de albarán previo (ej. 2026/A/3340 <-> Alb. 2026/3398)
        if match is None and prov_fac == "Macanao" and len(albs_in) == 1 and bi_linea_fac > 0:
            dt_ref = _parse_fecha_fac(alb.get("fecha") or fecha_fac)
            cands_mac = []
            for comp in compras:
                if not comp["id_albaran"] or comp["id_albaran"] in ids_encontrados:
                    continue
                if comp["id_albaran"].lower() in albaranes_conciliados_prev:
                    continue
                if not proveedores_equivalentes("Macanao", comp["proveedor"]):
                    continue
                if round(abs(comp["base_imponible"] - bi_linea_fac), 2) > tol_eff:
                    continue
                dt_c = _parse_fecha_fac(comp["fecha"])
                if dt_ref and dt_c:
                    dias_post = (dt_ref - dt_c).days
                    if not (-2 <= dias_post <= 30):
                        continue
                cands_mac.append(comp)
            if centro_fac and centro_fac.lower() != "desconocido":
                c_norm_m = _norm_txt(centro_fac)
                cands_mac = [
                    x for x in cands_mac
                    if _norm_txt(x["centro"]) in c_norm_m or c_norm_m in _norm_txt(x["centro"])
                ]
            if len(cands_mac) == 1:
                match = cands_mac[0]
                match_por_macanao = True

        if match is None:
            faltantes += 1
            detalles_cruce.append({
                "Albarán Factura": n_alb or "-",
                "Albarán App": "❌ No encontrado",
                "Fecha": str(alb.get("fecha", "") or fecha_fac),
                "Base Factura (€)": bi_linea_fac,
                "Base App (€)": 0.0,
                "Diferencia (€)": round(bi_linea_fac, 2),
                "Centro App": "-",
                "Estado": "🔴 No figura en Compras",
                "Notas / Incidencia": "Falta archivar en Radar de Albaranes",
            })
        else:
            ids_encontrados.append(match["id_albaran"] or match["num_albaran"])
            raw_arch_m = str(match.get("archivo") or "").strip()
            if raw_arch_m:
                partes_arch_m = [p.strip() for p in raw_arch_m.split("+") if p.strip()]
                for idx_pa, part_fn in enumerate(partes_arch_m):
                    archivos_emparejados.append({
                        "id_albaran": match["id_albaran"],
                        "num_albaran": match["num_albaran"] or match["id_albaran"],
                        "centro": match["centro"],
                        "archivo": part_fn,
                        "pagina": idx_pa + 1,
                        "total_paginas": len(partes_arch_m),
                    })
            etiq_app = f"Alb. {match['num_albaran']}" if match["num_albaran"] else f"Balance {match['id_albaran']}"
            if match.get("fecha"):
                etiq_app += f" ({match['fecha']})"
            etiquetas_emparejados.append(etiq_app)
            suma_bases_app += match["base_imponible"]
            diff_l = round(bi_linea_fac - match["base_imponible"], 2)
            incidencias_l = []
            if match["tiene_tachado"]:
                tachados += 1
                incidencias_l.append(f"Tachado/Modificado en entrega: {match['notas']}")
            if match_por_balance:
                incidencias_l.append(f"Cruce por Balance histórico sin Nº ({match['semana']}: {match['notas']})")
            if match_por_macanao:
                incidencias_l.append("Cruce 1-a-1 Macanao por Centro + Base exacta (factura sin Nº de albarán)")
            if (n_alb and n_alb.lower() in albaranes_conciliados_prev) or (match["id_albaran"].lower() in albaranes_conciliados_prev):
                reconciliados_duplicados += 1
                incidencias_l.append("Albarán ya conciliado en otra factura previa")

            if match["tiene_tachado"] and round(abs(diff_l), 2) > tol_eff:
                est_l = "🟡 Revisar abono / tachado"
            elif round(abs(diff_l), 2) > tol_eff:
                est_l = "🟡 Diferencia de importe"
                if match.get("notas") and not incidencias_l:
                    incidencias_l.append(match["notas"])
            elif incidencias_l and not ((match_por_balance or match_por_macanao) and len(incidencias_l) == 1):
                est_l = "🟡 Revisar incidencia"
            else:
                est_l = "🟢 Cuadra"

            detalles_cruce.append({
                "Albarán Factura": n_alb or match["num_albaran"],
                "Albarán App": f"{match['num_albaran'] or 'Balance'} ({match['id_albaran']})",
                "Fecha": match["fecha"] or str(alb.get("fecha", "") or fecha_fac),
                "Base Factura (€)": bi_linea_fac,
                "Base App (€)": match["base_imponible"],
                "Diferencia (€)": diff_l,
                "Centro App": match["centro"],
                "Estado": est_l,
                "Notas / Incidencia": " | ".join(incidencias_l) if incidencias_l else "OK",
            })

    suma_bases_app = round(suma_bases_app, 2)
    diff_total = round(bi_fac - suma_bases_app, 2)
    diff_lineas_vs_cab = round(bi_fac - suma_bases_factura_lineas, 2) if albs_in and bi_fac > 0 else 0.0

    # El centro al que pertenece la factura es el del albarán escaneado en ese centro
    centros_match = [d["Centro App"] for d in detalles_cruce if d.get("Centro App") and d["Centro App"] not in ("-", "Desconocido")]
    if centros_match and (not centro_fac or centro_fac.lower() == "desconocido"):
        unicos_c = list(dict.fromkeys(centros_match))
        centro_fac = unicos_c[0] if len(unicos_c) == 1 else " / ".join(unicos_c)

    motivos = []
    if ya_validada:
        motivos.append(f"La factura Nº {num_fac} ya figuraba validada previamente en Registro_Facturas_Validadas.csv.")
    if es_abono or bi_fac < 0:
        motivos.append("Documento de abono / rectificativa (requiere revisión antes de compensar).")
    if faltantes > 0:
        motivos.append(f"Faltan {faltantes} albarán(es) por registrar en Registro_Albaranes_Compras.csv.")
    if round(abs(diff_total), 2) > tol_eff:
        motivos.append(f"Descuadre total entre factura ({bi_fac:.2f} €) y albaranes app ({suma_bases_app:.2f} €): {diff_total:+.2f} €.")
    if round(abs(diff_lineas_vs_cab), 2) > 0.10 and len(albs_in) > 1:
        motivos.append(f"La suma de líneas ({suma_bases_factura_lineas:.2f} €) no coincide con la Base Total ({bi_fac:.2f} €).")
    if tachados > 0:
        motivos.append(f"Contiene {tachados} albarán(es) con líneas tachadas o no entregadas en la recepción.")
    if reconciliados_duplicados > 0:
        motivos.append("Algún albarán ya estaba marcado como conciliado en otra factura anterior.")

    if ya_validada or faltantes > 0 or (bi_fac <= 0 and not (es_abono and bi_fac < 0)):
        semaforo = "ROJO"
    elif es_abono or round(abs(diff_total), 2) > tol_eff or tachados > 0 or reconciliados_duplicados > 0 or (round(abs(diff_lineas_vs_cab), 2) > 0.10 and len(albs_in) > 1):
        semaforo = "AMARILLO"
    else:
        semaforo = "VERDE"

    if len(etiquetas_emparejados) == 0:
        resumen_albs = "Sin albarán emparejado"
    elif len(etiquetas_emparejados) == 1:
        resumen_albs = etiquetas_emparejados[0]
    else:
        resumen_albs = f"{len(etiquetas_emparejados)} Albs: " + ", ".join(etiquetas_emparejados[:3]) + ("..." if len(etiquetas_emparejados) > 3 else "")

    return {
        "proveedor": prov_fac,
        "numero_factura": num_fac,
        "fecha_factura": fecha_fac,
        "centro": centro_fac,
        "es_abono": es_abono,
        "base_imponible_factura": bi_fac,
        "total_factura": tot_fac,
        "base_albaranes_app": suma_bases_app,
        "diferencia_total": diff_total,
        "semaforo": semaforo,
        "motivos": motivos,
        "detalles": detalles_cruce,
        "ids_conciliados": ids_encontrados,
        "archivos_albaranes": archivos_emparejados,
        "resumen_albaranes": resumen_albs,
        "ya_validada": ya_validada,
    }


def guardar_factura_validada(res_cruce, archivo_nombre="", notas_extra="", ruta_csv=None):
    ruta = ruta_csv or ARCHIVO_FACTURAS_VALIDADAS
    cabecera = [
        "Id_Factura", "Fecha_Validacion", "Fecha_Factura", "Proveedor", "Centro",
        "Num_Factura", "Base_Imponible_Factura", "Total_Factura", "Base_Albaranes_App",
        "Diferencia", "Estado_Semaforo", "Albaranes_Conciliados", "Archivo", "Notas"
    ]
    filas = []
    if os.path.isfile(ruta) and os.path.getsize(ruta) > 0:
        with open(ruta, "r", newline="", encoding="utf-8-sig") as f:
            filas = list(csv.reader(f))
    if not filas:
        filas = [cabecera]

    prov_nuevo = str(res_cruce.get("proveedor", "") or "").strip()
    num_nuevo = str(res_cruce.get("numero_factura", "") or "").strip()
    fecha_nueva = str(res_cruce.get("fecha_factura", "") or "").strip()
    if len(filas) > 1 and prov_nuevo and num_nuevo:
        idx_id = filas[0].index("Id_Factura") if "Id_Factura" in filas[0] else 0
        idx_fecha = filas[0].index("Fecha_Factura") if "Fecha_Factura" in filas[0] else 2
        idx_prov = filas[0].index("Proveedor") if "Proveedor" in filas[0] else 3
        idx_num = filas[0].index("Num_Factura") if "Num_Factura" in filas[0] else 5
        for row_ex in filas[1:]:
            if len(row_ex) > max(idx_id, idx_prov, idx_num):
                row_fv_cmp = {
                    "Proveedor": row_ex[idx_prov],
                    "Num_Factura": row_ex[idx_num],
                    "Fecha_Factura": row_ex[idx_fecha] if len(row_ex) > idx_fecha else "",
                }
                if _misma_factura_validada(prov_nuevo, num_nuevo, fecha_nueva, row_fv_cmp):
                    return row_ex[idx_id]

    ahora = datetime.datetime.now()
    id_fac = f"FAC-{ahora.strftime('%y%m%d%H%M%S')}-{ahora.microsecond // 1000:03d}"
    conciliados_str = "; ".join(res_cruce.get("ids_conciliados") or [])
    filas.append([
        id_fac,
        ahora.strftime("%d/%m/%Y"),
        fecha_nueva,
        prov_nuevo,
        res_cruce.get("centro", ""),
        num_nuevo,
        f"{float(res_cruce.get('base_imponible_factura', 0.0)):.2f}",
        f"{float(res_cruce.get('total_factura', 0.0)):.2f}",
        f"{float(res_cruce.get('base_albaranes_app', 0.0)):.2f}",
        f"{float(res_cruce.get('diferencia_total', 0.0)):.2f}",
        res_cruce.get("semaforo", "VERDE"),
        conciliados_str,
        archivo_nombre,
        notas_extra or " | ".join(res_cruce.get("motivos") or []) or "Validación OK",
    ])
    with open(ruta, "w", newline="", encoding="utf-8-sig") as f:
        csv.writer(f).writerows(filas)
    return id_fac


def actualizar_factura_validada(id_factura, nuevo_centro=None, nuevas_notas=None, ruta_csv=None):
    """Actualiza Centro y/o Notas de una factura ya guardada en Registro_Facturas_Validadas.csv."""
    ruta = ruta_csv or ARCHIVO_FACTURAS_VALIDADAS
    id_obj = str(id_factura or "").strip()
    if not id_obj or not os.path.isfile(ruta) or os.path.getsize(ruta) == 0:
        return False
    with open(ruta, "r", newline="", encoding="utf-8-sig") as f:
        filas = list(csv.reader(f))
    if len(filas) <= 1:
        return False
    hdr = filas[0]
    idx_id = hdr.index("Id_Factura") if "Id_Factura" in hdr else 0
    idx_cen = hdr.index("Centro") if "Centro" in hdr else 4
    idx_not = hdr.index("Notas") if "Notas" in hdr else 13
    modificado = False
    for row in filas[1:]:
        if len(row) > idx_id and str(row[idx_id]).strip() == id_obj:
            while len(row) <= max(idx_cen, idx_not):
                row.append("")
            if nuevo_centro is not None:
                row[idx_cen] = str(nuevo_centro).strip()
            if nuevas_notas is not None:
                row[idx_not] = str(nuevas_notas).strip()
            modificado = True
            break
    if not modificado:
        return False
    with open(ruta, "w", newline="", encoding="utf-8-sig") as f:
        csv.writer(f).writerows(filas)
    return True


def eliminar_factura_validada(id_factura, ruta_csv=None):
    """Elimina por Id_Factura una fila errónea de Registro_Facturas_Validadas.csv."""
    ruta = ruta_csv or ARCHIVO_FACTURAS_VALIDADAS
    id_obj = str(id_factura or "").strip()
    if not id_obj or not os.path.isfile(ruta) or os.path.getsize(ruta) == 0:
        return False
    with open(ruta, "r", newline="", encoding="utf-8-sig") as f:
        filas = list(csv.reader(f))
    if len(filas) <= 1:
        return False
    hdr = filas[0]
    idx_id = hdr.index("Id_Factura") if "Id_Factura" in hdr else 0
    nuevas = [hdr] + [r for r in filas[1:] if not (len(r) > idx_id and str(r[idx_id]).strip() == id_obj)]
    if len(nuevas) == len(filas):
        return False
    with open(ruta, "w", newline="", encoding="utf-8-sig") as f:
        csv.writer(f).writerows(nuevas)
    return True


def _carpetas_candidatas_albaran(centro=""):
    """Ordena carpetas de entrada de GitHub según el centro del albarán para minimizar llamadas API."""
    c_low = str(centro or "").lower()
    todas = [
        "Entrada_Juan_Borbon",
        "Entrada_Ronda_Sur",
        "Entrada_FoodTruck_1",
        "Entrada_FoodTruck_2",
        "Albaranes_Pendientes",
    ]
    if "borb" in c_low:
        prefer = ["Entrada_Juan_Borbon", "Entrada_Ronda_Sur"]
    elif "ronda" in c_low:
        prefer = ["Entrada_Ronda_Sur", "Entrada_Juan_Borbon"]
    elif "event" in c_low or "food" in c_low:
        prefer = ["Entrada_FoodTruck_1", "Entrada_FoodTruck_2", "Entrada_Juan_Borbon", "Entrada_Ronda_Sur"]
    else:
        prefer = todas
    return list(dict.fromkeys(prefer + todas))


def _obtener_md5_esperado_albaran(nombre_archivo, num_albaran="", proveedor=""):
    """Busca el hash_md5 registrado en auditoria_completa_albaranes.json para un archivo individual."""
    nom = str(nombre_archivo or "").strip()
    if not nom or not os.path.isfile(ARCHIVO_AUDITORIA_ALBARANES):
        return ""
    nom_low = nom.lower()
    num_low = str(num_albaran or "").strip().lower()
    try:
        with open(ARCHIVO_AUDITORIA_ALBARANES, "r", encoding="utf-8") as f_a:
            data = json.load(f_a)
        if not isinstance(data, list):
            return ""
        candidatos = []
        for it in data:
            if not isinstance(it, dict):
                continue
            arch_it = str(it.get("archivo") or "").strip()
            h_it = str(it.get("hash_md5") or "").strip().lower()
            if not arch_it or not h_it or "+" in arch_it:
                continue
            if arch_it.lower() == nom_low:
                candidatos.append(it)
        if not candidatos:
            return ""
        if len(candidatos) == 1:
            return str(candidatos[0].get("hash_md5") or "").strip().lower()
        for it in candidatos:
            ok_prov = (not proveedor) or proveedores_equivalentes(proveedor, it.get("proveedor", ""))
            ok_num = (not num_low) or numeros_equivalentes(num_low, str(it.get("numero_albaran") or ""))
            if ok_prov and ok_num:
                return str(it.get("hash_md5") or "").strip().lower()
        for it in candidatos:
            if proveedor and proveedores_equivalentes(proveedor, it.get("proveedor", "")):
                return str(it.get("hash_md5") or "").strip().lower()
        return str(candidatos[0].get("hash_md5") or "").strip().lower()
    except Exception:
        return ""


def recuperar_archivo_albaran(nombre_archivo, centro="", expected_md5="", num_albaran="", proveedor=""):
    """
    Recupera los bytes de un albarán archivado (imagen o PDF):
    1) Busca en disco local (Albaranes_Procesados / Entrada_* / Albaranes_Descartados).
    2) Si no está en disco (ej. Streamlit Cloud) o su MD5 no coincide, rescata el blob exacto desde el historial de GitHub.
    Si se conoce hash_md5 en auditoria_completa_albaranes.json, NUNCA devuelve un archivo con huella distinta
    (evita colisiones de nombres Escaneado_YYYYMMDD-HHMM.jpg entre proveedores diferentes).
    Devuelve (bytes, origen_texto) o (None, motivo_texto).
    """
    nom = str(nombre_archivo or "").strip()
    if not nom:
        return None, ""

    md5_obj = str(expected_md5 or "").strip().lower() or _obtener_md5_esperado_albaran(
        nom, num_albaran=num_albaran, proveedor=proveedor
    )
    cache_key = (nom, md5_obj)

    cache_ss = {}
    try:
        if st is not None and hasattr(st, "session_state") and getattr(getattr(st, "runtime", None), "exists", lambda: False)():
            cache_ss = st.session_state.setdefault("_visor_albaranes_cache", {})
    except Exception:
        cache_ss = {}
    if cache_key in cache_ss:
        return cache_ss[cache_key]

    carpetas_loc = [
        "Albaranes_Procesados",
        "Entrada_Juan_Borbon",
        "Entrada_Ronda_Sur",
        "Entrada_FoodTruck_1",
        "Entrada_FoodTruck_2",
        "Albaranes_Pendientes",
        "Albaranes_Descartados",
    ]
    md5_mismatch_detectado = False
    for fld in carpetas_loc:
        p_loc = os.path.join(BASE_DIR, fld, nom)
        if os.path.isfile(p_loc):
            try:
                with open(p_loc, "rb") as f_b:
                    raw_loc = f_b.read()
                if md5_obj:
                    h_loc = hashlib.md5(raw_loc).hexdigest().lower()
                    if h_loc != md5_obj:
                        md5_mismatch_detectado = True
                        continue
                    res_loc = (raw_loc, f"Archivo local ({fld} · MD5 verificado)")
                else:
                    res_loc = (raw_loc, f"Archivo local ({fld})")
                cache_ss[cache_key] = res_loc
                return res_loc
            except Exception:
                pass

    try:
        import base64
        import urllib.parse
        import requests
        from sync_repo import REPO, headers
    except Exception:
        res_err = (None, f"MD5_MISMATCH:{md5_obj}" if md5_mismatch_detectado else "")
        return res_err

    if not headers or not headers.get("Authorization"):
        res_err = (None, f"MD5_MISMATCH:{md5_obj}" if md5_mismatch_detectado else "")
        return res_err

    for fld in _carpetas_candidatas_albaran(centro):
        path_gh = f"{fld}/{nom}"
        q_path = urllib.parse.quote(path_gh)
        try:
            r_c = requests.get(
                f"https://api.github.com/repos/{REPO}/commits?path={q_path}&per_page=15",
                headers=headers,
                timeout=10,
            )
            if r_c.status_code != 200:
                continue
            commits = r_c.json()
            if not isinstance(commits, list) or not commits:
                continue
            for c_info in commits:
                sha = str(c_info.get("sha") or "").strip()
                if not sha:
                    continue
                r_obj = requests.get(
                    f"https://api.github.com/repos/{REPO}/contents/{q_path}?ref={sha}",
                    headers=headers,
                    timeout=10,
                )
                if r_obj.status_code != 200:
                    continue
                d_obj = r_obj.json()
                raw_bytes = None
                if isinstance(d_obj, dict) and d_obj.get("content"):
                    raw_bytes = base64.b64decode(d_obj["content"])
                elif isinstance(d_obj, dict) and d_obj.get("download_url"):
                    r_dl = requests.get(d_obj["download_url"], headers=headers, timeout=15)
                    if r_dl.status_code == 200:
                        raw_bytes = r_dl.content
                if raw_bytes:
                    if md5_obj:
                        h_gh = hashlib.md5(raw_bytes).hexdigest().lower()
                        if h_gh != md5_obj:
                            md5_mismatch_detectado = True
                            continue
                        res_gh = (raw_bytes, f"Historial GitHub ({fld} · {sha[:7]} · MD5 verificado)")
                    else:
                        res_gh = (raw_bytes, f"Historial GitHub ({fld} · {sha[:7]})")
                    cache_ss[cache_key] = res_gh
                    return res_gh
        except Exception:
            continue

    res_fail = (None, f"MD5_MISMATCH:{md5_obj}" if md5_mismatch_detectado else "")
    cache_ss[cache_key] = res_fail
    return res_fail


def _render_visor_albaranes_cruce(res_cruce, compras=None):
    """Muestra al pulsar las fotos o páginas PDF del albarán o albaranes emparejados."""
    arch_items = list(res_cruce.get("archivos_albaranes") or [])
    if not arch_items and res_cruce.get("ids_conciliados"):
        if compras is None:
            compras = cargar_albaranes_compras()
        by_id = {c["id_albaran"]: c for c in compras if c.get("id_albaran")}
        for id_c in res_cruce.get("ids_conciliados") or []:
            c_row = by_id.get(id_c)
            if c_row and c_row.get("archivo"):
                partes = [p.strip() for p in str(c_row["archivo"]).split("+") if p.strip()]
                for idx_p, part_fn in enumerate(partes):
                    arch_items.append({
                        "id_albaran": c_row["id_albaran"],
                        "num_albaran": c_row["num_albaran"] or c_row["id_albaran"],
                        "centro": c_row["centro"],
                        "archivo": part_fn,
                        "pagina": idx_p + 1,
                        "total_paginas": len(partes),
                    })

    if not arch_items:
        st.info("ℹ️ Este apunte procede de una carga histórica de Balance Excel sin foto/PDF asociado.")
        return

    for idx_it, it in enumerate(arch_items):
        nom_f = it.get("archivo", "")
        pag_txt = f" · Pág {it['pagina']}/{it['total_paginas']}" if it.get("total_paginas", 1) > 1 else ""
        etiq = f"Alb. {it.get('num_albaran') or it.get('id_albaran')} ({it.get('centro') or '-'}){pag_txt} — `{nom_f}`"
        with st.spinner(f"Cargando imagen de {nom_f}..."):
            raw_b, origen = recuperar_archivo_albaran(
                nom_f,
                centro=it.get("centro", ""),
                num_albaran=it.get("num_albaran", ""),
                proveedor=res_cruce.get("proveedor", ""),
            )
        if not raw_b:
            if str(origen or "").startswith("MD5_MISMATCH:"):
                st.error(f"🛡️ Se encontró un archivo llamado `{nom_f}`, pero su huella MD5 no coincide con el albarán registrado (`{it.get('num_albaran') or it.get('id_albaran')}`). Se ha ocultado para evitar mostrar un documento de otro proveedor.")
            else:
                st.warning(f"⚠️ No se pudo localizar la imagen `{nom_f}` ni en disco ni en el historial de GitHub.")
            continue
        st.caption(f"📄 {etiq} · Origen: {origen}")
        if nom_f.lower().endswith(".pdf"):
            try:
                import fitz
                doc = fitz.open(stream=raw_b, filetype="pdf")
                for p_i, page in enumerate(doc):
                    pix = page.get_pixmap(dpi=150)
                    st.image(pix.tobytes("png"), caption=f"{nom_f} (Pág. {p_i + 1}/{len(doc)})", use_container_width=True)
            except Exception as e_pdf:
                st.warning(f"No se pudo renderizar el PDF `{nom_f}`: {e_pdf}")
            st.download_button(
                f"⬇️ Descargar {nom_f}",
                data=raw_b,
                file_name=nom_f,
                mime="application/pdf",
                key=f"dl_alb_{res_cruce.get('numero_factura')}_{idx_it}_{nom_f}",
            )
        else:
            try:
                img = ImageOps.exif_transpose(Image.open(io.BytesIO(raw_b)))
                st.image(img, use_container_width=True)
            except Exception:
                st.image(raw_b, use_container_width=True)


def _obtener_api_key():
    try:
        if st is not None and hasattr(st, "secrets") and "GEMINI_API_KEY" in st.secrets:
            k = str(st.secrets["GEMINI_API_KEY"]).strip()
            if k and k != "TU_CLAVE_API_AQUI":
                return k
    except Exception:
        pass
    sec_file = os.path.join(BASE_DIR, ".streamlit", "secrets.toml")
    if os.path.isfile(sec_file):
        try:
            with open(sec_file, "r", encoding="utf-8") as f:
                m = re.search(r'GEMINI_API_KEY\s*=\s*"([^"]+)"', f.read())
                if m:
                    return m.group(1).strip()
        except Exception:
            pass
    return ""


def _enriquecer_con_texto_pdf(items, texto_pdf):
    """Refuerza proveedor/centro con pistas deterministas cuando el PDF trae texto seleccionable."""
    if not isinstance(texto_pdf, str) or not texto_pdf.strip():
        return items
    up = texto_pdf.upper()
    for it in (items or []):
        if not isinstance(it, dict):
            continue
        if "CARNESPACOROSA" in up or "B-05504725" in up or "B05504725" in up:
            it["proveedor"] = "La Vaca Rosa"
            it["sin_albaran"] = False
            nf_cur = re.sub(r"[^0-9]", "", str(it.get("numero_factura") or ""))
            if not nf_cur or nf_cur == "1212" or len(nf_cur) <= 4:
                zona_cab = texto_pdf.split("Albarán:")[0].split("ALBARAN:")[0]
                m_vr_fac = re.search(r"(?m)^\s*(1[\s\-]\d{5,7})\s*$", zona_cab)
                if m_vr_fac:
                    it["numero_factura"] = re.sub(r"\s+", "-", m_vr_fac.group(1).strip())
        elif "25L.FAMOSOL" in up or "0325005" in up or "C05335" in up or "C05341" in up:
            it["proveedor"] = "Aceites Manzano"
            it["sin_albaran"] = False
        elif "MACANAO" in up:
            it["proveedor"] = "Macanao"
            it["sin_albaran"] = False
        elif "MAKRO" in up or "A-28/647451" in up or "A28647451" in up:
            it["proveedor"] = "Makro"
            it["sin_albaran"] = False
            pedidos_mk = list(dict.fromkeys(re.findall(r"N[ÚU]MERO\s+DE\s+PEDIDO\s+([0-9]+-[0-9]{6,})", up)))
            if len(pedidos_mk) == 1:
                ped_real = pedidos_mk[0]
                it["numero_albaran_vinculado"] = ped_real
                albs_mk = it.get("albaranes_incluidos")
                if isinstance(albs_mk, list) and len(albs_mk) == 1 and isinstance(albs_mk[0], dict):
                    n_cur = str(albs_mk[0].get("num_albaran") or "").strip()
                    if not n_cur or not re.match(r"^\d+-\d{6,}$", n_cur) or n_cur.startswith("052-"):
                        albs_mk[0]["num_albaran"] = ped_real
        elif any(k in up for k in ("CAMARERO 10", "CAMARERO10", "DIGITAL RESTAURANT", "B-87965752", "B87965752")):
            it["proveedor"] = "Camarero 10"
            it["sin_albaran"] = True
            it["tipo_gasto"] = "Suministros / Software TPV"
        else:
            try:
                import modulo_proveedores as _mp
                _prov_pdf_dyn = _mp.resolver_proveedor_dinamico(it.get("proveedor", ""), it.get("cif_proveedor", ""), texto_pdf)
                if _prov_pdf_dyn:
                    it["proveedor"] = _prov_pdf_dyn
            except Exception:
                pass
        c_act = str(it.get("centro") or "").strip()
        if not c_act or c_act.lower() == "desconocido":
            has_rs = any(k in up for k in ("FLORENCIA", "RONDA SUR", "(R.S)", "C05335", "968517693"))
            has_jb = any(k in up for k in ("BORBON", "BORBÓN", "ORTIZ DE ZARA", "(J-B)", "C05341", "968514598"))
            if has_rs and not has_jb:
                it["centro"] = "Blitz Ronda Sur"
            elif has_jb and not has_rs:
                it["centro"] = "Blitz Juan de Borbón"
            else:
                p_canon = normalizar_proveedor_factura(it.get("proveedor", ""), cif_crudo=it.get("cif_proveedor", ""))
                try:
                    import modulo_proveedores as _mp
                    _cdef_pdf = (_mp.obtener_reglas_dinamicas().get("centro_defecto_map") or {}).get(p_canon, "")
                except Exception:
                    _cdef_pdf = ""
                if _cdef_pdf:
                    it["centro"] = _cdef_pdf
                elif p_canon in ("Gálvez Abogados", "Avanta Prevención", "Ingeniatic", "eifaro (Fernando Méndez)") or (
                    p_canon == "Telefónica"
                    and any(
                        tok_tel in up
                        for tok_tel in ("PLAN CORPORATIVO", "EXTENSIONES MOVILES", "EXTENSIONES MÓVILES", "626506194", "630408511", "690315864")
                    )
                ):
                    it["centro"] = "General"
    return items


def _analizar_factura_ia(raw_bytes, nombre_archivo, api_key):
    from google import genai
    from google.genai import types
    import io

    client = genai.Client(api_key=api_key)
    prompt = """Eres un auditor contable de hostelería (Blitz Food S.L.). Analiza esta FACTURA o RELACIÓN DE ALBARANES en PDF/imagen con máxima precisión matemática.
Puede ser:
1) Factura directa 1 a 1 (ej. La Vaca Rosa, Makro, Coca-Cola) donde figura 1 número de factura y/o 1 número de albarán vinculado.
2) Factura quincenal o mensual con varios albaranes desglosados (ej. Cielo de Boca, Pedro Díaz, Riscales, Jasa/Joaquín Ayora, Morales).
3) Abono o factura rectificativa (importes negativos -> "es_abono": true).
4) PDF multipágina con VARIAS facturas independientes juntas dentro del mismo PDF: en ese caso devuelve un ARRAY JSON `[ { ... }, { ... } ]` con una entrada por factura. Si es una sola factura, devuelve un objeto JSON `{ ... }`.

Estructura exacta de cada factura (sin texto alrededor):
{
  "proveedor": "Nombre oficial del proveedor (no Blitz Food)",
  "cif_proveedor": "CIF/NIF del proveedor emisor (NUNCA B75760785 que es del cliente Blitz Food)",
  "numero_factura": "Número COMPLETO de factura (con serie/prefijo)",
  "numero_albaran_vinculado": "Si solo hay 1 albarán vinculado en cabecera/cuerpo (ej. 1-005608, A26/26958 o MA-41150), ponlo aquí; si hay varios desglosados en lista, pon ''",
  "fecha_factura": "DD/MM/AAAA",
  "centro": "Blitz Juan de Borbón / Blitz Ronda Sur / Eventos / General / Desconocido",
  "es_abono": false,
  "sin_albaran": false,
  "tipo_gasto": "Mercancía",
  "base_imponible_total": 0.00,
  "cuota_iva": 0.00,
  "total_factura": 0.00,
  "albaranes_incluidos": [
    {"num_albaran": "Ej. MA-41150 o A26/52234", "fecha": "DD/MM/AAAA", "base_imponible": 0.00}
  ]
}
REGLAS:
- Si la factura agrupa varios albaranes/entregas, pon TODOS y cada uno en "albaranes_incluidos" con su Base Imponible neta (sin IVA).
- REGLA MORALES: En facturas de MORALES (Servicio Integral de Alimentación), justo encima de la descripción de los artículos aparece la línea "Operación del día XX" (o fecha) junto con su número de albarán correspondiente (ej. MA-41150, MA-40281, CA-66628, A-36399). Pon SIEMPRE ese número de albarán en "albaranes_incluidos" (y en "numero_albaran_vinculado" si solo hay uno) con su base imponible neta.
- REGLA LUCAS CABALLERO SL: El "numero_factura" se forma con SERIE/FACTURA (ej. 26/8378 o 26/8377), NUNCA uses el código de CLIENTE (430005427). En facturas resumen con varios albaranes (ej. 10.035, 10.300, 10.829), cada bloque de albarán empieza con su Nº de albarán/fecha y suele acabar en la línea 'GENERICO' o al empezar el siguiente albarán. Suma EXACTAMENTE la columna IMPORTE neto (sin IVA) de las filas de cada albarán sin mezclar artículos entre albaranes distintos ni usar el total con IVA, comprobando que la suma de sus bases imponibles cuadre exactamente con "base_imponible_total".
- REGLA NICOLÁS Y VALERO: El albarán figura dentro de Descripción como "Alb.: A26/67.530 (03/11/2026)" o "Alb.: C26/3.433". Al pie suelen sumar 1,82 € + IVA por embalajes/logística/punto verde en "Base Imponible" (ej. 120,40 + 1,82 = 122,22 €): usa la Base Imponible final del cuadro inferior como base del albarán si solo hay 1 albarán. "PASEO FLORENCIA" es Blitz Ronda Sur y "ORTIZ DE ZARATE" es Blitz Juan de Borbón.
- REGLA LA VACA ROSA: Si aparece carnespacorosa.com o C.I.F. B-05504725, pon SIEMPRE "proveedor": "La Vaca Rosa" (un único nombre). El "numero_factura" real es el código largo tipo "1 007960" o "1-007960" (NUNCA uses el código de cliente "1212" junto a B75760785).
- REGLA MAKRO: El "numero_albaran_vinculado" (y "num_albaran" en "albaranes_incluidos") es SIEMPRE el código que aparece tras "*** Número de pedido" (ej. 9-263250569 o 9-265686909); NUNCA pongas el código entre paréntesis de la cabecera tipo (052-230846) ni 016/608.
- REGLA MACANAO: Comercializadora Macanao S.L. (proveedor "Macanao") es proveedor de alimentación y SÍ lleva albarán (pon SIEMPRE "sin_albaran": false y "tipo_gasto": "Mercancía", NUNCA lo marques como gasto fijo). Sus facturas (ej. 2026/A/3340, 2026/A/3341) NO imprimen el número de albarán previo (ej. 2026/3398, 2026/3399); pon "albaranes_incluidos": [] si no figura albarán. En cabecera suele aparecer "FLORENCIA" -> "centro": "Blitz Ronda Sur" o "BORBON" -> "centro": "Blitz Juan de Borbón".
- REGLA ACEITES MANZANO: El nombre "Aceites Manzano" suele ir en logo gráfico y no en texto; si aparece el artículo "25L.FAMOSOL" / código "0325005" o cliente "C05335" / "C05341", pon SIEMPRE "proveedor": "Aceites Manzano". Si dice "(R.S)" o "C05335", pon "centro": "Blitz Ronda Sur"; si dice "(J-B)" o "C05341", pon "centro": "Blitz Juan de Borbón". Extrae cada bloque "ALBARAN Nº XXXXX FECHA DD/MM/AAAA" dentro de "albaranes_incluidos" con su importe base neto exacto (ej. 119.25 o 79.50) e ignora el valor "10,000" junto a "COSTE PUNTO VERDE:".
- REGLA SUMINISTROS Y GASTOS FIJOS SIN ALBARÁN: Si la factura es de suministro energético/agua/telecomunicaciones/prevención/asesoría/alquiler/servicio fijo (ej. Iris Energía Eficiente, Iberdrola, Aguas de Murcia / Emuasa, Gálvez Abogados, Avanta Prevención Integral, gas, luz, agua, teléfono, reconocimientos médicos) que nunca lleva albarán de entrega de mercancía, pon "sin_albaran": true, "tipo_gasto": "Suministros" (o "Gasto fijo / Asesoría" si es asesoría/abogados, o "Personal / Prevención" si es prevención/reconocimientos médicos, o "Gasto fijo") y deja "albaranes_incluidos": []. Asigna "centro": "Blitz Juan de Borbón" si aparece "ORTIZ DE ZARA" / "ORTIZ DE ZARATE" / "JUAN DE BORBON" en punto de suministro o entrega, "Blitz Ronda Sur" si aparece "PASEO FLORENCIA" / "RONDA SUR", y "General" si viene solo a la sede social BLITZ FOOD S.L. (Avda. Tierno Galván 7 / Edif. Limcamar) sin especificar local.
- Nunca pongas el CIF B75760785 ni el código de cliente Makro 16/785321 como número de albarán."""

    ext = os.path.splitext(nombre_archivo.lower())[1]
    parte_o_texto = None
    if ext == ".pdf":
        # Si es un PDF digital con texto seleccionable (Morales, Jasa, Cielo de Boca, Pedro Diaz, Makro...),
        # enviar el texto pagina por pagina ahorra ~95% de tokens y evita errores 503/timeout en lotes de 10+ hojas.
        try:
            import fitz
            doc = fitz.open(stream=raw_bytes, filetype="pdf")
            textos_pag = []
            for idx_p, pag in enumerate(doc):
                t_p = (pag.get_text("text") or "").strip()
                if t_p:
                    textos_pag.append(f"=== PÁGINA {idx_p + 1} ===\n{t_p}")
            if doc.page_count > 0 and len(textos_pag) >= max(1, int(doc.page_count * 0.7)) and sum(len(x) for x in textos_pag) >= 120 * doc.page_count:
                parte_o_texto = "\n\n".join(textos_pag)
        except Exception:
            parte_o_texto = None
        if parte_o_texto is None:
            parte_o_texto = types.Part.from_bytes(data=raw_bytes, mime_type="application/pdf")
    else:
        img = Image.open(io.BytesIO(raw_bytes))
        try:
            img = ImageOps.exif_transpose(img)
        except Exception:
            pass
        if img.mode not in ("RGB", "L"):
            img = img.convert("RGB")
        img.thumbnail((2200, 2200), Image.Resampling.LANCZOS)
        parte_o_texto = img

    modelos = [
        "gemini-3.5-flash-lite",
        "gemini-3-flash-preview",
        "gemini-3.6-flash",
        "gemini-3.5-flash",
        "gemini-3.1-flash-lite",
        "gemini-3.8-flash",
        "gemini-3.7-flash",
        "gemini-2.5-flash",
        "gemini-2.5-flash-lite",
    ]
    import time
    ultimo_err = None
    for mod in modelos:
        for intento in range(2):
            try:
                resp = client.models.generate_content(model=mod, contents=[prompt, parte_o_texto])
                txt = (resp.text or "").strip()
                txt_clean = re.sub(r"^```(?:json)?\s*|\s*```$", "", txt, flags=re.IGNORECASE | re.DOTALL).strip()
                parsed_raw = None
                try:
                    parsed_raw = json.loads(txt_clean)
                except Exception:
                    dec = json.JSONDecoder()
                    for pos_j, ch_j in enumerate(txt_clean):
                        if ch_j in "{[":
                            try:
                                parsed_raw, _ = dec.raw_decode(txt_clean, pos_j)
                                break
                            except Exception:
                                continue
                if isinstance(parsed_raw, list) and parsed_raw:
                    return _enriquecer_con_texto_pdf(parsed_raw, parte_o_texto)
                if isinstance(parsed_raw, dict) and parsed_raw:
                    return _enriquecer_con_texto_pdf([parsed_raw], parte_o_texto)
                m_arr = re.search(r"\[.*\]", txt_clean, re.DOTALL)
                m_obj = re.search(r"\{.*\}", txt_clean, re.DOTALL)
                if m_arr and txt_clean.lstrip().startswith("["):
                    parsed = json.loads(m_arr.group(0))
                    if isinstance(parsed, list) and parsed:
                        return _enriquecer_con_texto_pdf(parsed, parte_o_texto)
                if m_obj:
                    parsed_obj = json.loads(m_obj.group(0))
                    res_list = parsed_obj if isinstance(parsed_obj, list) else [parsed_obj]
                    return _enriquecer_con_texto_pdf(res_list, parte_o_texto)
                if m_arr:
                    parsed = json.loads(m_arr.group(0))
                    if isinstance(parsed, list) and parsed:
                        return _enriquecer_con_texto_pdf(parsed, parte_o_texto)
            except Exception as e:
                ultimo_err = e
                msg = str(e).lower()
                if any(x in msg for x in ("404", "not_found", "429", "resourceexhausted", "quota")):
                    break
                if intento == 0 and any(x in msg for x in ("503", "unavailable", "deadline", "timeout")):
                    time.sleep(0.7)
                    continue
                break
    raise RuntimeError(f"No se pudo analizar '{nombre_archivo}' con Gemini: {ultimo_err}")


def _cargar_descartadas_cola():
    """Lee la lista persistente de adjuntos descartados de Entrada_Facturas."""
    res = set()
    disc_path = os.path.join(CARPETA_ENTRADA_FACTURAS, ".descartadas.json")
    if os.path.isfile(disc_path):
        try:
            with open(disc_path, "r", encoding="utf-8") as f_d:
                data_d = json.load(f_d)
            if isinstance(data_d, list):
                res.update(str(x).strip() for x in data_d if str(x or "").strip())
        except Exception:
            pass
    meta_path = os.path.join(CARPETA_ENTRADA_FACTURAS, ".sync_meta.json")
    if os.path.isfile(meta_path):
        try:
            with open(meta_path, "r", encoding="utf-8") as f_m:
                data_m = json.load(f_m)
            if isinstance(data_m, dict):
                res.update(str(x).strip() for x in (data_m.get("discarded_files") or []) if str(x or "").strip())
        except Exception:
            pass
    return res


def _guardar_descartadas_cola(nuevas_descartadas):
    """Persiste nuevos nombres descartados en Entrada_Facturas/.descartadas.json y .sync_meta.json."""
    os.makedirs(CARPETA_ENTRADA_FACTURAS, exist_ok=True)
    actuales = _cargar_descartadas_cola()
    actuales.update(str(x).strip() for x in (nuevas_descartadas or []) if str(x or "").strip())
    lista_ord = sorted(actuales)[-600:]
    disc_path = os.path.join(CARPETA_ENTRADA_FACTURAS, ".descartadas.json")
    try:
        with open(disc_path, "w", encoding="utf-8") as f_d:
            json.dump(lista_ord, f_d, ensure_ascii=False, indent=2)
    except Exception:
        pass
    meta_path = os.path.join(CARPETA_ENTRADA_FACTURAS, ".sync_meta.json")
    try:
        meta_m = json.load(open(meta_path, "r", encoding="utf-8")) if os.path.isfile(meta_path) else {}
        if not isinstance(meta_m, dict):
            meta_m = {}
        meta_m["discarded_files"] = lista_ord
        with open(meta_path, "w", encoding="utf-8") as f_m:
            json.dump(meta_m, f_m)
    except Exception:
        pass
    return set(lista_ord)


def sincronizar_entrada_facturas_desde_github(ttl_segundos=8, force=False):
    """Descarga adjuntos nuevos desde Entrada_Facturas/ en GitHub (subidos por Apps Script desde Gmail)."""
    os.makedirs(CARPETA_ENTRADA_FACTURAS, exist_ok=True)
    meta_path = os.path.join(CARPETA_ENTRADA_FACTURAS, ".sync_meta.json")
    meta = {"last_sync": 0.0, "synced_remote": []}
    if os.path.isfile(meta_path):
        try:
            with open(meta_path, "r", encoding="utf-8") as f_m:
                meta_leida = json.load(f_m)
                if isinstance(meta_leida, dict):
                    meta.update(meta_leida)
        except Exception:
            pass

    ahora = time.time()
    if not force and (ahora - float(meta.get("last_sync") or 0.0)) < ttl_segundos:
        return {"ok": True, "cached": True, "descargados": [], "eliminados_local": []}

    try:
        import requests
        from sync_repo import REPO, headers
    except Exception as e_imp:
        return {"ok": False, "error": str(e_imp), "descargados": [], "eliminados_local": []}

    if not headers or not headers.get("Authorization"):
        return {"ok": False, "error": "Sin token GitHub", "descargados": [], "eliminados_local": []}

    url_dir = f"https://api.github.com/repos/{REPO}/contents/Entrada_Facturas?ref=main"
    descargados = []
    eliminados_local = []
    try:
        r = requests.get(url_dir, headers=headers, timeout=10)
        if r.status_code == 404:
            meta["last_sync"] = ahora
            try:
                with open(meta_path, "w", encoding="utf-8") as f_w:
                    json.dump(meta, f_w)
            except Exception:
                pass
            return {"ok": True, "cached": False, "descargados": [], "eliminados_local": []}
        if r.status_code != 200:
            return {"ok": False, "error": f"HTTP {r.status_code}", "descargados": [], "eliminados_local": []}

        datos = r.json()
        if not isinstance(datos, list):
            datos = []

        info_desc_remoto = next(
            (
                item for item in datos
                if isinstance(item, dict) and item.get("type") == "file" and item.get("name") == ".descartadas.json"
            ),
            None,
        )
        if info_desc_remoto:
            p_desc_loc = os.path.join(CARPETA_ENTRADA_FACTURAS, ".descartadas.json")
            tam_desc = int(info_desc_remoto.get("size") or -1)
            if (not os.path.isfile(p_desc_loc)) or (tam_desc >= 0 and os.path.getsize(p_desc_loc) != tam_desc):
                try:
                    raw_h_d = dict(headers)
                    raw_h_d["Accept"] = "application/vnd.github.raw"
                    r_desc = requests.get(info_desc_remoto["url"], headers=raw_h_d, timeout=15)
                    if r_desc.status_code != 200 and info_desc_remoto.get("download_url"):
                        r_desc = requests.get(info_desc_remoto["download_url"], timeout=15)
                    if r_desc.status_code == 200:
                        data_rem_d = r_desc.json()
                        if isinstance(data_rem_d, list):
                            _guardar_descartadas_cola(data_rem_d)
                except Exception:
                    pass

        descartadas_set = _cargar_descartadas_cola()

        remotos = {
            item["name"]: item
            for item in datos
            if isinstance(item, dict)
            and item.get("type") == "file"
            and str(item.get("name") or "").lower().endswith(EXTENSIONES_FACTURA)
        }

        indice_val_gh = (set(), {}, {})
        try:
            indice_val_gh = _indice_validadas_cola()
        except Exception:
            indice_val_gh = (set(), {}, {})

        for fname, info in remotos.items():
            p_loc = os.path.join(CARPETA_ENTRADA_FACTURAS, fname)
            if fname in descartadas_set:
                if os.path.isfile(p_loc):
                    try:
                        os.remove(p_loc)
                    except Exception:
                        pass
                continue
            if _archivo_cola_ya_validado(b"", fname, indice_val_gh):
                continue
            tam_remoto = int(info.get("size") or -1)
            necesita = (not os.path.isfile(p_loc)) or (tam_remoto >= 0 and os.path.getsize(p_loc) != tam_remoto)
            if not necesita:
                continue
            raw_headers = dict(headers)
            raw_headers["Accept"] = "application/vnd.github.raw"
            r_file = requests.get(info["url"], headers=raw_headers, timeout=20)
            if r_file.status_code != 200 and info.get("download_url"):
                r_file = requests.get(info["download_url"], timeout=20)
            if r_file.status_code == 200:
                if _archivo_cola_ya_validado(r_file.content, fname, indice_val_gh):
                    continue
                tmp_path = p_loc + ".tmp"
                with open(tmp_path, "wb") as f_out:
                    f_out.write(r_file.content)
                os.replace(tmp_path, p_loc)
                descargados.append(fname)

        prev_remote = set(meta.get("synced_remote") or [])
        for fn_prev in prev_remote:
            if fn_prev not in remotos:
                p_old = os.path.join(CARPETA_ENTRADA_FACTURAS, fn_prev)
                if os.path.isfile(p_old):
                    try:
                        os.remove(p_old)
                        eliminados_local.append(fn_prev)
                    except Exception:
                        pass

        meta["last_sync"] = ahora
        meta["synced_remote"] = sorted(remotos.keys())
        try:
            with open(meta_path, "w", encoding="utf-8") as f_w:
                json.dump(meta, f_w)
        except Exception:
            pass

        return {"ok": True, "cached": False, "descargados": descargados, "eliminados_local": eliminados_local}
    except Exception as e_sync:
        return {"ok": False, "error": str(e_sync), "descargados": descargados, "eliminados_local": eliminados_local}


def _leer_config_imap_facturas():
    """Lee credenciales IMAP desde st.secrets, entorno o .streamlit/secrets.toml (nunca en código)."""
    claves = (
        "FACTURAS_IMAP_HOST",
        "FACTURAS_IMAP_PORT",
        "FACTURAS_IMAP_USER",
        "FACTURAS_IMAP_PASSWORD",
        "FACTURAS_IMAP_FROM",
    )
    valores = {}
    if st is not None:
        try:
            for k in claves:
                if k in st.secrets:
                    valores[k] = st.secrets[k]
        except Exception:
            pass
    for k in claves:
        if k not in valores and os.environ.get(k):
            valores[k] = os.environ.get(k)
    toml_path = os.path.join(BASE_DIR, ".streamlit", "secrets.toml")
    if len(valores) < len(claves) and os.path.isfile(toml_path):
        try:
            import tomllib
            with open(toml_path, "rb") as f_t:
                data_t = tomllib.load(f_t)
            for k in claves:
                if k not in valores and k in data_t:
                    valores[k] = data_t[k]
        except Exception:
            pass

    host = str(valores.get("FACTURAS_IMAP_HOST") or "imap.serviciodecorreo.es").strip()
    try:
        port = int(valores.get("FACTURAS_IMAP_PORT") or 993)
    except Exception:
        port = 993
    user = str(valores.get("FACTURAS_IMAP_USER") or "").strip()
    password = str(valores.get("FACTURAS_IMAP_PASSWORD") or "")
    from_filter = str(valores.get("FACTURAS_IMAP_FROM") or "").strip()
    return {
        "host": host,
        "port": port,
        "user": user,
        "password": password,
        "from_filter": from_filter,
        "configured": bool(host and user and password),
    }


def _decodificar_header_email(valor):
    if not valor:
        return ""
    partes = []
    try:
        for frag, enc in decode_header(str(valor)):
            if isinstance(frag, bytes):
                partes.append(frag.decode(enc or "utf-8", errors="replace"))
            else:
                partes.append(str(frag))
        return "".join(partes).strip()
    except Exception:
        return str(valor).strip()


def _limpiar_nombre_archivo_imap(nombre):
    sin_ac = "".join(c for c in unicodedata.normalize("NFD", str(nombre or "factura.pdf")) if unicodedata.category(c) != "Mn")
    limpio = re.sub(r"[^a-zA-Z0-9._-]", "_", sin_ac)
    return re.sub(r"_+", "_", limpio).strip("_") or "factura.pdf"


def _es_adjunto_factura_valido(nombre, size_bytes):
    low = str(nombre or "").lower()
    if not low or "__macosx" in low or os.path.basename(low).startswith("._"):
        return False
    es_pdf = low.endswith(".pdf")
    es_img = low.endswith((".jpg", ".jpeg", ".png", ".webp"))
    if not es_pdf and not es_img:
        return False
    if es_img and int(size_bytes or 0) < 10240:
        return False
    return True


def _nombre_base_sin_prefijo(arch):
    s = str(arch or "").split(" [Doc ")[0].strip()
    s = re.sub(r"^\d{8}_(?:u\d+|im[a-zA-Z0-9]+|[a-zA-Z0-9]{4})_", "", s)
    return _limpiar_nombre_archivo_imap(s).lower()


def _indice_validadas_cola(validadas=None):
    val_rows = validadas if validadas is not None else cargar_facturas_validadas()
    exact_direct = set()
    bases_direct = {}
    docs_por_base = {}
    for rv in val_rows:
        raw_a = str(rv.get("Archivo") or "").strip()
        if not raw_a:
            continue
        base_limpia = _nombre_base_sin_prefijo(raw_a)
        if " [Doc " in raw_a:
            if base_limpia:
                docs_por_base.setdefault(base_limpia, []).append(rv)
        else:
            exact_direct.add(raw_a)
            if base_limpia:
                bases_direct.setdefault(base_limpia, []).append(rv)
    return exact_direct, bases_direct, docs_por_base


def _factura_en_texto_pdf(num_factura, txt_all, txt_alnum):
    nv = str(num_factura or "").strip().upper()
    if not nv:
        return False
    na = re.sub(r"[^A-Z0-9]", "", nv)
    if len(na) < 4:
        nv_esc = re.escape(nv)
        nv_sin0 = re.escape(nv.lstrip("0") or nv)
        return bool(re.search(rf"(?:FACTURA|FRA\.?|N[ºO°])\s*[:#\-]?\s*(?:{nv_esc}|0*{nv_sin0})(?![0-9A-Z])", txt_all))
    if nv in txt_all or na in txt_alnum:
        return True
    toks = re.findall(r"[A-Z0-9]{2,}", nv)
    if any(len(t) >= 4 for t in toks) and all(re.search(r"\b" + re.escape(t) + r"\b", txt_all) for t in toks):
        return True
    return False


def _archivo_cola_ya_validado(fuente_bytes_o_ruta, nombre_archivo, indice_val):
    exact_direct, bases_direct, docs_por_base = indice_val
    arch_sin_doc = str(nombre_archivo or "").split(" [Doc ")[0].strip()
    if arch_sin_doc in exact_direct:
        return True
    base = _nombre_base_sin_prefijo(arch_sin_doc)
    base_sin_fechas = re.sub(r"(?:20\d{2}[01]\d[0-3]\d|[0-3]\d[01]\d20\d{2}|202[4-9]|203\d)", "", base or "")
    tiene_codigo_unico = bool(re.search(r"\d{4,}", base_sin_fechas))

    if base and base in bases_direct:
        rows_b = bases_direct[base]
        nums_val = [str(r.get("Num_Factura") or "").strip() for r in rows_b if str(r.get("Num_Factura") or "").strip()]
        if arch_sin_doc.lower().endswith(".pdf") and fuente_bytes_o_ruta and nums_val:
            try:
                import pymupdf
                doc = pymupdf.open(stream=fuente_bytes_o_ruta, filetype="pdf") if isinstance(fuente_bytes_o_ruta, (bytes, bytearray)) else pymupdf.open(fuente_bytes_o_ruta)
                try:
                    txt_all = "\n".join((p.get_text("text") or "") for p in doc).upper()
                    if len(txt_all.strip()) >= 40:
                        txt_alnum = re.sub(r"[^A-Z0-9]", "", txt_all)
                        for nv in nums_val:
                            if _factura_en_texto_pdf(nv, txt_all, txt_alnum):
                                return True
                        return False
                finally:
                    doc.close()
            except Exception:
                pass
        if tiene_codigo_unico:
            return True
    if base and base in docs_por_base and arch_sin_doc.lower().endswith(".pdf") and fuente_bytes_o_ruta:
        nums_val = [str(r.get("Num_Factura") or "").strip() for r in docs_por_base[base] if str(r.get("Num_Factura") or "").strip()]
        if nums_val:
            try:
                import pymupdf
                doc = pymupdf.open(stream=fuente_bytes_o_ruta, filetype="pdf") if isinstance(fuente_bytes_o_ruta, (bytes, bytearray)) else pymupdf.open(fuente_bytes_o_ruta)
                try:
                    n_pags = len(doc)
                    if n_pags > 0 and not (n_pags == 1 and len(nums_val) < 2):
                        pags_cubiertas = 0
                        for page in doc:
                            txt_p = (page.get_text("text") or "").upper()
                            txt_alnum = re.sub(r"[^A-Z0-9]", "", txt_p)
                            if any(_factura_en_texto_pdf(nv, txt_p, txt_alnum) for nv in nums_val):
                                pags_cubiertas += 1
                        if pags_cubiertas >= n_pags:
                            return True
                finally:
                    doc.close()
            except Exception:
                pass
    return False


def _purgar_cola_ya_validada(eliminar_nube=False):
    """Elimina de Entrada_Facturas (local y opcionalmente GitHub) archivos ya validados en Registro_Facturas_Validadas.csv."""
    if not os.path.isdir(CARPETA_ENTRADA_FACTURAS):
        return []
    en_sesion_activas = set()
    if st is not None:
        try:
            for item_act in (st.session_state.get("resultados_validacion_facturas") or []):
                org_a = item_act.get("archivo_origen") or str(item_act.get("archivo") or "").split(" [Doc ")[0].strip()
                if org_a:
                    en_sesion_activas.add(org_a)
        except Exception:
            pass
    indice_val = _indice_validadas_cola()
    eliminados = []
    for fn in sorted(os.listdir(CARPETA_ENTRADA_FACTURAS)):
        if not fn.lower().endswith(EXTENSIONES_FACTURA):
            continue
        if fn in en_sesion_activas:
            continue
        p_loc = os.path.join(CARPETA_ENTRADA_FACTURAS, fn)
        if not os.path.isfile(p_loc):
            continue
        try:
            if _archivo_cola_ya_validado(p_loc, fn, indice_val):
                os.remove(p_loc)
                eliminados.append(fn)
        except Exception:
            pass
    if eliminados and eliminar_nube:
        try:
            from sync_repo import sync_files_batch
            sync_files_batch(
                [],
                eliminar_rutas=[f"Entrada_Facturas/{fn}" for fn in eliminados],
                commit_msg=f"Auto-limpiar {len(eliminados)} factura(s) ya validada(s) de Entrada_Facturas",
            )
        except Exception:
            pass
    return eliminados


def sincronizar_entrada_facturas_imap(
    ttl_segundos=20,
    force=False,
    dias=45,
    remitente_override=None,
    ignorar_vistos=False,
):
    """
    Lee en modo SOLO LECTURA el buzón IMAP (p. ej. encargado@blitzfood.es en imap.serviciodecorreo.es)
    y descarga adjuntos PDF/imagen/ZIP nuevos a Entrada_Facturas/.
    """
    cfg = _leer_config_imap_facturas()
    if not cfg["configured"]:
        return {
            "ok": False,
            "configured": False,
            "reason": "Sin credenciales IMAP en secrets.toml",
            "descargados": [],
        }

    os.makedirs(CARPETA_ENTRADA_FACTURAS, exist_ok=True)
    meta_path = os.path.join(CARPETA_ENTRADA_FACTURAS, ".sync_meta.json")
    meta = {
        "last_sync": 0.0,
        "synced_remote": [],
        "imap_last_sync": 0.0,
        "imap_seen_uids": [],
        "imap_seen_keys": [],
        "imap_uid_files": {},
        "discarded_files": [],
    }
    if os.path.isfile(meta_path):
        try:
            with open(meta_path, "r", encoding="utf-8") as f_m:
                meta_leida = json.load(f_m)
                if isinstance(meta_leida, dict):
                    meta.update(meta_leida)
        except Exception:
            pass

    ahora = time.time()
    if not force and not ignorar_vistos and (ahora - float(meta.get("imap_last_sync") or 0.0)) < ttl_segundos:
        return {"ok": True, "configured": True, "cached": True, "descargados": []}

    filtro_from = (
        str(remitente_override).strip()
        if remitente_override is not None and str(remitente_override).strip()
        else cfg["from_filter"]
    )
    filtros_rem = [x.strip().lower() for x in re.split(r"[,;]+", filtro_from) if x.strip()]

    indice_val = (set(), {}, {})
    try:
        indice_val = _indice_validadas_cola()
    except Exception:
        indice_val = (set(), {}, {})

    seen_uids = set(meta.get("imap_seen_uids") or [])
    seen_keys = set(meta.get("imap_seen_keys") or [])
    uid_files = meta.get("imap_uid_files") if isinstance(meta.get("imap_uid_files"), dict) else {}
    discarded_files = _cargar_descartadas_cola()
    descargados = []
    correos_revisados = 0

    meses_en = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
    dt_desde = datetime.date.today() - datetime.timedelta(days=max(1, int(dias)))
    fecha_imap = f"{dt_desde.day:02d}-{meses_en[dt_desde.month - 1]}-{dt_desde.year}"

    def _abrir_imap_inbox():
        ctx_i = ssl.create_default_context()
        m_i = imaplib.IMAP4_SSL(cfg["host"], cfg["port"], ssl_context=ctx_i, timeout=45)
        m_i.login(cfg["user"], cfg["password"])
        typ_i, _ = m_i.select("INBOX", readonly=True)
        return m_i, typ_i

    mail = None
    try:
        mail, typ_sel = _abrir_imap_inbox()
        if typ_sel != "OK":
            return {"ok": False, "configured": True, "error": "No se pudo abrir INBOX", "descargados": []}

        uid_val = "0"
        try:
            typ_uv, uv_data = mail.response("UIDVALIDITY")
            if uv_data and uv_data[0]:
                uid_val = uv_data[0].decode("utf-8", errors="ignore").strip()
        except Exception:
            pass

        if len(filtros_rem) == 1 and '"' not in filtros_rem[0]:
            typ_s, data_uids = mail.uid("search", None, f'(SINCE "{fecha_imap}" FROM "{filtros_rem[0]}")')
            if typ_s != "OK":
                typ_s, data_uids = mail.uid("search", None, f'(SINCE "{fecha_imap}")')
        else:
            typ_s, data_uids = mail.uid("search", None, f'(SINCE "{fecha_imap}")')
        if typ_s != "OK" or not data_uids or not data_uids[0]:
            meta["imap_last_sync"] = ahora
            with open(meta_path, "w", encoding="utf-8") as f_w:
                json.dump(meta, f_w)
            return {"ok": True, "configured": True, "cached": False, "descargados": [], "correos_revisados": 0}

        uids = data_uids[0].split()[-200:]
        errores_uid = []
        for uid_b in uids:
            uid_str = uid_b.decode("ascii", errors="ignore").strip()
            uid_scope = f"{uid_val}:{uid_str}"
            falta_alguno_en_disco = False
            if uid_scope in uid_files and isinstance(uid_files.get(uid_scope), list):
                for df_name in uid_files[uid_scope]:
                    if df_name in discarded_files:
                        continue
                    if os.path.isfile(os.path.join(CARPETA_ENTRADA_FACTURAS, df_name)):
                        continue
                    if _archivo_cola_ya_validado(b"", df_name, indice_val):
                        continue
                    falta_alguno_en_disco = True
                    break
            elif uid_scope in seen_uids and uid_scope not in uid_files:
                falta_alguno_en_disco = True

            if not ignorar_vistos and uid_scope in seen_uids and not falta_alguno_en_disco:
                continue

            hdr_data = None
            full_data = None
            uid_completo_ok = False
            for intento_u in range(2):
                try:
                    typ_h, hdr_data = mail.uid("fetch", uid_b, "(BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE MESSAGE-ID)])")
                    if typ_h != "OK" or not hdr_data or not isinstance(hdr_data[0], tuple):
                        break
                    hdr_msg = email.message_from_bytes(hdr_data[0][1])
                    from_dec = _decodificar_header_email(hdr_msg.get("From", ""))
                    if filtros_rem and not any(f_r in from_dec.lower() for f_r in filtros_rem):
                        uid_completo_ok = True
                        full_data = None
                        break

                    typ_b, full_data = mail.uid("fetch", uid_b, "(BODY.PEEK[])")
                    if typ_b == "OK" and full_data and isinstance(full_data[0], tuple):
                        uid_completo_ok = True
                        break
                except Exception as e_u:
                    if intento_u == 0:
                        try:
                            mail.logout()
                        except Exception:
                            pass
                        try:
                            mail, _ = _abrir_imap_inbox()
                        except Exception as e_re:
                            errores_uid.append(f"UID {uid_str}: {e_re}")
                            break
                    else:
                        errores_uid.append(f"UID {uid_str}: {e_u}")

            if not uid_completo_ok:
                continue
            if full_data is None:
                seen_uids.add(uid_scope)
                continue

            correos_revisados += 1

            msg = email.message_from_bytes(full_data[0][1])
            fecha_str = datetime.date.today().strftime("%Y%m%d")
            try:
                dt_msg = parsedate_to_datetime(msg.get("Date", ""))
                if dt_msg:
                    fecha_str = dt_msg.strftime("%Y%m%d")
            except Exception:
                pass

            for part in msg.walk():
                if part.get_content_maintype() == "multipart":
                    continue
                raw_fn = part.get_filename()
                if not raw_fn:
                    continue
                fn_dec = _decodificar_header_email(raw_fn)
                es_img_parte = fn_dec.lower().endswith((".jpg", ".jpeg", ".png", ".webp", ".gif"))
                disp = str(part.get_content_disposition() or "").lower()
                cid = str(part.get("Content-ID") or "").strip()
                if es_img_parte and (disp == "inline" or (cid and re.match(r"^image0\d+\.", fn_dec, re.I))):
                    continue
                payload = part.get_payload(decode=True)
                if not payload:
                    continue

                candidatos = []
                if fn_dec.lower().endswith(".zip"):
                    try:
                        with zipfile.ZipFile(io.BytesIO(payload)) as zf:
                            for zi in zf.infolist():
                                if zi.is_dir():
                                    continue
                                if _es_adjunto_factura_valido(zi.filename, zi.file_size):
                                    nombre_zip = zi.filename.replace("\\", "/").split("/")[-1]
                                    candidatos.append((nombre_zip, zf.read(zi.filename)))
                    except Exception:
                        pass
                elif _es_adjunto_factura_valido(fn_dec, len(payload)):
                    candidatos.append((fn_dec, payload))

                archivos_de_este_uid = []
                for cand_name, cand_bytes in candidatos:
                    clean_name = _limpiar_nombre_archivo_imap(cand_name)
                    attach_key = f"{uid_scope}::{clean_name}"
                    dest_name = f"{fecha_str}_u{uid_str}_{clean_name}"
                    archivos_de_este_uid.append(dest_name)
                    ya_val_archivo = _archivo_cola_ya_validado(cand_bytes, dest_name, indice_val)
                    dest_path = os.path.join(CARPETA_ENTRADA_FACTURAS, dest_name)
                    en_disco = os.path.isfile(dest_path) and os.path.getsize(dest_path) == len(cand_bytes)
                    if ya_val_archivo or dest_name in discarded_files:
                        seen_keys.add(attach_key)
                        continue
                    if not en_disco:
                        tmp_p = dest_path + ".tmp"
                        with open(tmp_p, "wb") as f_out:
                            f_out.write(cand_bytes)
                        os.replace(tmp_p, dest_path)
                        descargados.append(dest_name)
                    seen_keys.add(attach_key)
                if archivos_de_este_uid:
                    prev_list = uid_files.get(uid_scope) or []
                    uid_files[uid_scope] = sorted(set(prev_list) | set(archivos_de_este_uid))

            seen_uids.add(uid_scope)

        meta["imap_last_sync"] = ahora
        meta["imap_seen_uids"] = sorted(seen_uids)[-500:]
        meta["imap_seen_keys"] = sorted(seen_keys)[-600:]
        meta["imap_uid_files"] = uid_files
        try:
            with open(meta_path, "w", encoding="utf-8") as f_w:
                json.dump(meta, f_w)
        except Exception:
            pass

        return {
            "ok": not errores_uid,
            "configured": True,
            "cached": False,
            "descargados": descargados,
            "correos_revisados": correos_revisados,
            "remitente_filtrado": filtro_from,
            "error": "; ".join(errores_uid[:3]) if errores_uid else "",
        }
    except Exception as e_imap:
        return {"ok": False, "configured": True, "error": str(e_imap), "descargados": descargados}
    finally:
        if mail is not None:
            try:
                mail.logout()
            except Exception:
                pass


def sincronizar_buzon_facturas_con_github(notificar_telegram=False):
    """
    Reconciliación 24/7 para el Vigilante local:
    1) Descarga adjuntos pendientes desde IMAP (encargado@blitzfood.es, últimos 45 días).
    2) Purga los ya validados según Registro_Facturas_Validadas.csv de GitHub.
    3) Sube a GitHub Entrada_Facturas/ cualquier PDF/imagen pendiente que falte en la nube
       para que Streamlit Cloud los tenga disponibles al instante incluso tras reinicios.
    """
    try:
        from sync_repo import descargar_csvs_maestros, sync_files_batch, enviar_telegram_seguro, REPO, headers
        import requests
    except Exception as e_imp:
        return {"ok": False, "error": str(e_imp)}

    try:
        descargar_csvs_maestros(["Registro_Facturas_Validadas.csv"], ttl_segundos=30)
    except Exception:
        pass

    res_imap = sincronizar_entrada_facturas_imap(ttl_segundos=120, dias=45)
    _purgar_cola_ya_validada(eliminar_nube=True)

    descartadas_set = _cargar_descartadas_cola()
    locales = sorted(
        f for f in os.listdir(CARPETA_ENTRADA_FACTURAS)
        if f.lower().endswith(EXTENSIONES_FACTURA) and f not in descartadas_set and os.path.isfile(os.path.join(CARPETA_ENTRADA_FACTURAS, f))
    ) if os.path.isdir(CARPETA_ENTRADA_FACTURAS) else []

    subidos = []
    if locales and headers and headers.get("Authorization"):
        remotos = set()
        try:
            r_gh = requests.get(f"https://api.github.com/repos/{REPO}/contents/Entrada_Facturas?ref=main", headers=headers, timeout=10)
            if r_gh.status_code == 200 and isinstance(r_gh.json(), list):
                remotos = {item["name"] for item in r_gh.json() if isinstance(item, dict) and item.get("name")}
        except Exception:
            pass
        faltan_gh = [f"Entrada_Facturas/{fn}" for fn in locales if fn not in remotos]
        if faltan_gh:
            ok_sync = sync_files_batch(faltan_gh, commit_msg=f"Auto-respaldo Entrada_Facturas ({len(faltan_gh)} pendientes)")
            if ok_sync:
                subidos = [os.path.basename(x) for x in faltan_gh]

    nuevas = res_imap.get("descargados") or []
    if notificar_telegram and nuevas:
        try:
            txt_n = (
                f"🧾 <b>¡NUEVA FACTURA EN CORREO ({len(nuevas)})!</b>\n\n"
                + "\n".join(f"• <code>{html.escape(str(fn))}</code>" for fn in nuevas[:6])
                + "\n\n👀 <i>Ya en Entrada_Facturas. Disponible en la pestaña 🧾 Facturas.</i>"
            )
            enviar_telegram_seguro(txt_n)
        except Exception:
            pass

    return {"ok": res_imap.get("ok", True), "descargados": nuevas, "subidos_github": subidos, "error": res_imap.get("error", "")}


def _sync_facturas_csv_con_aviso(archivos_subir, eliminar_rutas=None, commit_msg="Actualizar facturas validadas"):
    """Sincroniza CSVs/cola de facturas con GitHub y registra aviso visible si falla."""
    try:
        from sync_repo import sync_files_batch
        ok = sync_files_batch(
            archivos_subir,
            eliminar_rutas=eliminar_rutas or None,
            commit_msg=commit_msg,
        )
        if not ok and st is not None:
            st.session_state["facturas_sync_warning"] = (
                "⚠️ Los cambios se guardaron en local, pero falló la sincronización con GitHub. "
                "Revisa el token o pulsa de nuevo antes de cerrar."
            )
        return bool(ok)
    except Exception as e_sy:
        if st is not None:
            st.session_state["facturas_sync_warning"] = f"⚠️ Error al sincronizar facturas con GitHub: {e_sy}"
        return False


def render_modulo_facturas():
    st.title("🧾 Control de Facturación (Validador vs Albaranes)")
    st.caption("Fase Piloto: validación de facturas desde buzón IMAP (`encargado@blitzfood.es`) o subida manual contra albaranes archivados.")

    try:
        from sync_repo import descargar_csvs_maestros, sync_files_batch, enviar_telegram_seguro
        descargar_csvs_maestros(
            ["Registro_Albaranes_Compras.csv", "Registro_Facturas_Validadas.csv", "auditoria_completa_albaranes.json"],
            ttl_segundos=10,
        )
    except Exception:
        pass

    res_sync_ef = sincronizar_entrada_facturas_desde_github(ttl_segundos=8)
    cfg_imap = _leer_config_imap_facturas()
    res_sync_imap = sincronizar_entrada_facturas_imap(
        ttl_segundos=20,
        dias=45,
        remitente_override=st.session_state.get("imap_from_override"),
    )
    _purgar_cola_ya_validada(eliminar_nube=True)
    nuevas_totales = list(dict.fromkeys((res_sync_ef.get("descargados") or []) + (res_sync_imap.get("descargados") or [])))
    if nuevas_totales:
        st.session_state["facturas_uploader_nonce"] = int(st.session_state.get("facturas_uploader_nonce", 0) or 0) + 1

    if cfg_imap["configured"]:
        st.info(
            f"📬 **Piloto Conectado (`{cfg_imap['user']}`):** los adjuntos nuevos del correo caen solos en `Entrada_Facturas` "
            "para cruzarlos contra los albaranes antes de abrir el perfil exclusivo de Mayte."
        )
    else:
        st.info(
            "🧪 **Modo Piloto activo:** puedes arrastrar PDFs a mano **o activar la lectura directa de `encargado@blitzfood.es`** "
            "en la pestaña **`📬 Bandeja Correo (Piloto)`**."
        )

    tab_val, tab_buzon, tab_hist = st.tabs([
        "🔍 Comprobar Facturas",
        "📬 Bandeja Correo (Piloto)",
        "📜 Facturas Validadas",
    ])

    with tab_val:
        flash_fac = st.session_state.pop("factura_guardada_flash", "")
        if flash_fac:
            st.success(flash_fac)
        warn_sync = st.session_state.pop("facturas_sync_warning", "")
        if warn_sync:
            st.warning(warn_sync)
        if cfg_imap["configured"] and not res_sync_imap.get("ok") and res_sync_imap.get("error"):
            st.warning(f"⚠️ Aviso al consultar correo IMAP (`{cfg_imap['user']}`): {res_sync_imap['error']}. Pulsa **🔄 Buzón** para reintentar.")

        nonce_up = int(st.session_state.get("facturas_uploader_nonce", 0) or 0)
        col_u1, col_u2 = st.columns([2, 1])
        with col_u1:
            subidos = st.file_uploader(
                "Arrastra aquí 1 o varios PDFs / fotos de facturas (lotes de Morales, Cielo de Boca, Pedro Díaz, Jasa, La Vaca Rosa, Makro...):",
                type=["pdf", "png", "jpg", "jpeg", "webp"],
                accept_multiple_files=True,
                key=f"uploader_facturas_piloto_{nonce_up}",
            )
        with col_u2:
            archivos_cola = sorted(
                f for f in os.listdir(CARPETA_ENTRADA_FACTURAS)
                if f.lower().endswith(EXTENSIONES_FACTURA) and os.path.isfile(os.path.join(CARPETA_ENTRADA_FACTURAS, f))
            ) if os.path.isdir(CARPETA_ENTRADA_FACTURAS) else []
            st.metric("📥 En buzón Entrada_Facturas", len(archivos_cola))
            if nuevas_totales:
                st.caption(f"⬇️ Recién bajadas: {', '.join(nuevas_totales[:3])}")
            sel_cola = []
            if archivos_cola:
                usar_cola = st.checkbox(
                    "Incluir archivos de Entrada_Facturas",
                    value=not subidos,
                    key=f"chk_usar_entrada_facturas_{nonce_up}",
                )
                if usar_cola:
                    sel_cola = st.multiselect(
                        "Elige cuáles comprobar:",
                        options=archivos_cola,
                        default=archivos_cola,
                        key=f"sel_cola_entrada_{nonce_up}",
                    )
            else:
                st.checkbox(
                    "Incluir archivos de Entrada_Facturas",
                    value=False,
                    disabled=True,
                    key=f"chk_usar_entrada_facturas_empty_{nonce_up}",
                )
            c_b1, c_b2 = st.columns(2)
            with c_b1:
                if st.button("🔄 Buzón", key="btn_refrescar_buzon_facturas", use_container_width=True, help="Comprobar ahora si llegaron facturas nuevas al correo o a GitHub"):
                    try:
                        from sync_repo import descargar_csvs_maestros
                        descargar_csvs_maestros(
                            ["Registro_Albaranes_Compras.csv", "Registro_Facturas_Validadas.csv", "auditoria_completa_albaranes.json"],
                            force=True,
                        )
                    except Exception:
                        pass
                    st.session_state.pop("_visor_albaranes_cache", None)
                    sincronizar_entrada_facturas_desde_github(force=True)
                    sincronizar_entrada_facturas_imap(force=True, dias=45, ignorar_vistos=True, remitente_override=st.session_state.get("imap_from_override"))
                    st.session_state["facturas_uploader_nonce"] = nonce_up + 1
                    st.rerun()
            with c_b2:
                conf_desc = False
                if sel_cola:
                    conf_desc = st.checkbox(
                        f"Confirmar ({len(sel_cola)})",
                        value=False,
                        key=f"chk_confirmar_descarte_cola_{nonce_up}",
                        help="Marca esta casilla solo si quieres descartar las seleccionadas sin validar",
                    )
                if st.button(
                    "🗑️ Descartar",
                    key="btn_descartar_buzon_facturas",
                    use_container_width=True,
                    disabled=not (sel_cola and conf_desc),
                    help="Descarta y borra SOLO las seleccionadas (requiere seleccionarlas y confirmar).",
                ):
                    objetivos_rm = list(sel_cola)
                    _guardar_descartadas_cola(objetivos_rm)
                    rutas_rm = []
                    for fn_rm in objetivos_rm:
                        p_rm = os.path.join(CARPETA_ENTRADA_FACTURAS, fn_rm)
                        if os.path.isfile(p_rm):
                            try:
                                os.remove(p_rm)
                            except Exception:
                                pass
                        rutas_rm.append(f"Entrada_Facturas/{fn_rm}")
                    subir_desc = (
                        ["Entrada_Facturas/.descartadas.json"]
                        if os.path.isfile(os.path.join(CARPETA_ENTRADA_FACTURAS, ".descartadas.json"))
                        else []
                    )
                    _sync_facturas_csv_con_aviso(
                        subir_desc,
                        eliminar_rutas=rutas_rm,
                        commit_msg="Descartar adjuntos de Entrada_Facturas",
                    )
                    st.rerun()

        items_a_procesar = []
        if subidos:
            for uf in subidos:
                items_a_procesar.append((uf.name, uf.getvalue(), False))
        if sel_cola:
            for fn in sel_cola:
                p_loc = os.path.join(CARPETA_ENTRADA_FACTURAS, fn)
                if os.path.isfile(p_loc):
                    with open(p_loc, "rb") as fp:
                        items_a_procesar.append((fn, fp.read(), True))

        if items_a_procesar:
            st.write(f"📄 **Documentos preparados para validar:** {len(items_a_procesar)} (`{', '.join(x[0] for x in items_a_procesar[:5])}{'...' if len(items_a_procesar) > 5 else ''}`)")

        if st.button("🔍 Comprobar Facturas contra Albaranes", type="primary", disabled=not items_a_procesar, use_container_width=True, key="btn_validar_facturas_ia"):
            api_key = _obtener_api_key()
            if not api_key:
                st.error("⚠️ Falta `GEMINI_API_KEY` en `.streamlit/secrets.toml`.")
            else:
                compras = cargar_albaranes_compras()
                validadas = cargar_facturas_validadas()
                validadas_lote = list(validadas)
                resultados = []
                omitidas_validadas = []
                rutas_omitidas_cola = []
                prog = st.progress(0.0, text="Analizando facturas con IA...")
                for idx, (nom_f, raw_b, es_cola) in enumerate(items_a_procesar):
                    try:
                        lista_ia = _analizar_factura_ia(raw_b, nom_f, api_key)
                        if isinstance(lista_ia, dict):
                            lista_ia = [lista_ia]
                        pendientes_de_este_archivo = 0
                        for sub_idx, datos_ia in enumerate(lista_ia):
                            cruce = cruzar_factura_contra_albaranes(datos_ia, compras=compras, validadas=validadas_lote)
                            cruce["archivo"] = nom_f if len(lista_ia) == 1 else f"{nom_f} [Doc {sub_idx + 1}]"
                            cruce["archivo_origen"] = nom_f
                            cruce["es_cola"] = es_cola
                            if cruce.get("ya_validada"):
                                omitidas_validadas.append(f"{cruce.get('proveedor') or '-'} · {cruce.get('numero_factura') or cruce['archivo']}")
                                continue
                            pendientes_de_este_archivo += 1
                            resultados.append(cruce)
                            if cruce.get("ids_conciliados") or cruce.get("numero_factura"):
                                validadas_lote.append({
                                    "Proveedor": cruce.get("proveedor", ""),
                                    "Num_Factura": cruce.get("numero_factura", ""),
                                    "Albaranes_Conciliados": "; ".join(cruce.get("ids_conciliados") or []),
                                })
                        if es_cola and pendientes_de_este_archivo == 0 and lista_ia:
                            p_done = os.path.join(CARPETA_ENTRADA_FACTURAS, nom_f)
                            if os.path.isfile(p_done):
                                try:
                                    os.remove(p_done)
                                except Exception:
                                    pass
                            rutas_omitidas_cola.append(f"Entrada_Facturas/{nom_f}")
                    except Exception as e_f:
                        resultados.append({
                            "archivo": nom_f,
                            "archivo_origen": nom_f,
                            "es_cola": es_cola,
                            "proveedor": "Error lectura",
                            "numero_factura": "",
                            "fecha_factura": "",
                            "base_imponible_factura": 0.0,
                            "total_factura": 0.0,
                            "base_albaranes_app": 0.0,
                            "diferencia_total": 0.0,
                            "semaforo": "ROJO",
                            "motivos": [str(e_f)],
                            "detalles": [],
                            "ids_conciliados": [],
                        })
                    prog.progress((idx + 1) / len(items_a_procesar), text=f"Procesado {idx + 1}/{len(items_a_procesar)}: {nom_f}")
                prog.empty()
                st.session_state["resultados_validacion_facturas"] = resultados
                st.session_state["facturas_omitidas_validadas"] = omitidas_validadas
                if rutas_omitidas_cola:
                    _sync_facturas_csv_con_aviso(
                        [],
                        eliminar_rutas=list(dict.fromkeys(rutas_omitidas_cola)),
                        commit_msg="Retirar facturas ya validadas de Entrada_Facturas",
                    )
                    st.session_state["facturas_uploader_nonce"] = nonce_up + 1
                    st.rerun()

        omit_prev = st.session_state.get("facturas_omitidas_validadas") or []
        if omit_prev:
            st.info(f"ℹ️ Omitida(s) {len(omit_prev)} factura(s) porque ya estaban validadas en `Registro_Facturas_Validadas.csv`: {', '.join(omit_prev[:5])}{'...' if len(omit_prev) > 5 else ''}")

        res_list = st.session_state.get("resultados_validacion_facturas") or []
        if res_list:
            st.divider()
            n_verde = sum(1 for r in res_list if r["semaforo"] == "VERDE")
            n_azul = sum(1 for r in res_list if r["semaforo"] == "AZUL")
            n_amarillo = sum(1 for r in res_list if r["semaforo"] == "AMARILLO")
            n_rojo = sum(1 for r in res_list if r["semaforo"] == "ROJO")
            c_m1, c_m2, c_m3, c_m4, c_m5, c_m6 = st.columns([1, 1, 1, 1, 1, 0.9])
            c_m1.metric("Total analizadas", len(res_list))
            c_m2.metric("🟢 OK para pagar", n_verde)
            c_m3.metric("🔵 Suministro / Fijo", n_azul)
            c_m4.metric("🟡 Revisar diferencia", n_amarillo)
            c_m5.metric("🔴 Bloqueadas / Falta", n_rojo)
            with c_m6:
                st.markdown("<div style='height:14px;'></div>", unsafe_allow_html=True)
                if st.button("🧹 Limpiar", key="btn_limpiar_facturas_res", use_container_width=True, help="Limpia la caja de subida y los resultados pendientes."):
                    st.session_state["resultados_validacion_facturas"] = []
                    st.session_state["facturas_omitidas_validadas"] = []
                    st.session_state["facturas_uploader_nonce"] = nonce_up + 1
                    st.rerun()

            if (n_verde + n_azul) > 0:
                if st.button(f"✅ Validar TODAS las Verdes y Azules del tirón ({n_verde + n_azul})", type="primary", use_container_width=True, key="btn_save_todas_verdes"):
                    ids_guardados_lote = []
                    rutas_del_lote = []
                    restantes_lote = [item_l for item_l in res_list if item_l.get("semaforo") not in ("VERDE", "AZUL")]
                    origenes_restantes = {
                        item_l.get("archivo_origen") or str(item_l.get("archivo") or "").split(" [Doc ")[0]
                        for item_l in restantes_lote
                    }
                    for item_l in res_list:
                        if item_l.get("semaforo") in ("VERDE", "AZUL"):
                            id_gl = guardar_factura_validada(item_l, archivo_nombre=item_l.get("archivo", ""))
                            ids_guardados_lote.append(id_gl)
                            if item_l.get("es_cola") and item_l.get("archivo"):
                                base_arch = item_l.get("archivo_origen") or item_l["archivo"].split(" [Doc ")[0]
                                if base_arch not in origenes_restantes:
                                    p_cl = os.path.join(CARPETA_ENTRADA_FACTURAS, base_arch)
                                    if os.path.isfile(p_cl):
                                        try:
                                            os.remove(p_cl)
                                        except Exception:
                                            pass
                                        rutas_del_lote.append(f"Entrada_Facturas/{base_arch}")
                    for fn_purg in _purgar_cola_ya_validada(eliminar_nube=False):
                        rutas_del_lote.append(f"Entrada_Facturas/{fn_purg}")
                    _sync_facturas_csv_con_aviso(
                        ["Registro_Facturas_Validadas.csv"],
                        eliminar_rutas=list(dict.fromkeys(rutas_del_lote)) or None,
                        commit_msg=f"Validar lote de {len(ids_guardados_lote)} facturas OK",
                    )
                    st.session_state["resultados_validacion_facturas"] = restantes_lote
                    st.session_state["facturas_uploader_nonce"] = nonce_up + 1
                    st.session_state["factura_guardada_flash"] = (
                        f"💾 Guardadas **{len(ids_guardados_lote)} facturas (Verdes/Azules)** en `Registro_Facturas_Validadas.csv` y casilla liberada."
                    )
                    st.rerun()

            for idx_r, r in enumerate(res_list):
                sem = r["semaforo"]
                icono = "🟢" if sem == "VERDE" else ("🔵" if sem == "AZUL" else ("🟡" if sem == "AMARILLO" else "🔴"))
                if sem == "VERDE":
                    etiq_est = "OK PARA PAGAR"
                elif sem == "AZUL":
                    etiq_est = "SUMINISTRO / GASTO FIJO SIN ALBARÁN"
                elif sem == "AMARILLO":
                    m_join = " ".join(r.get("motivos") or []).lower()
                    if "tachad" in m_join:
                        etiq_est = "REVISAR TACHADO / ABONO"
                    elif "conciliado" in m_join:
                        etiq_est = "REVISAR ALBARÁN CONCILIADO"
                    else:
                        etiq_est = "REVISAR DIFERENCIA"
                else:
                    etiq_est = "BLOQUEADA / FALTA ALBARÁN"
                if sem == "AZUL":
                    centro_lbl_az = str(r.get("centro") or "Desconocido").strip()
                    res_albs_txt = f"Suministro / Gasto fijo sin albarán · 📍 {centro_lbl_az}"
                    titulo_exp = (
                        f"{icono} {etiq_est} | {r['proveedor']} · Fac. {r['numero_factura'] or 'S/N'} "
                        f"({r['fecha_factura'] or '-'}) ➔ {res_albs_txt} · {r['base_imponible_factura']:.2f} €"
                    )
                else:
                    res_albs_txt = r.get("resumen_albaranes") or "Sin albarán emparejado"
                    titulo_exp = (
                        f"{icono} {etiq_est} | {r['proveedor']} · Fac. {r['numero_factura'] or 'S/N'} "
                        f"({r['fecha_factura'] or '-'}) ➔ {res_albs_txt} · {r['base_imponible_factura']:.2f} € vs {r['base_albaranes_app']:.2f} € "
                        f"(Dif: {r['diferencia_total']:+.2f} €)"
                    )
                with st.expander(titulo_exp, expanded=(sem not in ("VERDE", "AZUL") or len(res_list) <= 3)):
                    centros_ops = ["Blitz Juan de Borbón", "Blitz Ronda Sur", "Eventos", "General", "Desconocido"]
                    c_actual = str(r.get("centro") or "Desconocido").strip() or "Desconocido"
                    if c_actual not in centros_ops:
                        centros_ops = [c_actual] + centros_ops
                    c_sel = st.selectbox(
                        "📍 Centro de imputación (editable antes de guardar):",
                        options=centros_ops,
                        index=centros_ops.index(c_actual),
                        key=f"sel_centro_fac_{idx_r}_{r['archivo']}",
                    )
                    if c_sel != c_actual:
                        r["centro"] = c_sel
                        if sem == "AZUL":
                            r["resumen_albaranes"] = f"Suministro / Gasto fijo sin albarán · 📍 {c_sel}"
                            if r.get("detalles"):
                                r["detalles"][0]["Centro App"] = c_sel
                        st.rerun()
                    if sem == "AZUL":
                        st.info(f"🔵 {' | '.join(r.get('motivos') or ['Suministro / gasto fijo sin albarán asociado.'])}")
                    elif r["motivos"]:
                        for mot in r["motivos"]:
                            if sem == "ROJO":
                                st.error(f"• {mot}")
                            else:
                                st.warning(f"• {mot}")
                    else:
                        st.success(f"✅ Correcta para pagar · Emparejada con **{res_albs_txt}** (suma cuadra dentro de ±0,05 €).")

                    if r["detalles"] and pd is not None:
                        st.dataframe(pd.DataFrame(r["detalles"]), use_container_width=True, hide_index=True)
                        notas_det = [
                            f"**{d.get('Albarán Factura') or d.get('Albarán App')}:** {d.get('Notas / Incidencia')}"
                            for d in r["detalles"]
                            if d.get("Notas / Incidencia") and d.get("Notas / Incidencia") not in ("OK", "Falta archivar en Radar de Albaranes") and not str(d.get("Estado", "")).startswith("🔵")
                        ]
                        if notas_det:
                            for nd in notas_det:
                                st.caption(f"📝 {nd}")

                    if r.get("archivos_albaranes") or r.get("ids_conciliados"):
                        if st.checkbox(
                            "👁️ Ver albarán(es) escaneado(s)",
                            value=False,
                            key=f"chk_ver_alb_{idx_r}_{r['archivo']}",
                            help="Muestra la foto o PDF original del albarán emparejado (desde local o historial GitHub).",
                        ):
                            _render_visor_albaranes_cruce(r)

                    col_act1, col_act2 = st.columns(2)
                    with col_act1:
                        puede_guardar = sem in ("VERDE", "AZUL")
                        if not puede_guardar:
                            forzar_v = st.checkbox(
                                "🔐 Confirmo revisión y validar igualmente esta factura",
                                value=False,
                                key=f"chk_val_force_{idx_r}_{r['archivo']}",
                            )
                        else:
                            forzar_v = True
                        if st.button(
                            "✅ Guardar Factura Validada",
                            type="primary" if sem in ("VERDE", "AZUL") else "secondary",
                            disabled=not forzar_v,
                            key=f"btn_save_fac_{idx_r}_{r['archivo']}",
                            use_container_width=True,
                        ):
                            restantes = [item for idx_item, item in enumerate(res_list) if idx_item != idx_r]
                            id_g = guardar_factura_validada(r, archivo_nombre=r["archivo"])
                            rutas_del_cola = []
                            if r.get("es_cola") and r.get("archivo"):
                                base_arch_s = r.get("archivo_origen") or r["archivo"].split(" [Doc ")[0]
                                todavia_en_lote = any(
                                    (rem.get("archivo_origen") or str(rem.get("archivo") or "").split(" [Doc ")[0]) == base_arch_s
                                    for rem in restantes
                                )
                                if not todavia_en_lote:
                                    p_cola = os.path.join(CARPETA_ENTRADA_FACTURAS, base_arch_s)
                                    if os.path.isfile(p_cola):
                                        try:
                                            os.remove(p_cola)
                                        except Exception:
                                            pass
                                        rutas_del_cola.append(f"Entrada_Facturas/{base_arch_s}")
                            for fn_purg in _purgar_cola_ya_validada(eliminar_nube=False):
                                rutas_del_cola.append(f"Entrada_Facturas/{fn_purg}")
                            _sync_facturas_csv_con_aviso(
                                ["Registro_Facturas_Validadas.csv"],
                                eliminar_rutas=list(dict.fromkeys(rutas_del_cola)) or None,
                                commit_msg=f"Validar factura {r['proveedor']} {r['numero_factura']} ({id_g})",
                            )
                            st.session_state["resultados_validacion_facturas"] = restantes
                            st.session_state["facturas_uploader_nonce"] = nonce_up + 1
                            st.session_state["factura_guardada_flash"] = (
                                f"💾 Factura **{r['proveedor']} ({r['numero_factura'] or r['archivo']})** guardada como **{id_g}** "
                                f"en `Registro_Facturas_Validadas.csv` y casilla de subida liberada."
                            )
                            st.rerun()
                    with col_act2:
                        if sem not in ("VERDE", "AZUL"):
                            if st.button("🔔 Avisar Incidencia por Telegram", key=f"btn_tg_fac_{idx_r}_{r['archivo']}", use_container_width=True):
                                txt_tg = (
                                    f"🧾 <b>INCIDENCIA FACTURA ({html.escape(str(sem))})</b>\n"
                                    f"🏢 <b>Proveedor:</b> {html.escape(str(r.get('proveedor') or '-'))}\n"
                                    f"📄 <b>Factura Nº:</b> {html.escape(str(r.get('numero_factura') or '-'))} ({html.escape(str(r.get('fecha_factura') or '-'))})\n"
                                    f"💶 <b>Base Factura:</b> {r['base_imponible_factura']:.2f} € | <b>Albaranes App:</b> {r['base_albaranes_app']:.2f} € ({r['diferencia_total']:+.2f} €)\n"
                                    f"⚠️ <b>Motivos:</b> {html.escape('; '.join(r.get('motivos') or []))}"
                                )
                                try:
                                    from sync_repo import enviar_telegram_seguro
                                    ok_tg = enviar_telegram_seguro(txt_tg)
                                    if ok_tg:
                                        st.success("📲 Aviso enviado por Telegram.")
                                    else:
                                        st.error("No se pudo enviar el aviso por Telegram.")
                                except Exception as e_tg:
                                    st.error(f"Error Telegram: {e_tg}")

    with tab_buzon:
        st.subheader("📬 Bandeja de Correo Directa (IMAP `encargado@blitzfood.es`)")
        if cfg_imap["configured"]:
            st.success(
                f"🟢 **Conectado en modo solo lectura** a `{cfg_imap['user']}` (`{cfg_imap['host']}:{cfg_imap['port']}`)."
                + (f" Filtrando remitente: `{cfg_imap['from_filter']}`." if cfg_imap["from_filter"] else " Sin filtro de remitente fijo.")
            )
            if not res_sync_imap.get("ok") and res_sync_imap.get("error"):
                st.error(f"Error al consultar el buzón IMAP: {res_sync_imap['error']}")
        else:
            st.warning(
                "⚠️ **Faltan las credenciales del correo en Secrets.** Añade estas líneas en `.streamlit/secrets.toml` "
                "(y en Streamlit Cloud -> Settings -> Secrets):"
            )
            st.code(
                'FACTURAS_IMAP_USER = "encargado@blitzfood.es"\n'
                'FACTURAS_IMAP_PASSWORD = "TU_CONTRASENA_DEL_CORREO"\n'
                'FACTURAS_IMAP_FROM = "correo_de_mayte@..."  # Opcional (recomendado)',
                language="toml",
            )

        col_bz1, col_bz2 = st.columns([2, 1])
        with col_bz1:
            if "imap_from_override" not in st.session_state:
                st.session_state["imap_from_override"] = cfg_imap.get("from_filter", "")
            st.text_input(
                "Filtrar correos por remitente (opcional, ej. correo de Mayte):",
                key="imap_from_override",
                help="Si lo dejas en blanco traerá adjuntos PDF/imagen/ZIP de los últimos 14 días. Puedes poner el email de Mayte.",
            )
            st.metric("Adjuntos esperando en `Entrada_Facturas`", len(archivos_cola))
            if archivos_cola:
                st.write("**Archivos en cola:**")
                for fn_q in archivos_cola:
                    st.markdown(f"- `Entrada_Facturas/{fn_q}`")
            else:
                st.info("No hay facturas pendientes en `Entrada_Facturas` ahora mismo.")
        with col_bz2:
            st.markdown("<div style='height:26px;'></div>", unsafe_allow_html=True)
            if st.button("🔄 Comprobar correo ahora", key="btn_sync_buzon_tab", type="primary", use_container_width=True):
                sincronizar_entrada_facturas_desde_github(force=True)
                res_manual = sincronizar_entrada_facturas_imap(
                    force=True,
                    dias=45,
                    ignorar_vistos=True,
                    remitente_override=st.session_state.get("imap_from_override"),
                )
                if res_manual.get("ok"):
                    st.success(f"Correo revisado ({len(res_manual.get('descargados') or [])} nuevas descargadas).")
                elif res_manual.get("error"):
                    st.error(f"Error IMAP: {res_manual['error']}")
                st.rerun()
            if st.button("🔁 Re-escanear últimos 45 días", key="btn_rescan_imap_14d", use_container_width=True, help="Vuelve a mirar correos de los últimos 45 días aunque ya se hubieran descargado antes (omite las ya guardadas como validadas)."):
                res_re = sincronizar_entrada_facturas_imap(
                    force=True,
                    dias=45,
                    remitente_override=st.session_state.get("imap_from_override"),
                    ignorar_vistos=True,
                )
                if res_re.get("error"):
                    st.error(f"Error IMAP: {res_re['error']}")
                st.rerun()

    with tab_hist:
        flash_h = st.session_state.pop("hist_fac_flash", "")
        if flash_h:
            st.success(flash_h)
        warn_h = st.session_state.pop("facturas_sync_warning", "")
        if warn_h:
            st.warning(warn_h)
        vals = cargar_facturas_validadas()
        if vals and pd is not None:
            df_h = pd.DataFrame(vals)
            for col_n in ("Base_Imponible_Factura", "Total_Factura", "Base_Albaranes_App", "Diferencia"):
                if col_n in df_h.columns:
                    df_h[col_n] = pd.to_numeric(df_h[col_n].astype(str).str.replace(",", "."), errors="coerce").fillna(0.0)

            def _extraer_mes_fac(f_str):
                dt_f = _parse_fecha_fac(f_str)
                return dt_f.strftime("%m/%Y") if dt_f else ""

            df_h["_Mes_Fac"] = df_h.get("Fecha_Factura", pd.Series(dtype=str)).apply(_extraer_mes_fac) if "Fecha_Factura" in df_h.columns else ""

            cf1, cf2, cf3, cf4 = st.columns(4)
            provs_h = ["Todos"] + sorted({str(x).strip() for x in df_h.get("Proveedor", []) if str(x).strip()})
            ests_h = ["Todos"] + sorted({str(x).strip() for x in df_h.get("Estado_Semaforo", []) if str(x).strip()})
            cens_h = ["Todos"] + sorted({str(x).strip() for x in df_h.get("Centro", []) if str(x).strip()})
            meses_h = ["Todos"] + sorted({str(x).strip() for x in df_h["_Mes_Fac"] if str(x).strip()}, key=lambda m: (m.split("/")[1], m.split("/")[0]) if "/" in m else ("", ""), reverse=True)

            f_prov_h = cf1.selectbox("Proveedor:", provs_h, key="hist_fac_f_prov")
            f_est_h = cf2.selectbox("Semáforo:", ests_h, key="hist_fac_f_est")
            f_cen_h = cf3.selectbox("Centro:", cens_h, key="hist_fac_f_cen")
            f_mes_h = cf4.selectbox("Mes Factura:", meses_h, key="hist_fac_f_mes")

            df_show = df_h.copy()
            if f_prov_h != "Todos":
                df_show = df_show[df_show["Proveedor"].astype(str).str.strip() == f_prov_h]
            if f_est_h != "Todos":
                df_show = df_show[df_show["Estado_Semaforo"].astype(str).str.strip() == f_est_h]
            if f_cen_h != "Todos":
                df_show = df_show[df_show["Centro"].astype(str).str.strip() == f_cen_h]
            if f_mes_h != "Todos":
                df_show = df_show[df_show["_Mes_Fac"] == f_mes_h]

            k1, k2, k3, k4 = st.columns(4)
            k1.metric("Facturas (filtro)", len(df_show))
            k2.metric("Base Imponible Total", f"{df_show['Base_Imponible_Factura'].sum():,.2f} €" if "Base_Imponible_Factura" in df_show.columns else "0.00 €")
            k3.metric("Total Facturado", f"{df_show['Total_Factura'].sum():,.2f} €" if "Total_Factura" in df_show.columns else "0.00 €")
            n_inc = int(df_show["Estado_Semaforo"].isin(["AMARILLO", "ROJO"]).sum()) if "Estado_Semaforo" in df_show.columns else 0
            k4.metric("Incidencias (🟡/🔴)", n_inc)

            cols_vista = [c for c in df_show.columns if c != "_Mes_Fac"]
            st.dataframe(df_show[cols_vista].iloc[::-1], use_container_width=True, hide_index=True)

            with st.expander("✏️ Editar Centro / Notas o Eliminar Factura Validada", expanded=False):
                opciones_ed = list(reversed(vals))
                if opciones_ed:
                    sel_ed = st.selectbox(
                        "Selecciona una factura guardada:",
                        options=opciones_ed,
                        format_func=lambda rv: (
                            f"{rv.get('Id_Factura', '')} · {rv.get('Proveedor', '')} · Fac. {rv.get('Num_Factura', '')} "
                            f"({rv.get('Fecha_Factura', '')}) · {rv.get('Base_Imponible_Factura', '0')} € · [{rv.get('Estado_Semaforo', '')}]"
                        ),
                        key="hist_fac_sel_edit",
                    )
                    id_sel_ed = str(sel_ed.get("Id_Factura", "")).strip()
                    centros_ed_ops = ["Blitz Juan de Borbón", "Blitz Ronda Sur", "Eventos", "General", "Desconocido"]
                    c_val_ed = str(sel_ed.get("Centro") or "Desconocido").strip() or "Desconocido"
                    if c_val_ed not in centros_ed_ops:
                        centros_ed_ops = [c_val_ed] + centros_ed_ops
                    col_ed1, col_ed2 = st.columns([1, 2])
                    nuevo_c_ed = col_ed1.selectbox(
                        "Centro asignado:",
                        options=centros_ed_ops,
                        index=centros_ed_ops.index(c_val_ed),
                        key=f"hist_fac_cen_ed_{id_sel_ed}",
                    )
                    nueva_nota_ed = col_ed2.text_input(
                        "Notas:",
                        value=str(sel_ed.get("Notas") or ""),
                        key=f"hist_fac_nota_ed_{id_sel_ed}",
                    )
                    col_bt1, col_bt2 = st.columns(2)
                    with col_bt1:
                        if st.button("💾 Guardar cambios en historial", key=f"btn_hist_fac_save_{id_sel_ed}", type="primary", use_container_width=True):
                            if actualizar_factura_validada(id_sel_ed, nuevo_centro=nuevo_c_ed, nuevas_notas=nueva_nota_ed):
                                _sync_facturas_csv_con_aviso(["Registro_Facturas_Validadas.csv"], commit_msg=f"Editar factura validada {id_sel_ed}")
                                st.session_state["hist_fac_flash"] = f"✅ Factura `{id_sel_ed}` actualizada correctamente."
                                st.rerun()
                    with col_bt2:
                        conf_del_h = st.checkbox(
                            f"Confirmar borrado de `{id_sel_ed}`",
                            value=False,
                            key=f"chk_hist_fac_del_{id_sel_ed}",
                        )
                        if st.button("🗑️ Eliminar factura del historial", key=f"btn_hist_fac_del_{id_sel_ed}", disabled=not conf_del_h, use_container_width=True):
                            if eliminar_factura_validada(id_sel_ed):
                                _sync_facturas_csv_con_aviso(["Registro_Facturas_Validadas.csv"], commit_msg=f"Eliminar factura errónea {id_sel_ed}")
                                st.session_state["hist_fac_flash"] = f"🗑️ Factura `{id_sel_ed}` eliminada del historial."
                                st.rerun()
        else:
            st.info("Todavía no hay facturas validadas guardadas en `Registro_Facturas_Validadas.csv`.")
