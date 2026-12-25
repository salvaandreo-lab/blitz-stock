# -*- coding: utf-8 -*-
"""
MÓDULO: Cuenta de Resultados y Beneficios (Ventas - Compras - Suministros/Alquileres - Personal)
Blitz Burger / Blitz Food S.L.
"""

import os
import re
import csv
import json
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

from modulo_consumos import (
    _parsear_fecha_o_none,
    normalizar_nombre_centro,
    render_html_seguro,
    ARCHIVO_COMPRAS_ALBARANES,
    ARCHIVO_VENTAS,
    ARCHIVO_VENTAS_DIARIAS,
)
from modulo_facturas import (
    ARCHIVO_FACTURAS_VALIDADAS,
    PROVEEDORES_SIN_ALBARAN,
    _TIPO_GASTO_POR_PROVEEDOR,
    normalizar_proveedor_factura,
    _norm_txt,
)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ARCHIVO_NOMINAS = os.path.join(BASE_DIR, "Registro_Nominas.csv")
ARCHIVO_GASTOS_FIJOS = os.path.join(BASE_DIR, "Registro_Gastos_Fijos.csv")
ARCHIVO_PLANTILLA = os.path.join(BASE_DIR, "Plantilla_Personal.json")
ARCHIVO_EVENTOS = os.path.join(BASE_DIR, "Registro_Eventos_FoodTruck.csv")
ARCHIVO_COMISIONES_DELIVERY = os.path.join(BASE_DIR, "Config_Comisiones_Delivery.json")

CENTROS_BENEFICIOS = ["Blitz Ronda Sur", "Blitz Juan de Borbón", "General", "Eventos"]
CENTROS_DELIVERY = ("Blitz Ronda Sur", "Blitz Juan de Borbón")
PLATAFORMAS_DELIVERY = [
    ("Uber Eats", "Uber_Eats"),
    ("Glovo", "Glovo"),
    ("Just Eat", "Just_Eat"),
]


def _default_config_comisiones():
    return {
        "incluye_iva_21": True,
        "plataformas": {
            nombre: {c: 0.0 for c in CENTROS_DELIVERY}
            for nombre, _ in PLATAFORMAS_DELIVERY
        },
    }


def cargar_config_comisiones(ruta=None):
    """Carga porcentajes de comisión delivery por plataforma y centro desde JSON."""
    cfg = _default_config_comisiones()
    src = ruta or ARCHIVO_COMISIONES_DELIVERY
    if os.path.isfile(src):
        try:
            with open(src, "r", encoding="utf-8") as f:
                raw = json.load(f) or {}
            cfg["incluye_iva_21"] = bool(raw.get("incluye_iva_21", True))
            plats = raw.get("plataformas") or {}
            for nombre, _ in PLATAFORMAS_DELIVERY:
                p_in = plats.get(nombre) or {}
                for c in CENTROS_DELIVERY:
                    cfg["plataformas"][nombre][c] = round(max(0.0, float(p_in.get(c, 0.0) or 0.0)), 2)
        except Exception:
            pass
    return cfg


def guardar_config_comisiones(cfg, ruta=None):
    """Guarda Config_Comisiones_Delivery.json normalizando estructura y decimales."""
    dst = ruta or ARCHIVO_COMISIONES_DELIVERY
    clean = _default_config_comisiones()
    clean["incluye_iva_21"] = bool((cfg or {}).get("incluye_iva_21", True))
    plats = (cfg or {}).get("plataformas") or {}
    for nombre, _ in PLATAFORMAS_DELIVERY:
        p_in = plats.get(nombre) or {}
        for c in CENTROS_DELIVERY:
            clean["plataformas"][nombre][c] = round(max(0.0, float(p_in.get(c, 0.0) or 0.0)), 2)
    with open(dst, "w", encoding="utf-8") as f:
        json.dump(clean, f, ensure_ascii=False, indent=2)
    return clean
CATEGORIAS_GASTOS_FIJOS = [
    "Alquiler",
    "Suministros",
    "Seguros / Gestoría",
    "Personal / Otros",
    "Otros Fijos",
]

MESES_ES = {
    1: "Enero", 2: "Febrero", 3: "Marzo", 4: "Abril",
    5: "Mayo", 6: "Junio", 7: "Julio", 8: "Agosto",
    9: "Septiembre", 10: "Octubre", 11: "Noviembre", 12: "Diciembre",
}
MESES_ES_INV = {v.lower(): k for k, v in MESES_ES.items()}

CABECERA_NOMINAS = [
    "Mes", "NIF", "Trabajador", "Puesto", "Dias", "Periodo", "Centro",
    "Tipo_Contrato", "Total_Devengado", "Aportacion_AT_Especie", "Liquido",
    "SS_Trabajador", "IRPF", "SS_Empresa", "Coste_Total", "Secuencia", "Archivo_Origen",
]

CABECERA_GASTOS_FIJOS = [
    "Id_Gasto", "Mes", "Centro", "Categoria", "Concepto",
    "Base_Imponible", "IVA_Pct", "Total_Con_IVA", "Recurrente", "Notas",
]


def _num_es(val):
    if val is None:
        return 0.0
    if isinstance(val, (int, float)):
        return float(val)
    s = str(val).strip().replace("€", "").replace(" ", "")
    if not s:
        return 0.0
    if "," in s and "." in s:
        if s.rfind(",") > s.rfind("."):
            s = s.replace(".", "").replace(",", ".")
        else:
            s = s.replace(",", "")
    elif "," in s:
        s = s.replace(",", ".")
    try:
        return float(s)
    except Exception:
        return 0.0


def normalizar_centro_beneficios(centro_raw):
    raw = str(centro_raw or "").strip()
    low = _norm_txt(raw)
    if not low or low == "desconocido":
        return "General"
    if "general" in low or "sede" in low or "salvador" in low or "direccion" in low:
        return "General"
    if "evento" in low or "food truck" in low or "foodtruck" in low:
        return "Eventos"
    norm_c = normalizar_nombre_centro(raw)
    if norm_c in ("Blitz Ronda Sur", "Blitz Juan de Borbón"):
        return norm_c
    if "eventos" in norm_c.lower():
        return "Eventos"
    return "General"


def _etiqueta_mes(ym):
    if ym == "TODOS":
        return "Todos los meses (Acumulado)"
    try:
        y, m = ym.split("-")
        return f"{MESES_ES.get(int(m), m)} {y}"
    except Exception:
        return ym


def cargar_plantilla_personal(ruta_json=None):
    ruta = ruta_json or ARCHIVO_PLANTILLA
    if not os.path.isfile(ruta):
        return {}
    try:
        with open(ruta, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def guardar_plantilla_personal(plantilla, ruta_json=None):
    ruta = ruta_json or ARCHIVO_PLANTILLA
    with open(ruta, "w", encoding="utf-8") as f:
        json.dump(plantilla, f, ensure_ascii=False, indent=2)


def _asegurar_csv_con_cabecera(ruta, cabecera):
    if not os.path.isfile(ruta) or os.path.getsize(ruta) == 0:
        with open(ruta, "w", newline="", encoding="utf-8-sig") as f:
            csv.writer(f).writerow(cabecera)


def cargar_nominas(ruta_csv=None):
    ruta = ruta_csv or ARCHIVO_NOMINAS
    if not os.path.isfile(ruta):
        return []
    filas = []
    with open(ruta, "r", encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            filas.append({
                "Mes": str(r.get("Mes", "")).strip(),
                "NIF": str(r.get("NIF", "")).strip().upper(),
                "Trabajador": str(r.get("Trabajador", "")).strip(),
                "Puesto": str(r.get("Puesto", "")).strip(),
                "Dias": int(float(r.get("Dias") or 0)),
                "Periodo": str(r.get("Periodo", "")).strip(),
                "Centro": normalizar_centro_beneficios(r.get("Centro", "")),
                "Tipo_Contrato": str(r.get("Tipo_Contrato", "Fijo")).strip() or "Fijo",
                "Total_Devengado": round(_num_es(r.get("Total_Devengado")), 2),
                "Aportacion_AT_Especie": round(_num_es(r.get("Aportacion_AT_Especie")), 2),
                "Liquido": round(_num_es(r.get("Liquido")), 2),
                "SS_Trabajador": round(_num_es(r.get("SS_Trabajador")), 2),
                "IRPF": round(_num_es(r.get("IRPF")), 2),
                "SS_Empresa": round(_num_es(r.get("SS_Empresa")), 2),
                "Coste_Total": round(_num_es(r.get("Coste_Total")), 2),
                "Secuencia": str(r.get("Secuencia", "")).strip(),
                "Archivo_Origen": str(r.get("Archivo_Origen", "")).strip(),
            })
    return filas


def guardar_nominas_mes(mes_ym, filas_nuevas, ruta_csv=None, ruta_plantilla=None):
    ruta = ruta_csv or ARCHIVO_NOMINAS
    _asegurar_csv_con_cabecera(ruta, CABECERA_NOMINAS)
    existentes = cargar_nominas(ruta)
    claves_nuevas = {
        (f.get("Mes") or mes_ym, str(f.get("NIF", "")).strip().upper(), str(f.get("Secuencia", "")).strip())
        for f in filas_nuevas
    }
    # Si se reemplaza un mes completo desde PDF, eliminar duplicados de ese mes y (NIF, Secuencia)
    conservadas = [
        r for r in existentes
        if not (r["Mes"] == mes_ym and ((r["Mes"], r["NIF"], r["Secuencia"]) in claves_nuevas or any(fn.get("Archivo_Origen") == r.get("Archivo_Origen") and fn.get("Archivo_Origen") for fn in filas_nuevas)))
    ]
    plantilla = cargar_plantilla_personal(ruta_plantilla)
    combinadas = conservadas + filas_nuevas
    with open(ruta, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(CABECERA_NOMINAS)
        for r in combinadas:
            w.writerow([
                r.get("Mes", mes_ym),
                r.get("NIF", ""),
                r.get("Trabajador", ""),
                r.get("Puesto", ""),
                int(r.get("Dias", 0) or 0),
                r.get("Periodo", ""),
                normalizar_centro_beneficios(r.get("Centro", "General")),
                r.get("Tipo_Contrato", "Fijo"),
                f"{float(r.get('Total_Devengado', 0.0)):.2f}",
                f"{float(r.get('Aportacion_AT_Especie', 0.0)):.2f}",
                f"{float(r.get('Liquido', 0.0)):.2f}",
                f"{float(r.get('SS_Trabajador', 0.0)):.2f}",
                f"{float(r.get('IRPF', 0.0)):.2f}",
                f"{float(r.get('SS_Empresa', 0.0)):.2f}",
                f"{float(r.get('Coste_Total', 0.0)):.2f}",
                r.get("Secuencia", ""),
                r.get("Archivo_Origen", ""),
            ])
            nif_k = str(r.get("NIF", "")).strip().upper()
            if nif_k:
                plantilla[nif_k] = {
                    "trabajador": r.get("Trabajador", ""),
                    "centro": normalizar_centro_beneficios(r.get("Centro", "General")),
                    "tipo_contrato": r.get("Tipo_Contrato", "Fijo"),
                }
    guardar_plantilla_personal(plantilla, ruta_plantilla)
    return len(filas_nuevas)


def cargar_gastos_fijos(ruta_csv=None):
    ruta = ruta_csv or ARCHIVO_GASTOS_FIJOS
    if not os.path.isfile(ruta):
        return []
    filas = []
    with open(ruta, "r", encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            filas.append({
                "Id_Gasto": str(r.get("Id_Gasto", "")).strip(),
                "Mes": str(r.get("Mes", "")).strip(),
                "Centro": normalizar_centro_beneficios(r.get("Centro", "")),
                "Categoria": str(r.get("Categoria", "Otros Fijos")).strip() or "Otros Fijos",
                "Concepto": str(r.get("Concepto", "")).strip(),
                "Base_Imponible": round(_num_es(r.get("Base_Imponible")), 2),
                "IVA_Pct": round(_num_es(r.get("IVA_Pct")), 2),
                "Total_Con_IVA": round(_num_es(r.get("Total_Con_IVA")), 2),
                "Recurrente": str(r.get("Recurrente", "Si")).strip() or "Si",
                "Notas": str(r.get("Notas", "")).strip(),
            })
    return filas


def _escribir_gastos_fijos(filas, ruta_csv=None):
    ruta = ruta_csv or ARCHIVO_GASTOS_FIJOS
    with open(ruta, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(CABECERA_GASTOS_FIJOS)
        for r in filas:
            w.writerow([
                r.get("Id_Gasto", ""),
                r.get("Mes", ""),
                normalizar_centro_beneficios(r.get("Centro", "General")),
                r.get("Categoria", "Otros Fijos"),
                r.get("Concepto", ""),
                f"{float(r.get('Base_Imponible', 0.0)):.2f}",
                f"{float(r.get('IVA_Pct', 0.0)):.2f}",
                f"{float(r.get('Total_Con_IVA', 0.0)):.2f}",
                r.get("Recurrente", "Si"),
                r.get("Notas", ""),
            ])


def agregar_gasto_fijo(mes_ym, centro, categoria, concepto, base_imponible, iva_pct=21.0, recurrente="Si", notas="", ruta_csv=None):
    ruta = ruta_csv or ARCHIVO_GASTOS_FIJOS
    _asegurar_csv_con_cabecera(ruta, CABECERA_GASTOS_FIJOS)
    filas = cargar_gastos_fijos(ruta)
    ahora = datetime.datetime.now()
    base_id = f"GF-{ahora.strftime('%y%m%d%H%M%S')}-{ahora.microsecond // 1000:03d}"
    ids_ex = {r.get("Id_Gasto", "") for r in filas}
    id_g = base_id
    suf = 1
    while id_g in ids_ex:
        id_g = f"{base_id}-{suf}"
        suf += 1
    bi = round(float(base_imponible or 0.0), 2)
    iva_p = round(float(iva_pct or 0.0), 2)
    tot = round(bi * (1.0 + iva_p / 100.0), 2)
    filas.append({
        "Id_Gasto": id_g,
        "Mes": mes_ym,
        "Centro": normalizar_centro_beneficios(centro),
        "Categoria": categoria,
        "Concepto": str(concepto or "").strip(),
        "Base_Imponible": bi,
        "IVA_Pct": iva_p,
        "Total_Con_IVA": tot,
        "Recurrente": "Si" if recurrente else "No",
        "Notas": str(notas or "").strip(),
    })
    _escribir_gastos_fijos(filas, ruta)
    return id_g


def eliminar_gasto_fijo(id_gasto, ruta_csv=None):
    ruta = ruta_csv or ARCHIVO_GASTOS_FIJOS
    filas = cargar_gastos_fijos(ruta)
    filtradas = [r for r in filas if r["Id_Gasto"] != id_gasto]
    if len(filtradas) != len(filas):
        _escribir_gastos_fijos(filtradas, ruta)
        return True
    return False


def copiar_gastos_recurrentes_mes_anterior(mes_destino, ruta_csv=None):
    ruta = ruta_csv or ARCHIVO_GASTOS_FIJOS
    filas = cargar_gastos_fijos(ruta)
    if not re.match(r"^\d{4}-\d{2}$", str(mes_destino or "")):
        return 0
    ya_en_destino = {(r["Centro"], r["Categoria"], _norm_txt(r["Concepto"])) for r in filas if r["Mes"] == mes_destino}
    grupos_prev = {}
    for r in filas:
        if r["Mes"] and r["Mes"] < mes_destino:
            clave = (r["Centro"], r["Categoria"], _norm_txt(r["Concepto"]))
            grupos_prev.setdefault(clave, []).append(r)
    copiados = 0
    for clave, lista in grupos_prev.items():
        if clave in ya_en_destino:
            continue
        ultimo = sorted(lista, key=lambda x: x["Mes"])[-1]
        if not str(ultimo.get("Recurrente", "Si")).lower().startswith("s"):
            continue
        agregar_gasto_fijo(
            mes_destino,
            ultimo["Centro"],
            ultimo["Categoria"],
            ultimo["Concepto"],
            ultimo["Base_Imponible"],
            ultimo["IVA_Pct"],
            recurrente="Si",
            notas=ultimo.get("Notas", ""),
            ruta_csv=ruta,
        )
        ya_en_destino.add(clave)
        copiados += 1
    return copiados


def parsear_pagina_nomina_texto(texto_pag, archivo_origen="", plantilla=None):
    """
    Extrae deterministamente los datos contables de una hoja oficial de nómina de Blitz Food S.L.
    Devuelve dict normalizado o None si la página no corresponde a una nómina válida.
    """
    txt = str(texto_pag or "")
    if "total devengado" not in txt.lower() and "total líquido" not in txt.lower() and "total liquido" not in txt.lower():
        return None

    plantilla = plantilla if isinstance(plantilla, dict) else cargar_plantilla_personal()
    lines = [l.strip() for l in txt.splitlines() if l.strip()]

    # 1. Mes / Año -> YYYY-MM
    mes_ym = ""
    for ln in lines[:20]:
        m_ma = re.search(r"\b(0?[1-9]|1[0-2])\s*/\s*(2\.?\d{3})\b", ln)
        if m_ma:
            mes_num = int(m_ma.group(1))
            ano_num = int(m_ma.group(2).replace(".", ""))
            mes_ym = f"{ano_num:04d}-{mes_num:02d}"
            break
    if not mes_ym:
        m_per = re.search(r"de\s+([A-Za-záéíóúñ]+)\s+de\s+(2\.?\d{3})", txt, re.IGNORECASE)
        if m_per:
            m_num = MESES_ES_INV.get(m_per.group(1).lower(), 0)
            a_num = int(m_per.group(2).replace(".", ""))
            if m_num:
                mes_ym = f"{a_num:04d}-{m_num:02d}"

    # 2. NIF, Código/Secuencia, Días, Periodo, Trabajador, Puesto
    m_nif = re.search(r"N\.?I\.?F\.?\s*[:.]?\s*([A-Z0-9]{8,10})", txt, re.IGNORECASE)
    nif = m_nif.group(1).upper() if m_nif else ""

    m_sec = re.search(r"\b(\d{6}\s*/\s*\d{3})\b", txt)
    secuencia = re.sub(r"\s+", "", m_sec.group(1)) if m_sec else ""
    if not secuencia:
        m_tr = re.search(r"TRABAJADOR:\s*(\d+)", txt, re.IGNORECASE)
        m_sq = re.search(r"SECUENCIA:\s*(\d+)", txt, re.IGNORECASE)
        if m_tr and m_sq:
            secuencia = f"{m_tr.group(1)}/{m_sq.group(1)}"

    m_dias = re.search(r"Total\s+d[ií]as\s*[:.]?\s*(\d{1,2})", txt, re.IGNORECASE)
    dias = int(m_dias.group(1)) if m_dias else 0

    m_per_full = re.search(r"(Del\s+\d{1,2}\s+al\s+\d{1,2}\s+de\s+[A-Za-záéíóúñ]+\s+de\s+[0-9.]+)", txt, re.IGNORECASE)
    periodo = m_per_full.group(1).replace("2.02", "202").strip() if m_per_full else ""

    trabajador = ""
    puesto = ""
    for i, ln in enumerate(lines[:30]):
        if re.match(r"^[A-ZÁÉÍÓÚÑ][A-ZÁÉÍÓÚÑ\s]+,\s*[A-ZÁÉÍÓÚÑ\s]+$", ln) and "BLITZ" not in ln:
            trabajador = ln.strip()
            if i + 1 < len(lines) and not any(k in lines[i + 1].upper() for k in ("EMPRESA", "CENTRO", "30/")):
                puesto = lines[i + 1].strip()
            break
    if not trabajador and nif in plantilla:
        trabajador = plantilla[nif].get("trabajador", "")

    # 3. Total Devengado, Total Deducciones, Total Líquido (validados por Devengado - Deducciones == Liquido)
    num_pat = r"(\d{1,3}(?:\.\d{3})*,\d{2})"
    devengado = 0.0
    deducciones = 0.0
    liquido = 0.0

    # Buscar ventana alrededor de "Total Devengado"
    idx_td = next((i for i, l in enumerate(lines) if "total devengado" in l.lower()), -1)
    if idx_td != -1:
        bloque_td = " ".join(lines[idx_td:min(len(lines), idx_td + 18)])
        nums_td = [_num_es(x) for x in re.findall(num_pat, bloque_td)]
        encontrado = False
        for i_a in range(len(nums_td)):
            for i_b in range(i_a + 1, len(nums_td)):
                for i_c in range(i_b + 1, len(nums_td)):
                    a, b, c = nums_td[i_a], nums_td[i_b], nums_td[i_c]
                    if a > 0 and abs((a - b) - c) <= 0.03:
                        devengado, deducciones, liquido = a, b, c
                        encontrado = True
                        break
                if encontrado:
                    break
            if encontrado:
                break

    # 4. Aportación Empresa AT (especie) & IRPF
    especie_at = 0.0
    irpf = 0.0
    for ln in lines:
        low_l = ln.lower()
        if "aportación empresa at" in low_l or "aportacion empresa at" in low_l:
            ns = re.findall(num_pat, ln)
            if ns:
                especie_at = _num_es(ns[-1])
        elif "descuento irpf" in low_l:
            ns = re.findall(num_pat, ln)
            if ns:
                irpf = _num_es(ns[-1])

    # 5. Aportación del Trabajador (SS Trab.) y Aportación de la Empresa (SS Empresa) en cuadro inferior
    ss_trab = 0.0
    ss_emp = 0.0
    for ln in lines:
        low_l = ln.lower()
        if "descuento seg. social" in low_l:
            ns = re.findall(num_pat, ln)
            if ns:
                ss_trab = _num_es(ns[-1])

    idx_tot = next((i for i, l in enumerate(lines) if l.strip().lower() == "totales" or "cotización adicional mei" in l.lower()), -1)
    if idx_tot != -1:
        # En la tabla inferior, Totales muestra ss_trab y ss_emp; además MEI termina la tabla con ss_emp al final o cerca de Totales
        bloque_bot = " ".join(lines[max(0, idx_tot - 4):min(len(lines), idx_tot + 12)])
        nums_bot = [_num_es(x) for x in re.findall(num_pat, bloque_bot)]
        # Buscar las dos aportaciones de MEI (4 valores en fila MEI: base_t, 0.15, ap_t, base_e, 0.75, ap_e) o pares de Totales
        # Más fiable: sumar Contingencias Comunes, AT/EP, Desempleo/FOGASA y MEI de la empresa o buscar el importe SS_Emp
        m_cc = re.search(r"Contingencias\s+Comunes.*?" + num_pat + r"\s+23,60\s+" + num_pat, bloque_bot, re.IGNORECASE)
        if not m_cc:
            # En OCR los números aparecen agrupados: buscar en la parte final las sumas de empresa
            cands_emp = [v for v in nums_bot if 15.0 <= v <= 3000.0 and abs(v - ss_trab) > 1.0]
            # Comprobar qué candidato coincide mejor con suma ~32.15% de la base
            m_base = re.search(r"23,60", " ".join(lines))
            if ss_trab > 0:
                # La SS Empresa suele ser ~4.5x - 5.2x la SS Trabajador
                cands_ord = sorted(cands_emp, key=lambda v: abs((v / ss_trab) - 4.9))
                if cands_ord:
                    ss_emp = cands_ord[0]

    # Cálculo exacto alternativo de SS Empresa sumando las 4 líneas del bloque derecho si está en OCR lineal
    txt_flat = " ".join(lines)
    m_mei = re.search(r"Cotizaci[oó]n\s+Adicional\s+MEI\s+" + num_pat + r"\s+0,15\s+" + num_pat + r"\s+" + num_pat + r"\s+0,75\s+" + num_pat, txt_flat, re.IGNORECASE)
    if m_mei:
        base_emp = _num_es(m_mei.group(3))
        ap_mei_e = _num_es(m_mei.group(4))
        # Calcular 23.60% + 1.50% + (6.30% ó 7.50%) + MEI sobre base_emp si el OCR desordenó la línea Totales
        ap_cc = round(base_emp * 0.2360, 2)
        ap_at = round(base_emp * 0.0150, 2)
        tasa_des = 0.0750 if ("7,50" in txt_flat and dias < 30) else 0.0630
        ap_des = round(base_emp * tasa_des, 2)
        ss_emp_calc = round(ap_cc + ap_at + ap_des + ap_mei_e, 2)
        # Preferir el valor exacto si aparece en nums_bot dentro de ±0.03
        exacto = next((v for v in re.findall(num_pat, txt_flat) if abs(_num_es(v) - ss_emp_calc) <= 0.03), None)
        ss_emp = _num_es(exacto) if exacto else ss_emp_calc

    if ss_trab == 0.0 and m_mei:
        ss_trab = round(_num_es(m_mei.group(1)) * 0.047 + _num_es(m_mei.group(1)) * 0.0165 + _num_es(m_mei.group(2)), 2)

    coste_total = round(devengado + ss_emp, 2)
    info_p = plantilla.get(nif, {})
    centro_def = normalizar_centro_beneficios(info_p.get("centro", "")) if info_p else (
        "Eventos" if (dias and dias < 25) else "General"
    )
    tipo_def = info_p.get("tipo_contrato") or ("Extra" if (dias and dias < 25) else "Fijo")

    if not nif and not trabajador and devengado == 0.0:
        return None

    return {
        "Mes": mes_ym,
        "NIF": nif,
        "Trabajador": trabajador or f"TRABAJADOR {nif}".strip(),
        "Puesto": puesto,
        "Dias": dias,
        "Periodo": periodo,
        "Centro": centro_def,
        "Tipo_Contrato": tipo_def,
        "Total_Devengado": round(devengado, 2),
        "Aportacion_AT_Especie": round(especie_at, 2),
        "Liquido": round(liquido, 2),
        "SS_Trabajador": round(ss_trab, 2),
        "IRPF": round(irpf, 2),
        "SS_Empresa": round(ss_emp, 2),
        "Coste_Total": coste_total,
        "Secuencia": secuencia,
        "Archivo_Origen": archivo_origen,
    }


def parsear_nominas_pdf(raw_bytes, nombre_archivo=""):
    """Parsea todas las hojas de un PDF mensual de nóminas con PyMuPDF."""
    import fitz
    plantilla = cargar_plantilla_personal()
    doc = fitz.open(stream=raw_bytes, filetype="pdf")
    resultados = []
    paginas_sin_leer = []
    try:
        for idx, pag in enumerate(doc, 1):
            txt = pag.get_text("text") or ""
            parsed = parsear_pagina_nomina_texto(txt, archivo_origen=nombre_archivo, plantilla=plantilla)
            if parsed:
                resultados.append(parsed)
            else:
                paginas_sin_leer.append(idx)
    finally:
        doc.close()
    return resultados, paginas_sin_leer


def _mes_de_fecha(fecha_str, fallback_texto=""):
    """Extrae YYYY-MM sin recurrir jamás a la fecha de hoy si el texto no es una fecha válida."""
    f = _parsear_fecha_o_none(fecha_str)
    if f is not None:
        return f"{f.year:04d}-{f.month:02d}"
    for cand in (fecha_str, fallback_texto):
        txt = str(cand or "").strip()
        if not txt:
            continue
        m_full = re.search(r"(\d{1,2}[-/\.]\d{1,2}[-/\.]\d{2,4})", txt)
        if m_full:
            f2 = _parsear_fecha_o_none(m_full.group(1))
            if f2 is not None:
                return f"{f2.year:04d}-{f2.month:02d}"
        m_my = re.search(r"[-/]\s*(0?[1-9]|1[0-2])\s*[-/]\s*(20\d{2})", txt)
        if m_my:
            return f"{int(m_my.group(2)):04d}-{int(m_my.group(1)):02d}"
        low = txt.lower()
        for nom_mes, num_mes in MESES_ES_INV.items():
            if nom_mes in low:
                m_yr = re.search(r"(20\d{2})", txt) or re.search(r"(20\d{2})", str(fallback_texto or ""))
                if m_yr:
                    return f"{int(m_yr.group(1)):04d}-{num_mes:02d}"
    return ""


def _es_factura_delivery_comision(row_fv):
    prov_n = _norm_txt(normalizar_proveedor_factura(row_fv.get("Proveedor", "")))
    return any(k in prov_n for k in ("just eat", "justeat", "glovo", "uber eats", "ubereats", "uber portier"))


def _es_factura_fijo_o_suministro(row_fv):
    if _es_factura_delivery_comision(row_fv):
        return False
    sem = str(row_fv.get("Estado_Semaforo", "") or "").strip().upper()
    if sem == "AZUL":
        return True
    prov_canon = normalizar_proveedor_factura(row_fv.get("Proveedor", ""))
    prov_n = _norm_txt(prov_canon)
    try:
        import modulo_proveedores as _mp
        sin_dyn = _mp.obtener_reglas_dinamicas().get("sin_albaran_canons") or set()
        if prov_n in sin_dyn:
            return True
        merc_dyn = _mp.obtener_reglas_dinamicas().get("mercancia_canons") or set()
        if prov_n in merc_dyn:
            return False
    except Exception:
        pass
    return prov_n in PROVEEDORES_SIN_ALBARAN or any(p in prov_n for p in PROVEEDORES_SIN_ALBARAN)


def _categoria_factura_fija(row_fv):
    prov_canon = normalizar_proveedor_factura(row_fv.get("Proveedor", ""))
    notas = str(row_fv.get("Notas", "") or "").lower()
    if "alquiler" in notas or "arrendamiento" in notas:
        return "Alquiler"
    if "prevenc" in notas or "médic" in notas or "medic" in notas or prov_canon == "Avanta Prevención":
        return "Personal / Prevención"
    if "asesor" in notas or "abogad" in notas or prov_canon == "Gálvez Abogados":
        return "Seguros / Gestoría"
    try:
        import modulo_proveedores as _mp
        sub_dyn = (_mp.obtener_reglas_dinamicas().get("tipo_gasto_map") or {}).get(prov_canon)
        if sub_dyn and sub_dyn != "-":
            return sub_dyn
    except Exception:
        pass
    return _TIPO_GASTO_POR_PROVEEDOR.get(prov_canon, "Suministros")


def cargar_eventos_foodtruck():
    if not os.path.isfile(ARCHIVO_EVENTOS):
        return []
    out = []
    with open(ARCHIVO_EVENTOS, "r", encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            f_str = str(r.get("Fecha", "")).strip()
            ym = _mes_de_fecha(f_str, r.get("Archivo_Origen", ""))
            if not ym:
                continue
            ventas = _num_es(r.get("Ventas_Total"))
            com_pct = _num_es(r.get("Comision_Pct"))
            comision = round(ventas * (com_pct / 100.0), 2)
            out.append({
                "Id_Evento": r.get("Id_Evento", ""),
                "Mes": ym,
                "Fecha": f_str,
                "Nombre_Evento": r.get("Nombre_Evento", ""),
                "Ventas": round(ventas, 2),
                "Gasto_Genero": round(_num_es(r.get("Gasto_Genero")) + _num_es(r.get("Coste_Regaladas")), 2),
                "Comision": comision,
                "Gastos_Extras": round(_num_es(r.get("Gastos_Extras")), 2),
                "Personal_Excel": round(_num_es(r.get("Coste_Personal")), 2),
            })
    return out


def listar_meses_disponibles():
    meses = set()
    if os.path.isfile(ARCHIVO_VENTAS_DIARIAS):
        with open(ARCHIVO_VENTAS_DIARIAS, "r", encoding="utf-8-sig") as f:
            for r in csv.DictReader(f):
                ym = _mes_de_fecha(r.get("Fecha", ""))
                if ym:
                    meses.add(ym)
    if os.path.isfile(ARCHIVO_COMPRAS_ALBARANES):
        with open(ARCHIVO_COMPRAS_ALBARANES, "r", encoding="utf-8-sig") as f:
            for r in csv.DictReader(f):
                ym = _mes_de_fecha(r.get("Fecha", ""))
                if ym:
                    meses.add(ym)
    for r in cargar_nominas():
        if r["Mes"]:
            meses.add(r["Mes"])
    for r in cargar_gastos_fijos():
        if r["Mes"]:
            meses.add(r["Mes"])
    for ev in cargar_eventos_foodtruck():
        if ev["Mes"] and ev["Mes"] >= "2026-01":
            meses.add(ev["Mes"])
    return sorted(meses, reverse=True)


def calcular_beneficios_periodo(mes_sel="TODOS"):
    """
    Calcula Cuenta de Resultados completa por centro (Blitz Ronda Sur, Blitz Juan de Borbón,
    General, Eventos) y Global Empresa para un mes ('YYYY-MM') o acumulado ('TODOS').
    Todo expresado en Base Imponible (sin IVA) + Coste Empresa completo en nóminas.
    """
    meses_disp = sorted(listar_meses_disponibles())
    meses_filtrados = set(meses_disp) if mes_sel == "TODOS" else {mes_sel}

    def _init_bloque():
        return {
            "ventas": 0.0,
            "compras": 0.0,
            "suministros_facturas": 0.0,
            "alquileres": 0.0,
            "otros_fijos": 0.0,
            "personal": 0.0,
            "comisiones_delivery": 0.0,
            "comisiones_delivery_bruto": 0.0,
            "suministros_y_fijos": 0.0,
            "total_gastos": 0.0,
            "beneficio": 0.0,
            "delivery_ventas": {nombre: 0.0 for nombre, _ in PLATAFORMAS_DELIVERY},
            "delivery_detalle": [],
            "facturas_detalle": [],
            "fijos_detalle": [],
            "nominas_detalle": [],
        }

    bloques = {c: _init_bloque() for c in CENTROS_BENEFICIOS}
    por_mes = {}

    def _get_mes_dict(ym):
        if ym not in por_mes:
            por_mes[ym] = {c: _init_bloque() for c in CENTROS_BENEFICIOS}
        return por_mes[ym]

    # 1. Ventas locales (Diarias exactas por mes, fallback a Semanales si un mes no tiene diarias)
    meses_con_diarias = set()
    if os.path.isfile(ARCHIVO_VENTAS_DIARIAS):
        with open(ARCHIVO_VENTAS_DIARIAS, "r", encoding="utf-8-sig") as f:
            for r in csv.DictReader(f):
                ym = _mes_de_fecha(r.get("Fecha", ""))
                if not ym:
                    continue
                meses_con_diarias.add(ym)
                if ym not in meses_filtrados:
                    continue
                c = normalizar_centro_beneficios(r.get("Centro", ""))
                v = round(_num_es(r.get("Total_Sin_IVA")), 2)
                bloques[c]["ventas"] += v
                _get_mes_dict(ym)[c]["ventas"] += v
                if c in CENTROS_DELIVERY:
                    m_dic = _get_mes_dict(ym)[c]
                    for nombre_p, col_p in PLATAFORMAS_DELIVERY:
                        vp = round(_num_es(r.get(col_p)), 2)
                        if vp:
                            bloques[c]["delivery_ventas"][nombre_p] += vp
                            m_dic["delivery_ventas"][nombre_p] += vp

    if os.path.isfile(ARCHIVO_VENTAS):
        with open(ARCHIVO_VENTAS, "r", encoding="utf-8-sig") as f:
            for r in csv.DictReader(f):
                mes_nom = str(r.get("Mes", "")).strip().lower()
                ano_s = str(r.get("Año", "")).strip()
                m_num = MESES_ES_INV.get(mes_nom, 0)
                if not m_num or not ano_s.isdigit():
                    continue
                ym = f"{int(ano_s):04d}-{m_num:02d}"
                if ym in meses_con_diarias or ym not in meses_filtrados:
                    continue
                c = normalizar_centro_beneficios(r.get("Centro", ""))
                v = round(_num_es(r.get("Ventas")), 2)
                bloques[c]["ventas"] += v
                _get_mes_dict(ym)[c]["ventas"] += v

    # 2. Compras mercancía por albarán (Base Imponible)
    compras_eventos_por_mes = {}
    if os.path.isfile(ARCHIVO_COMPRAS_ALBARANES):
        with open(ARCHIVO_COMPRAS_ALBARANES, "r", encoding="utf-8-sig") as f:
            for r in csv.DictReader(f):
                ym = _mes_de_fecha(r.get("Fecha", ""))
                if not ym or ym not in meses_filtrados:
                    continue
                c = normalizar_centro_beneficios(r.get("Centro", ""))
                bi = round(_num_es(r.get("Base_Imponible")), 2)
                bloques[c]["compras"] += bi
                _get_mes_dict(ym)[c]["compras"] += bi
                if c == "Eventos":
                    compras_eventos_por_mes[ym] = compras_eventos_por_mes.get(ym, 0.0) + bi

    # 3. Facturas validadas de suministros / gastos fijos (AZUL), siempre por Fecha_Factura (nunca Fecha_Validacion)
    if os.path.isfile(ARCHIVO_FACTURAS_VALIDADAS):
        facturas_vistas = set()
        with open(ARCHIVO_FACTURAS_VALIDADAS, "r", encoding="utf-8-sig") as f:
            for r in csv.DictReader(f):
                if not _es_factura_fijo_o_suministro(r):
                    continue
                ym = _mes_de_fecha(r.get("Fecha_Factura", ""))
                if not ym or ym not in meses_filtrados:
                    continue
                prov_c = normalizar_proveedor_factura(r.get("Proveedor", ""))
                num_raw = str(r.get("Num_Factura", "") or "").strip()
                num_k = re.sub(r"[^a-z0-9]", "", num_raw.lower())
                if num_k:
                    clave_f = (_norm_txt(prov_c), num_k)
                    if clave_f in facturas_vistas:
                        continue
                    facturas_vistas.add(clave_f)
                c = normalizar_centro_beneficios(r.get("Centro", ""))
                bi = round(_num_es(r.get("Base_Imponible_Factura")), 2)
                cat = _categoria_factura_fija(r)
                item_fac = {
                    "Mes": ym,
                    "Fecha": r.get("Fecha_Factura", ""),
                    "Proveedor": prov_c,
                    "Num_Factura": num_raw,
                    "Categoria": cat,
                    "Base_Imponible": bi,
                    "Total_Factura": round(_num_es(r.get("Total_Factura")), 2),
                    "Centro": c,
                }
                cat_low = cat.lower()
                if "alquiler" in cat_low or "arrendamiento" in cat_low:
                    bloques[c]["alquileres"] += bi
                    _get_mes_dict(ym)[c]["alquileres"] += bi
                elif any(k in cat_low for k in ("marketing", "asesor", "gestor", "seguro", "prevenc", "otros fijos")) or (
                    "gasto fijo" in cat_low and "suministro" not in cat_low
                ):
                    bloques[c]["otros_fijos"] += bi
                    _get_mes_dict(ym)[c]["otros_fijos"] += bi
                else:
                    bloques[c]["suministros_facturas"] += bi
                    _get_mes_dict(ym)[c]["suministros_facturas"] += bi
                bloques[c]["facturas_detalle"].append(item_fac)

    # 4. Nóminas (Coste Total Empresa = Total Devengado + SS Empresa)
    meses_con_nominas = set()
    for nom in cargar_nominas():
        ym = nom["Mes"]
        if not ym or ym not in meses_filtrados:
            continue
        c = nom["Centro"]
        ct = nom["Coste_Total"]
        bloques[c]["personal"] += ct
        bloques[c]["nominas_detalle"].append(nom)
        _get_mes_dict(ym)[c]["personal"] += ct
        meses_con_nominas.add(ym)

    # 5. Gastos fijos manuales (Alquileres, Suministros, Seguros, Otros) + Auto-proyección mensual hacia delante
    filas_gf_raw = cargar_gastos_fijos()
    explicitos_por_grupo = {}
    grupos_gf = {}
    for gf in filas_gf_raw:
        clave_g = (gf["Centro"], gf["Categoria"], _norm_txt(gf["Concepto"]))
        grupos_gf.setdefault(clave_g, []).append(gf)
        explicitos_por_grupo.setdefault(clave_g, set()).add(gf["Mes"])

    provs_azul_mes = {}
    for c_b in CENTROS_BENEFICIOS:
        for fd in bloques[c_b]["facturas_detalle"]:
            pn = _norm_txt(fd.get("Proveedor", ""))
            if pn:
                provs_azul_mes.setdefault((c_b, fd["Mes"]), set()).add(pn)

    def _gf_cubierto_por_azul(gf_row):
        con_n = _norm_txt(gf_row.get("Concepto", ""))
        if not con_n:
            return False
        p_mes = provs_azul_mes.get((gf_row["Centro"], gf_row["Mes"]), set())
        return any((p in con_n or con_n in p) for p in p_mes)

    filas_gf_activas = [gf for gf in filas_gf_raw if gf["Mes"] in meses_filtrados]
    for ym_dest in sorted(m for m in meses_filtrados if m):
        for clave_g, lista_g in grupos_gf.items():
            if ym_dest in explicitos_por_grupo.get(clave_g, set()):
                continue
            prevs = [x for x in lista_g if x["Mes"] and x["Mes"] < ym_dest]
            if not prevs:
                continue
            ultimo = sorted(prevs, key=lambda x: x["Mes"])[-1]
            if not str(ultimo.get("Recurrente", "No")).strip().lower().startswith("s"):
                continue
            nota_orig = str(ultimo.get("Notas", "") or "").strip()
            filas_gf_activas.append({
                "Id_Gasto": f"AUTO-{ultimo['Id_Gasto']}-{ym_dest}",
                "Mes": ym_dest,
                "Centro": ultimo["Centro"],
                "Categoria": ultimo["Categoria"],
                "Concepto": ultimo["Concepto"],
                "Base_Imponible": ultimo["Base_Imponible"],
                "IVA_Pct": ultimo["IVA_Pct"],
                "Total_Con_IVA": ultimo["Total_Con_IVA"],
                "Recurrente": "Si (Auto)",
                "Notas": f"Auto-recurrente desde {ultimo['Mes']}" + (f" · {nota_orig}" if nota_orig else ""),
            })

    for gf in filas_gf_activas:
        ym = gf["Mes"]
        if not ym or ym not in meses_filtrados or _gf_cubierto_por_azul(gf):
            continue
        c = gf["Centro"]
        bi = gf["Base_Imponible"]
        cat = gf["Categoria"]
        if "alquiler" in cat.lower():
            bloques[c]["alquileres"] += bi
            _get_mes_dict(ym)[c]["alquileres"] += bi
        elif "suministro" in cat.lower():
            bloques[c]["suministros_facturas"] += bi
            _get_mes_dict(ym)[c]["suministros_facturas"] += bi
        elif "personal" in cat.lower():
            bloques[c]["personal"] += bi
            _get_mes_dict(ym)[c]["personal"] += bi
        else:
            bloques[c]["otros_fijos"] += bi
            _get_mes_dict(ym)[c]["otros_fijos"] += bi
        bloques[c]["fijos_detalle"].append(gf)

    # 6. Eventos Food Truck (Ventas + Comisiones/Extras; Género y Personal sin duplicar)
    for ev in cargar_eventos_foodtruck():
        ym = ev["Mes"]
        if ym not in meses_filtrados:
            continue
        bloques["Eventos"]["ventas"] += ev["Ventas"]
        _get_mes_dict(ym)["Eventos"]["ventas"] += ev["Ventas"]

        extras_ev = round(ev["Comision"] + ev["Gastos_Extras"], 2)
        bloques["Eventos"]["otros_fijos"] += extras_ev
        _get_mes_dict(ym)["Eventos"]["otros_fijos"] += extras_ev

        if compras_eventos_por_mes.get(ym, 0.0) <= 0:
            bloques["Eventos"]["compras"] += ev["Gasto_Genero"]
            _get_mes_dict(ym)["Eventos"]["compras"] += ev["Gasto_Genero"]

        if ym not in meses_con_nominas and ev["Personal_Excel"] > 0:
            bloques["Eventos"]["personal"] += ev["Personal_Excel"]
            _get_mes_dict(ym)["Eventos"]["personal"] += ev["Personal_Excel"]

    cfg_delivery = cargar_config_comisiones()
    div_iva_deliv = 1.21 if cfg_delivery.get("incluye_iva_21", True) else 1.0

    def _aplicar_delivery_centro(b, centro):
        if centro not in CENTROS_DELIVERY:
            return
        detalle = []
        tot_ret = 0.0
        tot_net = 0.0
        plats = cfg_delivery.get("plataformas") or {}
        for nombre_p, _ in PLATAFORMAS_DELIVERY:
            v_bruta = round(b["delivery_ventas"].get(nombre_p, 0.0), 2)
            pct = float((plats.get(nombre_p) or {}).get(centro, 0.0) or 0.0)
            ret = round(v_bruta * pct / 100.0, 2)
            net = round(ret / div_iva_deliv, 2) if ret > 0 else 0.0
            tot_ret += ret
            tot_net += net
            detalle.append({
                "Plataforma": nombre_p,
                "Ventas_Con_IVA": v_bruta,
                "Pct_Comision": pct,
                "Retenido_Con_IVA": ret,
                "Gasto_Neto": net,
            })
        b["delivery_detalle"] = detalle
        b["comisiones_delivery_bruto"] = round(tot_ret, 2)
        b["comisiones_delivery"] = round(tot_net, 2)

    def _fusionar_delivery_agregado(dest, fuentes):
        detalle = []
        for nombre_p, _ in PLATAFORMAS_DELIVERY:
            v_bruta = round(sum(f["delivery_ventas"].get(nombre_p, 0.0) for f in fuentes), 2)
            ret = round(
                sum(d["Retenido_Con_IVA"] for f in fuentes for d in f.get("delivery_detalle", []) if d["Plataforma"] == nombre_p),
                2,
            )
            net = round(
                sum(d["Gasto_Neto"] for f in fuentes for d in f.get("delivery_detalle", []) if d["Plataforma"] == nombre_p),
                2,
            )
            pct_ef = round((ret / v_bruta * 100.0), 2) if v_bruta > 0 else 0.0
            dest["delivery_ventas"][nombre_p] = v_bruta
            detalle.append({
                "Plataforma": nombre_p,
                "Ventas_Con_IVA": v_bruta,
                "Pct_Comision": pct_ef,
                "Retenido_Con_IVA": ret,
                "Gasto_Neto": net,
            })
        dest["delivery_detalle"] = detalle

    def _cerrar(b):
        b["ventas"] = round(b["ventas"], 2)
        b["compras"] = round(b["compras"], 2)
        b["suministros_facturas"] = round(b["suministros_facturas"], 2)
        b["alquileres"] = round(b["alquileres"], 2)
        b["otros_fijos"] = round(b["otros_fijos"], 2)
        b["personal"] = round(b["personal"], 2)
        b["comisiones_delivery"] = round(b["comisiones_delivery"], 2)
        b["comisiones_delivery_bruto"] = round(b["comisiones_delivery_bruto"], 2)
        b["suministros_y_fijos"] = round(b["suministros_facturas"] + b["alquileres"] + b["otros_fijos"], 2)
        b["total_gastos"] = round(b["compras"] + b["suministros_y_fijos"] + b["personal"] + b["comisiones_delivery"], 2)
        b["beneficio"] = round(b["ventas"] - b["total_gastos"], 2)
        return b

    campos_suma = (
        "ventas", "compras", "suministros_facturas", "alquileres",
        "otros_fijos", "personal", "comisiones_delivery", "comisiones_delivery_bruto",
    )

    for c in CENTROS_BENEFICIOS:
        _aplicar_delivery_centro(bloques[c], c)
        _cerrar(bloques[c])

    glob = _init_bloque()
    for campo in campos_suma:
        glob[campo] = sum(bloques[c][campo] for c in CENTROS_BENEFICIOS)
    _fusionar_delivery_agregado(glob, [bloques[c] for c in CENTROS_DELIVERY])
    _cerrar(glob)

    consolidado_locales = _init_bloque()
    for campo in campos_suma:
        consolidado_locales[campo] = sum(bloques[c][campo] for c in ("Blitz Ronda Sur", "Blitz Juan de Borbón", "General"))
    _fusionar_delivery_agregado(consolidado_locales, [bloques[c] for c in CENTROS_DELIVERY])
    _cerrar(consolidado_locales)

    serie_mensual = []
    for ym in sorted(por_mes.keys()):
        d_m = por_mes[ym]
        m_glob = _init_bloque()
        for c in CENTROS_BENEFICIOS:
            _aplicar_delivery_centro(d_m[c], c)
            _cerrar(d_m[c])
            for campo in campos_suma:
                m_glob[campo] += d_m[c][campo]
        _cerrar(m_glob)
        serie_mensual.append({
            "Mes": ym,
            "Etiqueta": _etiqueta_mes(ym),
            "Ventas": m_glob["ventas"],
            "Compras": m_glob["compras"],
            "Comisiones_Delivery": m_glob["comisiones_delivery"],
            "Suministros_Fijos": m_glob["suministros_y_fijos"],
            "Personal": m_glob["personal"],
            "Total_Gastos": m_glob["total_gastos"],
            "Beneficio": m_glob["beneficio"],
            "Ben_RS": d_m["Blitz Ronda Sur"]["beneficio"],
            "Ben_JB": d_m["Blitz Juan de Borbón"]["beneficio"],
            "Ben_Gen": d_m["General"]["beneficio"],
            "Ben_Ev": d_m["Eventos"]["beneficio"],
        })

    return {
        "mes": mes_sel,
        "global": glob,
        "consolidado_locales": consolidado_locales,
        "centros": bloques,
        "serie_mensual": serie_mensual,
        "config_delivery": cfg_delivery,
    }


def _sync_cambios_beneficios(archivos, msg):
    ok = False
    err_txt = ""
    try:
        from sync_repo import sync_files_batch
        ok = bool(sync_files_batch(archivos, commit_msg=msg))
    except Exception as e:
        err_txt = str(e)
    if st is not None:
        if ok:
            st.session_state["beneficios_sync_warning"] = ""
        else:
            st.session_state["beneficios_sync_warning"] = (
                f"⚠️ Guardado en local, pero falló la subida automática a GitHub ({', '.join(archivos)}). "
                f"{err_txt or 'Revisa conexión o tokens para evitar perder cambios en la nube.'}"
            )
    return ok


def _render_comisiones_delivery(centro_nombre, m_src, cfg_com=None):
    if centro_nombre not in CENTROS_DELIVERY and centro_nombre != "General":
        return
    cfg = cfg_com or cargar_config_comisiones()
    es_general = (centro_nombre == "General")
    titulo = (
        "#### 🛵 Comisiones Plataformas Delivery (Consolidado 2 Locales)"
        if es_general
        else f"#### 🛵 Comisiones Plataformas Delivery ({centro_nombre})"
    )
    st.markdown(titulo)
    det = m_src.get("delivery_detalle") or []
    if det and pd is not None:
        st.dataframe(
            pd.DataFrame([
                {
                    "Plataforma": d["Plataforma"],
                    "Ventas Brutas c/IVA (€)": d["Ventas_Con_IVA"],
                    "% Comisión": d["Pct_Comision"],
                    "Retenido Plataforma c/IVA (€)": d["Retenido_Con_IVA"],
                    "Gasto Neto P&L s/IVA (€)": d["Gasto_Neto"],
                }
                for d in det
            ]),
            use_container_width=True,
            hide_index=True,
        )
        modo_iva = "dividido entre 1,21 (21% IVA deducible)" if cfg.get("incluye_iva_21", True) else "sin dividir IVA"
        st.caption(
            f"📌 Total retenido por plataformas: **{m_src.get('comisiones_delivery_bruto', 0.0):,.2f} € c/IVA** "
            f"→ gasto neto en Beneficios: **{m_src.get('comisiones_delivery', 0.0):,.2f} €** ({modo_iva})."
        )

    with st.expander(f"⚙️ Configurar % Comisiones Delivery ({'Ambos Locales' if es_general else centro_nombre})", expanded=False):
        with st.form(key=f"form_deliv_{centro_nombre}"):
            iva_chk = st.checkbox(
                "El % incluye 21% IVA de comisión (dividir entre 1,21 para gasto neto s/IVA)",
                value=bool(cfg.get("incluye_iva_21", True)),
                key=f"chk_iva_deliv_{centro_nombre}",
            )
            centros_edit = list(CENTROS_DELIVERY) if es_general else [centro_nombre]
            nuevos_vals = {}
            for c_ed in centros_edit:
                if es_general:
                    st.markdown(f"**📍 {c_ed}**")
                cols = st.columns(len(PLATAFORMAS_DELIVERY))
                nuevos_vals[c_ed] = {}
                for idx, (nombre_p, _) in enumerate(PLATAFORMAS_DELIVERY):
                    val_act = float((cfg.get("plataformas", {}).get(nombre_p) or {}).get(c_ed, 0.0) or 0.0)
                    nuevos_vals[c_ed][nombre_p] = cols[idx].number_input(
                        f"{nombre_p} (%)",
                        min_value=0.0,
                        max_value=60.0,
                        value=val_act,
                        step=0.5,
                        format="%.2f",
                        key=f"pct_{nombre_p}_{c_ed}_{centro_nombre}",
                    )
            if st.form_submit_button("💾 Guardar % Comisiones Delivery", type="primary", use_container_width=True):
                cfg_save = cargar_config_comisiones()
                cfg_save["incluye_iva_21"] = bool(iva_chk)
                for c_ed, mapa_p in nuevos_vals.items():
                    for nombre_p, val_p in mapa_p.items():
                        cfg_save["plataformas"][nombre_p][c_ed] = round(float(val_p), 2)
                guardar_config_comisiones(cfg_save)
                _sync_cambios_beneficios(["Config_Comisiones_Delivery.json"], f"Actualizar comisiones delivery ({centro_nombre})")
                st.success("✅ Porcentajes de comisiones delivery guardados y sincronizados.")
                st.rerun()


def _render_detalle_centro(centro_nombre, datos_b, mes_activo, resumen_centros=None, consolidado_locales=None, cfg_delivery=None):
    es_general = (centro_nombre == "General")
    m_src = consolidado_locales if (es_general and consolidado_locales) else datos_b
    v = m_src["ventas"]
    comp = m_src["compras"]
    deliv = m_src.get("comisiones_delivery", 0.0)
    deliv_bruto = m_src.get("comisiones_delivery_bruto", 0.0)
    sf = m_src["suministros_y_fijos"]
    pers = m_src["personal"]
    ben = m_src["beneficio"]

    mostrar_deliv = es_general or (centro_nombre in CENTROS_DELIVERY)
    if mostrar_deliv:
        col1, col2, col3, col4, col5, col6 = st.columns(6)
    else:
        col1, col2, col3, col4, col5 = st.columns(5)
        col6 = None

    col1.metric("💰 Ventas (2 Locales)" if es_general else "💰 Ventas", f"{v:,.2f} €")
    col2.metric("📦 Compras Mercancía", f"{comp:,.2f} €", f"{(comp / v * 100):.1f}% s/v" if v > 0 else None)
    if mostrar_deliv:
        col3.metric("🛵 Comisiones Delivery", f"{deliv:,.2f} €", f"{deliv_bruto:,.2f} € ret. c/IVA" if deliv_bruto > 0 else "0.00 € ret.")
        col4.metric("💡 Suministros y Fijos", f"{sf:,.2f} €", f"{(sf / v * 100):.1f}% s/v" if v > 0 else None)
        col5.metric("👥 Personal (Coste Emp.)", f"{pers:,.2f} €", f"{(pers / v * 100):.1f}% s/v" if v > 0 else None)
        col6.metric(
            "🏆 Beneficio (2 Locales + Sede)" if es_general else "🏆 Resultado Neto",
            f"{ben:,.2f} €",
            f"{(ben / v * 100):.1f}% margen" if v > 0 else None,
        )
    else:
        col3.metric("💡 Suministros y Fijos", f"{sf:,.2f} €", f"{(sf / v * 100):.1f}% s/v" if v > 0 else None)
        col4.metric("👥 Personal (Coste Emp.)", f"{pers:,.2f} €", f"{(pers / v * 100):.1f}% s/v" if v > 0 else None)
        col5.metric(
            "🏆 Resultado Neto",
            f"{ben:,.2f} €",
            f"{(ben / v * 100):.1f}% margen" if v > 0 else None,
        )

    if es_general and resumen_centros and pd is not None:
        st.markdown("#### 📊 Resumen Consolidado (`Ronda Sur + Juan de Borbón + Mi Sueldo y Gastos Generales`)")
        rs_b = resumen_centros.get("Blitz Ronda Sur", {})
        jb_b = resumen_centros.get("Blitz Juan de Borbón", {})
        gen_b = datos_b
        st.dataframe(pd.DataFrame([
            {
                "Bloque": "📍 Blitz Ronda Sur",
                "Ventas (€)": rs_b.get("ventas", 0.0),
                "Compras (€)": rs_b.get("compras", 0.0),
                "Delivery (€)": rs_b.get("comisiones_delivery", 0.0),
                "Suministros/Fijos (€)": rs_b.get("suministros_y_fijos", 0.0),
                "Personal (€)": rs_b.get("personal", 0.0),
                "Resultado (€)": rs_b.get("beneficio", 0.0),
            },
            {
                "Bloque": "📍 Blitz Juan de Borbón",
                "Ventas (€)": jb_b.get("ventas", 0.0),
                "Compras (€)": jb_b.get("compras", 0.0),
                "Delivery (€)": jb_b.get("comisiones_delivery", 0.0),
                "Suministros/Fijos (€)": jb_b.get("suministros_y_fijos", 0.0),
                "Personal (€)": jb_b.get("personal", 0.0),
                "Resultado (€)": jb_b.get("beneficio", 0.0),
            },
            {
                "Bloque": "🏛️ Dirección (Salvador) + Abogados/Generales",
                "Ventas (€)": 0.0,
                "Compras (€)": gen_b.get("compras", 0.0),
                "Delivery (€)": 0.0,
                "Suministros/Fijos (€)": gen_b.get("suministros_y_fijos", 0.0),
                "Personal (€)": gen_b.get("personal", 0.0),
                "Resultado (€)": gen_b.get("beneficio", 0.0),
            },
            {
                "Bloque": "✅ TOTAL GENERAL (2 Locales + Dirección/Sede)",
                "Ventas (€)": v,
                "Compras (€)": comp,
                "Delivery (€)": deliv,
                "Suministros/Fijos (€)": sf,
                "Personal (€)": pers,
                "Resultado (€)": ben,
            },
        ]), use_container_width=True, hide_index=True)

    _render_comisiones_delivery(centro_nombre, m_src, cfg_delivery)

    # Desglose de Nóminas del bloque
    st.markdown(f"#### 👥 Nóminas imputadas a **{'Dirección / Sede (General)' if es_general else centro_nombre}**")
    if centro_nombre == "Eventos":
        st.info(
            "🔒 **Sin duplicidades:** en los meses que tienen nóminas subidas en PDF (`Registro_Nominas.csv`), "
            "el gasto de personal de Eventos se coge únicamente de esas nóminas reales (Bruto + SS Empresa) "
            "y **no** se vuelven a sumar los líquidos de los Excel de cada evento."
        )
    noms = datos_b.get("nominas_detalle") or []
    if noms and pd is not None:
        df_n = pd.DataFrame([{
            "Mes": n["Mes"],
            "Trabajador": n["Trabajador"],
            "Puesto": n["Puesto"],
            "Días": n["Dias"],
            "Tipo": n["Tipo_Contrato"],
            "Bruto (€)": n["Total_Devengado"],
            "Líquido (€)": n["Liquido"],
            "SS Trab. (€)": n["SS_Trabajador"],
            "IRPF (€)": n["IRPF"],
            "SS Empresa (€)": n["SS_Empresa"],
            "Coste Total (€)": n["Coste_Total"],
        } for n in noms])
        st.dataframe(df_n, use_container_width=True, hide_index=True)
    else:
        st.info(f"No hay nóminas cargadas en {centro_nombre} para este período.")

    # Facturas AZUL (Suministros / Prevención / Asesoría)
    st.markdown(f"#### 🔵 Facturas de Suministros / Gastos Fijos ({centro_nombre})")
    facs = datos_b.get("facturas_detalle") or []
    if facs and pd is not None:
        st.dataframe(pd.DataFrame(facs), use_container_width=True, hide_index=True)
    else:
        st.caption("No hay facturas validadas de suministros/gastos fijos (`🔵 AZUL`) en este período y centro.")

    # Alquileres y Gastos Fijos Manuales
    st.markdown(f"#### 🏢 Alquileres y Otros Gastos Fijos ({centro_nombre})")
    fijos = datos_b.get("fijos_detalle") or []
    if fijos and pd is not None:
        st.dataframe(pd.DataFrame([{
            "Id": x["Id_Gasto"],
            "Mes": x["Mes"],
            "Categoría": x["Categoria"],
            "Concepto": x["Concepto"],
            "Base (€)": x["Base_Imponible"],
            "IVA %": x["IVA_Pct"],
            "Total c/IVA (€)": x["Total_Con_IVA"],
            "Recurrente": x["Recurrente"],
            "Notas": x["Notas"],
        } for x in fijos]), use_container_width=True, hide_index=True)

        fijos_editables = [x for x in fijos if not str(x.get("Id_Gasto", "")).startswith("AUTO-")]
        if fijos_editables:
            with st.expander("🗑️ Eliminar un gasto fijo de esta tabla", expanded=False):
                opts_del = [f"{x['Id_Gasto']} | {x['Mes']} · {x['Concepto']} ({x['Base_Imponible']:.2f} €)" for x in fijos_editables]
                sel_del = st.selectbox("Elige línea a eliminar:", opts_del, key=f"sel_del_gf_{centro_nombre}")
                if st.button("🗑️ Eliminar gasto seleccionado", key=f"btn_del_gf_{centro_nombre}"):
                    id_rm = sel_del.split(" | ")[0].strip()
                    if eliminar_gasto_fijo(id_rm):
                        _sync_cambios_beneficios(["Registro_Gastos_Fijos.csv"], f"Eliminar gasto fijo {id_rm}")
                        st.rerun()
        else:
            st.caption("🔁 Línea heredada automáticamente de meses anteriores (`Recurrente = Si`). Para cambiar el importe desde este mes, añádela con el mismo concepto abajo.")
    else:
        st.caption(f"Todavía no hay alquileres ni otros gastos fijos manuales registrados en {centro_nombre} para este período.")

    mes_form = mes_activo if mes_activo != "TODOS" else datetime.date.today().strftime("%Y-%m")
    with st.expander(f"➕ Añadir Alquiler / Suministro / Gasto Fijo en {centro_nombre} ({mes_form})", expanded=False):
        with st.form(key=f"form_gf_{centro_nombre}"):
            c1, c2, c3, c4 = st.columns([1.1, 1.5, 1.0, 0.8])
            cat_in = c1.selectbox("Categoría", CATEGORIAS_GASTOS_FIJOS, key=f"cat_gf_{centro_nombre}")
            con_in = c2.text_input("Concepto (ej. Alquiler Local, Gestoría...)", key=f"con_gf_{centro_nombre}")
            bi_in = c3.number_input("Base sin IVA (€)", min_value=0.0, step=10.0, format="%.2f", key=f"bi_gf_{centro_nombre}")
            iva_in = c4.number_input("IVA %", min_value=0.0, max_value=21.0, value=21.0, step=1.0, format="%.1f", key=f"iva_gf_{centro_nombre}")
            c5, c6 = st.columns([2, 1])
            not_in = c5.text_input("Notas (opcional)", key=f"not_gf_{centro_nombre}")
            rec_in = c6.checkbox("Recurrente mensual", value=True, key=f"rec_gf_{centro_nombre}")
            if st.form_submit_button("💾 Guardar gasto fijo", type="primary", use_container_width=True):
                if not con_in.strip() or bi_in <= 0:
                    st.warning("Indica concepto e importe base mayor que 0.")
                else:
                    id_new = agregar_gasto_fijo(mes_form, centro_nombre, cat_in, con_in, bi_in, iva_in, recurrente=rec_in, notas=not_in)
                    _sync_cambios_beneficios(["Registro_Gastos_Fijos.csv"], f"Añadir gasto fijo {centro_nombre}: {con_in} ({id_new})")
                    st.success(f"✅ Guardado `{con_in}` ({bi_in:.2f} € base) en {centro_nombre}.")
                    st.rerun()


def render_modulo_beneficios():
    header_html = """
    <div style="background: linear-gradient(135deg, #064e3b 0%, #0f172a 100%); padding: 22px 26px; border-radius: 14px; margin-bottom: 20px; border: 1px solid #10b98155; box-shadow: 0 4px 16px rgba(0,0,0,0.25);">
        <div style="display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 12px;">
            <div>
                <h1 style="color: #f8fafc; font-size: 1.85rem; font-weight: 800; margin: 0; letter-spacing: -0.5px;">
                    💰 Cuenta de Resultados y Beneficios
                </h1>
                <p style="color: #cbd5e1; font-size: 0.95rem; margin: 6px 0 0 0;">
                    Control real de <strong>Ventas − Compras − Suministros/Alquileres − Personal (Bruto + SS Empresa)</strong> por local, General y Eventos.
                </p>
            </div>
            <div style="background: rgba(16, 185, 129, 0.16); border: 1px solid #10b981; padding: 6px 14px; border-radius: 20px;">
                <span style="color: #6ee7b7; font-size: 0.85rem; font-weight: 700;">📌 Base Neta (sin IVA)</span>
            </div>
        </div>
    </div>
    """
    render_html_seguro(header_html)
    if st.session_state.get("beneficios_sync_warning"):
        st.warning(st.session_state["beneficios_sync_warning"])

    try:
        from sync_repo import descargar_csvs_maestros
        descargar_csvs_maestros(
            [
                "Registro_Albaranes_Compras.csv",
                "Registro_Ventas_Semanales.csv",
                "Registro_Ventas_Diarias.csv",
                "Registro_Facturas_Validadas.csv",
                "Registro_Eventos_FoodTruck.csv",
                "Registro_Nominas.csv",
                "Registro_Gastos_Fijos.csv",
                "Plantilla_Personal.json",
                "Config_Comisiones_Delivery.json",
            ],
            ttl_segundos=15,
        )
    except Exception:
        pass

    meses_disp = listar_meses_disponibles()
    if not meses_disp:
        meses_disp = [datetime.date.today().strftime("%Y-%m")]
    opciones_mes = meses_disp + ["TODOS"]
    default_idx = 0
    if "2026-11" in opciones_mes:
        default_idx = opciones_mes.index("2026-11")

    col_sel1, col_sel2 = st.columns([2, 1])
    with col_sel1:
        mes_sel = st.selectbox(
            "📅 Mes / Período de análisis:",
            options=opciones_mes,
            index=default_idx,
            format_func=_etiqueta_mes,
            key="sel_mes_beneficios",
        )
    with col_sel2:
        st.markdown("<div style='height:26px;'></div>", unsafe_allow_html=True)
        if mes_sel != "TODOS":
            if st.button("📋 Copiar fijos recurrentes del mes anterior", key="btn_copiar_fijos_ben", use_container_width=True):
                n_cop = copiar_gastos_recurrentes_mes_anterior(mes_sel)
                if n_cop > 0:
                    _sync_cambios_beneficios(["Registro_Gastos_Fijos.csv"], f"Copiar {n_cop} gastos fijos recurrentes a {mes_sel}")
                    st.success(f"✅ Copiados {n_cop} gastos fijos recurrentes a {_etiqueta_mes(mes_sel)}.")
                    st.rerun()
                else:
                    st.info("No había gastos fijos recurrentes pendientes de copiar del mes anterior.")

    res = calcular_beneficios_periodo(mes_sel)
    glob = res["global"]
    centros = res["centros"]
    v_g = glob["ventas"]
    comp_g = glob["compras"]
    deliv_g = glob.get("comisiones_delivery", 0.0)
    deliv_bruto_g = glob.get("comisiones_delivery_bruto", 0.0)
    sf_g = glob["suministros_y_fijos"]
    pers_g = glob["personal"]
    ben_g = glob["beneficio"]
    margen_g = (ben_g / v_g * 100.0) if v_g > 0 else 0.0
    col_ben = "#10b981" if ben_g >= 0 else "#ef4444"

    kpis_html = f"""
    <div style="display: grid; grid-template-columns: repeat(auto-fit, minmax(175px, 1fr)); gap: 12px; margin: 12px 0 22px 0;">
        <div style="background: #1e293b; border-left: 5px solid #3b82f6; padding: 14px 16px; border-radius: 10px;">
            <div style="color: #94a3b8; font-size: 0.78rem; font-weight: 700; text-transform: uppercase;">💰 Ventas Totales</div>
            <div style="color: #f8fafc; font-size: 1.40rem; font-weight: 800; margin-top: 4px;">{v_g:,.2f} €</div>
            <div style="color: #64748b; font-size: 0.74rem; margin-top: 2px;">Locales + Eventos</div>
        </div>
        <div style="background: #1e293b; border-left: 5px solid #f97316; padding: 14px 16px; border-radius: 10px;">
            <div style="color: #94a3b8; font-size: 0.78rem; font-weight: 700; text-transform: uppercase;">📦 Compras Mercancía</div>
            <div style="color: #f8fafc; font-size: 1.40rem; font-weight: 800; margin-top: 4px;">{comp_g:,.2f} €</div>
            <div style="color: #fdba74; font-size: 0.74rem; font-weight: 700; margin-top: 2px;">{(comp_g / v_g * 100) if v_g > 0 else 0.0:.1f}% sobre ventas</div>
        </div>
        <div style="background: #1e293b; border-left: 5px solid #ec4899; padding: 14px 16px; border-radius: 10px;">
            <div style="color: #94a3b8; font-size: 0.78rem; font-weight: 700; text-transform: uppercase;">🛵 Comisiones Delivery</div>
            <div style="color: #f8fafc; font-size: 1.40rem; font-weight: 800; margin-top: 4px;">{deliv_g:,.2f} €</div>
            <div style="color: #f9a8d4; font-size: 0.74rem; font-weight: 700; margin-top: 2px;">{deliv_bruto_g:,.2f} € retenido c/IVA</div>
        </div>
        <div style="background: #1e293b; border-left: 5px solid #38bdf8; padding: 14px 16px; border-radius: 10px;">
            <div style="color: #94a3b8; font-size: 0.78rem; font-weight: 700; text-transform: uppercase;">💡 Suministros y Fijos</div>
            <div style="color: #f8fafc; font-size: 1.40rem; font-weight: 800; margin-top: 4px;">{sf_g:,.2f} €</div>
            <div style="color: #7dd3fc; font-size: 0.74rem; font-weight: 700; margin-top: 2px;">{(sf_g / v_g * 100) if v_g > 0 else 0.0:.1f}% sobre ventas</div>
        </div>
        <div style="background: #1e293b; border-left: 5px solid #a855f7; padding: 14px 16px; border-radius: 10px;">
            <div style="color: #94a3b8; font-size: 0.78rem; font-weight: 700; text-transform: uppercase;">👥 Gasto en Personal</div>
            <div style="color: #f8fafc; font-size: 1.40rem; font-weight: 800; margin-top: 4px;">{pers_g:,.2f} €</div>
            <div style="color: #d8b4fe; font-size: 0.74rem; font-weight: 700; margin-top: 2px;">{(pers_g / v_g * 100) if v_g > 0 else 0.0:.1f}% sobre ventas</div>
        </div>
        <div style="background: #1e293b; border-left: 5px solid {col_ben}; padding: 14px 16px; border-radius: 10px;">
            <div style="color: #94a3b8; font-size: 0.78rem; font-weight: 700; text-transform: uppercase;">🏆 Beneficio Neto</div>
            <div style="color: {col_ben}; font-size: 1.40rem; font-weight: 800; margin-top: 4px;">{ben_g:,.2f} €</div>
            <div style="color: {col_ben}; font-size: 0.74rem; font-weight: 700; margin-top: 2px;">{margen_g:.1f}% margen neto</div>
        </div>
    </div>
    """
    render_html_seguro(kpis_html)

    # Gráficas principales
    plotly_ok = False
    try:
        import plotly.graph_objects as go
        plotly_ok = True
    except Exception:
        pass

    if plotly_ok:
        cg1, cg2 = st.columns(2)
        with cg1:
            st.markdown("**📊 Ventas vs Estructura de Gastos y Beneficio**")
            fig_bar = go.Figure(data=[go.Bar(
                x=["Ventas", "Compras", "Personal", "Delivery", "Suministros/Fijos", "Beneficio Neto"],
                y=[v_g, comp_g, pers_g, deliv_g, sf_g, ben_g],
                marker_color=["#3b82f6", "#f97316", "#a855f7", "#ec4899", "#38bdf8", col_ben],
                text=[f"{val:,.0f} €" for val in (v_g, comp_g, pers_g, deliv_g, sf_g, ben_g)],
                textposition="outside",
            )])
            fig_bar.update_layout(
                height=310,
                margin=dict(t=25, b=20, l=15, r=15),
                paper_bgcolor="rgba(0,0,0,0)",
                plot_bgcolor="rgba(0,0,0,0)",
            )
            st.plotly_chart(fig_bar, use_container_width=True, key=f"bar_res_{mes_sel}")

        with cg2:
            st.markdown("**🍩 Reparto del Gasto Total**")
            g_vals = [comp_g, pers_g, deliv_g, glob["suministros_facturas"], glob["alquileres"] + glob["otros_fijos"]]
            g_lbls = ["Compras Mercancía", "Personal (Nóminas + SS)", "Comisiones Delivery", "Suministros / Facturas", "Alquileres / Fijos"]
            pares = [(l, x, col) for l, x, col in zip(g_lbls, g_vals, ["#f97316", "#a855f7", "#ec4899", "#38bdf8", "#eab308"]) if x > 0]
            if pares:
                fig_pie = go.Figure(data=[go.Pie(
                    labels=[p[0] for p in pares],
                    values=[p[1] for p in pares],
                    hole=0.52,
                    marker=dict(colors=[p[2] for p in pares]),
                    textinfo="percent",
                )])
                fig_pie.update_layout(
                    height=310,
                    margin=dict(t=15, b=25, l=15, r=15),
                    legend=dict(orientation="h", y=-0.15, x=0.5, xanchor="center"),
                    paper_bgcolor="rgba(0,0,0,0)",
                    plot_bgcolor="rgba(0,0,0,0)",
                )
                st.plotly_chart(fig_pie, use_container_width=True, key=f"pie_gastos_{mes_sel}")
            else:
                st.info("Sin gastos registrados en el período.")

        # Gráfica única de evolución mensual de beneficios (subida / bajada real desde Nov 2026)
        st.markdown("**📈 Evolución del Beneficio Neto (Subida / Bajada Mensual)**")
        res_ev_full = res if mes_sel == "TODOS" else calcular_beneficios_periodo("TODOS")
        serie_all = res_ev_full.get("serie_mensual") or []
        serie_ev = [s for s in serie_all if s["Mes"] >= "2026-11"]
        if not serie_ev:
            serie_ev = serie_all
        if serie_ev:
            etqs = [s["Etiqueta"] for s in serie_ev]
            bens = [s["Beneficio"] for s in serie_ev]
            textos_ben = []
            for idx_s, s in enumerate(serie_ev):
                b_val = s["Beneficio"]
                if idx_s == 0:
                    textos_ben.append(f"{b_val:,.0f} €")
                else:
                    diff_b = b_val - serie_ev[idx_s - 1]["Beneficio"]
                    flecha = "▲" if diff_b >= 0 else "▼"
                    textos_ben.append(f"{b_val:,.0f} € ({flecha} {diff_b:+,.0f} €)")

            fig_ben = go.Figure()
            fig_ben.add_trace(go.Bar(
                name="Beneficio Total Empresa",
                x=etqs,
                y=bens,
                marker_color=[
                    ("#10b981" if b >= 0 else "#ef4444") if s["Mes"] != mes_sel else ("#34d399" if b >= 0 else "#f87171")
                    for s, b in zip(serie_ev, bens)
                ],
                marker_line_color=["#f8fafc" if s["Mes"] == mes_sel else "rgba(0,0,0,0)" for s in serie_ev],
                marker_line_width=[2 if s["Mes"] == mes_sel else 0 for s in serie_ev],
                opacity=0.38,
                hovertemplate="%{x}<br>Beneficio Empresa: <b>%{y:,.2f} €</b><extra></extra>",
            ))
            fig_ben.add_trace(go.Scatter(
                name="Tendencia Beneficio Neto",
                x=etqs,
                y=bens,
                mode="lines+markers+text",
                text=textos_ben,
                textposition="top center",
                textfont=dict(size=12, color="#f8fafc"),
                line=dict(color="#10b981", width=3.5),
                marker=dict(size=10, color=["#10b981" if b >= 0 else "#ef4444" for b in bens], line=dict(width=2, color="#0f172a")),
                hovertemplate="%{x}<br>Total Neto: <b>%{y:,.2f} €</b><extra></extra>",
            ))
            fig_ben.add_trace(go.Scatter(
                name="📍 Ronda Sur",
                x=etqs,
                y=[s.get("Ben_RS", 0.0) for s in serie_ev],
                mode="lines+markers",
                line=dict(color="#38bdf8", width=2, dash="dot"),
                marker=dict(size=7),
                hovertemplate="%{x}<br>Ronda Sur: <b>%{y:,.2f} €</b><extra></extra>",
            ))
            fig_ben.add_trace(go.Scatter(
                name="📍 Juan de Borbón",
                x=etqs,
                y=[s.get("Ben_JB", 0.0) for s in serie_ev],
                mode="lines+markers",
                line=dict(color="#a855f7", width=2, dash="dot"),
                marker=dict(size=7),
                hovertemplate="%{x}<br>Juan de Borbón: <b>%{y:,.2f} €</b><extra></extra>",
            ))
            fig_ben.add_hline(y=0, line_dash="dash", line_color="#64748b", line_width=1)
            todos_y = bens + [s.get("Ben_RS", 0.0) for s in serie_ev] + [s.get("Ben_JB", 0.0) for s in serie_ev]
            min_y = min(todos_y + [0.0])
            max_y = max(todos_y + [1000.0])
            fig_ben.update_layout(
                height=340,
                margin=dict(t=35, b=25, l=20, r=20),
                yaxis=dict(title="Beneficio Neto (€)", range=[min_y * 1.25 if min_y < 0 else -max_y * 0.15, max_y * 1.28]),
                legend=dict(orientation="h", y=-0.18, x=0.5, xanchor="center"),
                paper_bgcolor="rgba(0,0,0,0)",
                plot_bgcolor="rgba(0,0,0,0)",
            )
            st.plotly_chart(fig_ben, use_container_width=True, key=f"ev_beneficios_{mes_sel}")
            st.caption("📌 Serie desde Noviembre 2026 (inicio de control completo con nóminas, fijos y delivery). El mes actual en curso muestra datos parciales.")

    st.divider()
    st.markdown("### 🧾 Detalle de Gastos y Nóminas por Centro")

    tab_rs, tab_jb, tab_gen, tab_ev, tab_pdf = st.tabs([
        "📍 Ronda Sur",
        "📍 Juan de Borbón",
        "🏛️ General",
        "🚚 Eventos",
        "📄 Subir Nóminas (PDF)",
    ])

    with tab_rs:
        _render_detalle_centro("Blitz Ronda Sur", centros["Blitz Ronda Sur"], mes_sel, cfg_delivery=res.get("config_delivery"))
    with tab_jb:
        _render_detalle_centro("Blitz Juan de Borbón", centros["Blitz Juan de Borbón"], mes_sel, cfg_delivery=res.get("config_delivery"))
    with tab_gen:
        _render_detalle_centro(
            "General",
            centros["General"],
            mes_sel,
            resumen_centros=centros,
            consolidado_locales=res.get("consolidado_locales"),
            cfg_delivery=res.get("config_delivery"),
        )
    with tab_ev:
        _render_detalle_centro("Eventos", centros["Eventos"], mes_sel)
    with tab_pdf:
        st.subheader("📄 Importar PDF mensual de Nóminas (Gestoría)")
        st.caption(
            "Sube el PDF mensual de nóminas de Blitz Food S.L.: la app extrae automáticamente sueldo bruto, líquido, "
            "SS trabajador, IRPF y Seguridad Social empresa, asignando cada trabajador según `Plantilla_Personal.json`."
        )
        up_nom = st.file_uploader(
            "Arrastra aquí el PDF mensual de nóminas:",
            type=["pdf"],
            accept_multiple_files=False,
            key="uploader_nominas_pdf",
        )
        if up_nom is not None:
            raw_pdf = up_nom.getvalue()
            filas_pdf, pags_err = parsear_nominas_pdf(raw_pdf, nombre_archivo=up_nom.name)
            if pags_err:
                st.warning(f"⚠️ Páginas sin formato estándar reconocible: {pags_err}")
            if not filas_pdf:
                st.error("No se pudieron leer nóminas en este PDF.")
            else:
                mes_pdf = filas_pdf[0].get("Mes") or datetime.date.today().strftime("%Y-%m")
                tot_coste_pdf = sum(r["Coste_Total"] for r in filas_pdf)
                st.success(f"Leídas **{len(filas_pdf)}** nóminas de **{_etiqueta_mes(mes_pdf)}** · Coste Total Empresa: **{tot_coste_pdf:,.2f} €**")
                if pd is not None:
                    df_edit = pd.DataFrame(filas_pdf)
                    df_edit = st.data_editor(
                        df_edit[["Mes", "Trabajador", "NIF", "Dias", "Centro", "Tipo_Contrato", "Total_Devengado", "Liquido", "SS_Empresa", "Coste_Total", "Secuencia", "Puesto", "Periodo", "Aportacion_AT_Especie", "SS_Trabajador", "IRPF", "Archivo_Origen"]],
                        column_config={
                            "Centro": st.column_config.SelectboxColumn("Centro", options=CENTROS_BENEFICIOS, required=True),
                            "Tipo_Contrato": st.column_config.SelectboxColumn("Tipo", options=["Fijo", "Fijo (Dirección)", "Extra"], required=True),
                        },
                        disabled=["Mes", "Trabajador", "NIF", "Dias", "Total_Devengado", "Liquido", "SS_Empresa", "Coste_Total", "Secuencia"],
                        hide_index=True,
                        use_container_width=True,
                        key="editor_nominas_pdf",
                    )
                    if st.button("💾 Guardar Nóminas en Registro_Nominas.csv", type="primary", use_container_width=True, key="btn_guardar_nominas_pdf"):
                        registros_fin = df_edit.to_dict(orient="records")
                        n_g = guardar_nominas_mes(mes_pdf, registros_fin)
                        _sync_cambios_beneficios(
                            ["Registro_Nominas.csv", "Plantilla_Personal.json"],
                            f"Cargar {n_g} nóminas de {_etiqueta_mes(mes_pdf)}",
                        )
                        st.success(f"✅ Guardadas {n_g} nóminas en `Registro_Nominas.csv` y plantilla actualizada.")
                        st.rerun()
