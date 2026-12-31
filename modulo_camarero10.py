# -*- coding: utf-8 -*-
"""
MÓDULO: Conector Camarero 10 (Fase 0 — ESTRICTAMENTE SOLO LECTURA)
Blitz Food S.L.

Características de seguridad:
- NO modifica ningún CSV ni archivo de producción.
- El token se lee exclusivamente desde st.secrets, variables de entorno o .streamlit/secrets.toml.
- Nunca escribe ni imprime el token en logs, excepciones ni respuestas.
- Agrupa todos los tramos de IVA devueltos por la API (no asume solo 10 %).
- Calcula 'firma_z' por local para detectar sesiones Z repetidas (ej. 24/12 == 25/12).
"""

import csv
import datetime
import hashlib
import json
import os
import urllib.error
import urllib.parse
import urllib.request
from decimal import Decimal, ROUND_HALF_UP

try:
    import streamlit as st
except ImportError:
    st = None

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ARCHIVO_VENTAS_DIARIAS = os.path.join(BASE_DIR, "Registro_Ventas_Diarias.csv")

MAPA_LOCALES_CAMARERO10 = {
    "1": "Blitz Juan de Borbón",
    "2": "Blitz Ronda Sur",
}

ENDPOINT_EKON_TICKETS = "/Ekon/getTickets"


def _d2(valor):
    """Redondea a 2 decimales con Decimal eliminando ruido binario (ej. 196.49999999999997 -> 196.50)."""
    try:
        return float(Decimal(str(valor or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
    except Exception:
        return 0.0


def _d2_dec(valor):
    try:
        return Decimal(str(valor or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    except Exception:
        return Decimal("0.00")


def leer_config_camarero10():
    """
    Lee CAMARERO10_BASE_URL y CAMARERO10_TOKEN desde st.secrets, os.environ o .streamlit/secrets.toml.
    Nunca incluye secretos en el código fuente.
    """
    claves = ("CAMARERO10_BASE_URL", "CAMARERO10_TOKEN")
    valores = {}
    if st is not None:
        try:
            for k in claves:
                if k in st.secrets and str(st.secrets[k]).strip():
                    valores[k] = str(st.secrets[k]).strip()
        except Exception:
            pass
    for k in claves:
        if k not in valores and os.environ.get(k, "").strip():
            valores[k] = os.environ[k].strip()
    toml_path = os.path.join(BASE_DIR, ".streamlit", "secrets.toml")
    if len(valores) < len(claves) and os.path.isfile(toml_path):
        try:
            import tomllib
            with open(toml_path, "rb") as f_t:
                data_t = tomllib.load(f_t)
            for k in claves:
                if k not in valores and data_t.get(k) is not None and str(data_t[k]).strip():
                    valores[k] = str(data_t[k]).strip()
        except Exception:
            pass

    base_url = valores.get("CAMARERO10_BASE_URL", "").rstrip("/")
    token = valores.get("CAMARERO10_TOKEN", "")
    return {
        "configured": bool(base_url and token),
        "base_url": base_url,
        "token": token,
    }


def _sanear_error_texto(msg, token=""):
    txt = str(msg or "")
    if token:
        txt = txt.replace(token, "***")
    return txt


def _get_json_camarero10(params=None, timeout=20, reintentos=2, cfg=None):
    """Petición GET de solo lectura a /Ekon/getTickets."""
    conf = cfg if isinstance(cfg, dict) else leer_config_camarero10()
    if not conf.get("configured"):
        return {
            "ok": False,
            "status_code": 0,
            "data": None,
            "error": "Faltan CAMARERO10_BASE_URL o CAMARERO10_TOKEN en .streamlit/secrets.toml / Secrets.",
        }
    url = f"{conf['base_url'].rstrip('/')}{ENDPOINT_EKON_TICKETS}"
    if params:
        url += "?" + urllib.parse.urlencode({k: v for k, v in params.items() if v is not None and str(v) != ""})
    hdrs = {
        "Authorization": f"Bearer {conf['token']}",
        "Accept": "application/json",
    }
    ultimo_err = ""
    ultimo_st = 0
    for intento in range(max(1, int(reintentos))):
        try:
            req = urllib.request.Request(url, headers=hdrs, method="GET")
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                ultimo_st = int(getattr(resp, "status", 200))
                raw = resp.read().decode("utf-8", errors="replace")
                data = json.loads(raw) if raw.strip() else []
                return {"ok": True, "status_code": ultimo_st, "data": data, "error": ""}
        except urllib.error.HTTPError as e_http:
            ultimo_st = int(e_http.code)
            ultimo_err = _sanear_error_texto(f"HTTP {e_http.code}: {e_http.reason}", conf["token"])
            if e_http.code in (500, 502, 503, 504) and intento + 1 < reintentos:
                continue
            return {"ok": False, "status_code": ultimo_st, "data": None, "error": ultimo_err}
        except Exception as e_gen:
            ultimo_err = _sanear_error_texto(str(e_gen), conf["token"])
            if intento + 1 < reintentos:
                continue
    return {"ok": False, "status_code": ultimo_st, "data": None, "error": ultimo_err}


def normalizar_respuesta_dia(fecha_iso, payload_json):
    """
    Convierte la respuesta cruda de /Ekon/getTickets en registros limpios por local:
    - Redondea importes con Decimal (2 dec.).
    - Recorre TODOS los tramos de IVA (0 %, 4 %, 10 %, 21 %, etc.).
    - Mapea métodos de pago (Glovo, Uber Eat, Just Eat, card, cash) y agrupa desconocidos en Otros.
    - Calcula 'firma_z' (SHA-256) sobre el desglose redondeado para detectar cierres Z duplicados.
    """
    if not isinstance(payload_json, list):
        return []
    salida = []
    for store_obj in payload_json:
        if not isinstance(store_obj, dict):
            continue
        sc = str(store_obj.get("store_code") or "").strip()
        sn = str(store_obj.get("store_name") or "").strip()
        centro = MAPA_LOCALES_CAMARERO10.get(sc, sn or f"Local {sc}")

        canales = {
            "Glovo": Decimal("0.00"),
            "Uber_Eats": Decimal("0.00"),
            "Just_Eat": Decimal("0.00"),
            "Tarjeta": Decimal("0.00"),
            "Efectivo": Decimal("0.00"),
            "Otros": Decimal("0.00"),
        }
        otros_detalle = {}
        total_con_iva = Decimal("0.00")
        total_sin_iva = Decimal("0.00")
        tramos_iva = {}
        firma_items = []

        for tx in (store_obj.get("taxes") or []):
            if not isinstance(tx, dict):
                continue
            tv_raw = str(tx.get("tax_value") or "0").replace(",", ".").strip()
            try:
                tv_dec = Decimal(tv_raw)
            except Exception:
                tv_dec = Decimal("0")
            tv_key = f"{tv_dec:.2f}"
            tramo_con = Decimal("0.00")
            divisor = Decimal("1") + (tv_dec / Decimal("100"))
            det_firma = []

            for det in (tx.get("details") or []):
                if not isinstance(det, dict):
                    continue
                mp = str(det.get("metodo_pago") or "").strip()
                imp_dec = _d2_dec(det.get("importe"))
                tramo_con += imp_dec
                total_con_iva += imp_dec
                det_firma.append((mp.lower(), str(imp_dec)))
                ml = mp.lower()
                if "glovo" in ml:
                    canales["Glovo"] += imp_dec
                elif "uber" in ml:
                    canales["Uber_Eats"] += imp_dec
                elif "just" in ml:
                    canales["Just_Eat"] += imp_dec
                elif "card" in ml or "tarjeta" in ml:
                    canales["Tarjeta"] += imp_dec
                elif "cash" in ml or "efectivo" in ml:
                    canales["Efectivo"] += imp_dec
                else:
                    canales["Otros"] += imp_dec
                    otros_detalle[mp] = _d2(Decimal(str(otros_detalle.get(mp, 0))) + imp_dec)

            tramo_sin = (tramo_con / divisor).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) if divisor > 0 else tramo_con
            total_sin_iva += tramo_sin
            tramos_iva[tv_key] = _d2(Decimal(str(tramos_iva.get(tv_key, 0))) + tramo_con)
            firma_items.append((tv_key, sorted(det_firma)))

        firma_payload = json.dumps({"store_code": sc, "taxes": sorted(firma_items)}, sort_keys=True, ensure_ascii=False)
        firma_z = hashlib.sha256(firma_payload.encode("utf-8")).hexdigest()[:16]
        total_iva = (total_con_iva - total_sin_iva).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

        dt_obj = None
        try:
            dt_obj = datetime.date.fromisoformat(str(fecha_iso))
        except ValueError:
            dt_obj = None

        salida.append({
            "Fecha_ISO": str(fecha_iso),
            "Fecha": dt_obj.strftime("%d/%m/%Y") if dt_obj else str(fecha_iso),
            "Dia_Semana": dt_obj.strftime("%A") if dt_obj else "",
            "store_code": sc,
            "Centro": centro,
            "Glovo": float(canales["Glovo"].quantize(Decimal("0.01"))),
            "Uber_Eats": float(canales["Uber_Eats"].quantize(Decimal("0.01"))),
            "Just_Eat": float(canales["Just_Eat"].quantize(Decimal("0.01"))),
            "Tarjeta": float(canales["Tarjeta"].quantize(Decimal("0.01"))),
            "Efectivo": float(canales["Efectivo"].quantize(Decimal("0.01"))),
            "Otros": float(canales["Otros"].quantize(Decimal("0.01"))),
            "Otros_Detalle": otros_detalle,
            "Total_Sin_IVA": float(total_sin_iva),
            "IVA": float(total_iva),
            "Total_Con_IVA": float(total_con_iva),
            "Tramos_IVA": tramos_iva,
            "firma_z": firma_z,
        })
    salida.sort(key=lambda r: r["store_code"])
    return salida


def obtener_ventas_dia_api(fecha_iso, store_code=None, cfg=None):
    """Consulta en solo lectura las ventas agregadas de un día ISO ('AAAA-MM-DD')."""
    params = {"date": str(fecha_iso).strip()}
    if store_code is not None and str(store_code).strip():
        params["store_code"] = str(store_code).strip()
    resp = _get_json_camarero10(params=params, cfg=cfg)
    if not resp["ok"]:
        return {"ok": False, "status_code": resp["status_code"], "registros": [], "error": resp["error"]}
    regs = normalizar_respuesta_dia(fecha_iso, resp["data"])
    return {"ok": True, "status_code": resp["status_code"], "registros": regs, "error": ""}


def probar_conexion(fecha_iso="2026-12-27", cfg=None):
    """Prueba rápida de solo lectura contra Camarero 10 sin exponer el token."""
    res = obtener_ventas_dia_api(fecha_iso, cfg=cfg)
    return {
        "ok": res["ok"],
        "status_code": res["status_code"],
        "fecha": str(fecha_iso),
        "num_locales": len(res["registros"]),
        "locales": [
            {
                "store_code": r["store_code"],
                "centro": r["Centro"],
                "total_con_iva": r["Total_Con_IVA"],
                "total_sin_iva": r["Total_Sin_IVA"],
                "firma_z": r["firma_z"],
                "tramos_iva": r["Tramos_IVA"],
            }
            for r in res["registros"]
        ],
        "error": res["error"],
    }


def detectar_duplicados_sesion_z(registros):
    """
    Detecta sesiones Z idénticas devueltas en fechas distintas para el mismo local
    (caso real detectado: 2026-12-24 y 2026-12-25 devuelven la misma firma_z).
    """
    por_clave = {}
    for r in (registros or []):
        if float(r.get("Total_Con_IVA") or 0.0) <= 0:
            continue
        clave = (str(r.get("store_code") or ""), str(r.get("firma_z") or ""))
        if not clave[1]:
            continue
        por_clave.setdefault(clave, []).append(r)

    alertas = []
    for (sc, fz), items in por_clave.items():
        fechas = sorted({str(x.get("Fecha_ISO") or x.get("Fecha") or "") for x in items})
        if len(fechas) > 1:
            alertas.append({
                "store_code": sc,
                "Centro": items[0].get("Centro", ""),
                "firma_z": fz,
                "fechas": fechas,
                "total_con_iva": items[0].get("Total_Con_IVA", 0.0),
                "motivo": f"Misma sesión Z ({fz}) en fechas {fechas} — riesgo de doble contabilización.",
            })
    return alertas


def comparar_con_registro_local(fecha_iso, ruta_csv=None, registros_api=None, cfg=None):
    """Compara (solo lectura) los importes de Camarero 10 frente a Registro_Ventas_Diarias.csv."""
    ruta = ruta_csv or ARCHIVO_VENTAS_DIARIAS
    if registros_api is None:
        res_api = obtener_ventas_dia_api(fecha_iso, cfg=cfg)
        if not res_api["ok"]:
            return {"ok": False, "error": res_api["error"], "comparativa": []}
        registros_api = res_api["registros"]

    dt_obj = datetime.date.fromisoformat(str(fecha_iso))
    fecha_es = dt_obj.strftime("%d/%m/%Y")
    local_map = {}
    if os.path.isfile(ruta):
        with open(ruta, "r", encoding="utf-8-sig") as f_c:
            for row in csv.DictReader(f_c):
                if str(row.get("Fecha") or "").strip() == fecha_es:
                    local_map[str(row.get("Centro") or "").strip()] = row

    comparativa = []
    for r_api in registros_api:
        cen = r_api["Centro"]
        row_l = local_map.get(cen)
        if not row_l:
            comparativa.append({
                "Centro": cen,
                "estado": "SOLO_EN_API",
                "con_iva_api": r_api["Total_Con_IVA"],
                "con_iva_csv": None,
                "dif_con_iva": None,
            })
            continue
        con_csv = _d2(row_l.get("Total_Con_IVA"))
        sin_csv = _d2(row_l.get("Total_Sin_IVA"))
        dif_con = _d2(r_api["Total_Con_IVA"] - con_csv)
        dif_sin = _d2(r_api["Total_Sin_IVA"] - sin_csv)
        difs_canal = {}
        for k_c in ("Glovo", "Uber_Eats", "Just_Eat", "Tarjeta", "Efectivo"):
            v_c = _d2(row_l.get(k_c))
            if abs(r_api[k_c] - v_c) > 0.01:
                difs_canal[k_c] = {"api": r_api[k_c], "csv": v_c, "dif": _d2(r_api[k_c] - v_c)}
        comparativa.append({
            "Centro": cen,
            "estado": "CUADRA" if (abs(dif_con) <= 0.01 and not difs_canal and r_api["Otros"] == 0) else "DIFERENCIA",
            "con_iva_api": r_api["Total_Con_IVA"],
            "con_iva_csv": con_csv,
            "dif_con_iva": dif_con,
            "sin_iva_api": r_api["Total_Sin_IVA"],
            "sin_iva_csv": sin_csv,
            "dif_sin_iva": dif_sin,
            "difs_canal": difs_canal,
            "otros": r_api["Otros"],
            "firma_z": r_api["firma_z"],
        })
    return {"ok": True, "error": "", "comparativa": comparativa}


COLUMNAS_VENTAS_DIARIAS = [
    "Fecha", "Dia_Semana", "Centro", "Glovo", "Uber_Eats",
    "Just_Eat", "Tarjeta", "Efectivo", "Total_Sin_IVA", "IVA", "Total_Con_IVA",
]


def _dia_semana_en(fecha_iso_o_es):
    s = str(fecha_iso_o_es or "").strip()
    dt_obj = None
    try:
        dt_obj = datetime.date.fromisoformat(s)
    except ValueError:
        try:
            dt_obj = datetime.datetime.strptime(s, "%d/%m/%Y").date()
        except ValueError:
            return ""
    return dt_obj.strftime("%A")


def obtener_rango_ventas_api(fecha_inicio, fecha_fin, store_code=None, max_dias=14, cfg=None):
    """Consulta en solo lectura un rango acotado de fechas (máximo 14 días)."""
    if isinstance(fecha_inicio, str):
        fecha_inicio = datetime.date.fromisoformat(fecha_inicio)
    if isinstance(fecha_fin, str):
        fecha_fin = datetime.date.fromisoformat(fecha_fin)
    if fecha_fin < fecha_inicio:
        return {"ok": False, "error": "La fecha final no puede ser anterior a la inicial.", "registros": [], "alertas_z": [], "errores_dia": []}
    num_dias = (fecha_fin - fecha_inicio).days + 1
    if num_dias > max_dias:
        return {"ok": False, "error": f"Máximo {max_dias} días por consulta (has seleccionado {num_dias}).", "registros": [], "alertas_z": [], "errores_dia": []}

    registros = []
    errores_dia = []
    cur = fecha_inicio
    while cur <= fecha_fin:
        res = obtener_ventas_dia_api(cur.isoformat(), store_code=store_code, cfg=cfg)
        if not res["ok"]:
            errores_dia.append(f"{cur.isoformat()}: {res['error']}")
        else:
            registros.extend(res["registros"])
        cur += datetime.timedelta(days=1)

    alertas_z = detectar_duplicados_sesion_z(registros)
    return {
        "ok": len(errores_dia) < num_dias,
        "error": "; ".join(errores_dia[:3]) if errores_dia else "",
        "registros": registros,
        "alertas_z": alertas_z,
        "errores_dia": errores_dia,
    }


def _detectar_duplicado_contra_csv(reg, filas_existentes):
    """Evita duplicar un cierre Z si se consulta un día hoy y el siguiente mañana."""
    if float(reg.get("Total_Con_IVA") or 0.0) <= 0:
        return ""
    cen = str(reg.get("Centro") or "").strip()
    fecha_es = str(reg.get("Fecha") or "").strip()
    firma_canales = (
        _d2(reg.get("Total_Con_IVA")),
        _d2(reg.get("Glovo")),
        _d2(reg.get("Uber_Eats")),
        _d2(reg.get("Just_Eat")),
        _d2(reg.get("Tarjeta")),
        _d2(reg.get("Efectivo")),
    )
    for row in filas_existentes:
        if str(row.get("Centro") or "").strip() != cen:
            continue
        f_row = str(row.get("Fecha") or "").strip()
        if not f_row or f_row == fecha_es:
            continue
        row_canales = (
            _d2(row.get("Total_Con_IVA")),
            _d2(row.get("Glovo")),
            _d2(row.get("Uber_Eats")),
            _d2(row.get("Just_Eat")),
            _d2(row.get("Tarjeta")),
            _d2(row.get("Efectivo")),
        )
        if row_canales == firma_canales:
            return f_row
    return ""


def guardar_ventas_diarias_manual(registros_seleccionados, ruta_csv=None, sobrescribir_existentes=False, confirmar_duplicado_z=False, sync_nube=False):
    """
    Guardado MANUAL explícito en Registro_Ventas_Diarias.csv (no toca Registro_Ventas_Semanales.csv).
    - Bloquea sesiones Z duplicadas dentro del lote o con importes idénticos a otra fecha ya guardada.
    - No sobrescribe filas (Fecha, Centro) existentes salvo sobrescribir_existentes=True.
    - Escritura atómica (.tmp + os.replace) y sync opcional con GitHub.
    """
    ruta = ruta_csv or ARCHIVO_VENTAS_DIARIAS
    if not registros_seleccionados:
        return {"ok": False, "error": "No hay filas seleccionadas.", "insertadas": 0, "actualizadas": 0, "omitidas": [], "bloqueadas_z": []}

    if sync_nube and ruta == ARCHIVO_VENTAS_DIARIAS:
        try:
            from sync_repo import refrescar_csv_desde_github
            refrescar_csv_desde_github("Registro_Ventas_Diarias.csv", force=True)
        except Exception:
            pass

    filas = []
    if os.path.isfile(ruta) and os.path.getsize(ruta) > 0:
        with open(ruta, "r", newline="", encoding="utf-8-sig") as f_in:
            lector = csv.DictReader(f_in)
            for r in lector:
                filas.append({col: str(r.get(col, "") or "").strip() for col in COLUMNAS_VENTAS_DIARIAS})

    alertas_lote = detectar_duplicados_sesion_z(registros_seleccionados)
    claves_z_lote = {(a["store_code"], a["firma_z"]) for a in alertas_lote}

    indice_pos = {(r["Fecha"], r["Centro"]): i for i, r in enumerate(filas)}
    insertadas = 0
    actualizadas = 0
    omitidas = []
    bloqueadas_z = []

    for reg in registros_seleccionados:
        fecha_es = str(reg.get("Fecha") or "").strip()
        cen = str(reg.get("Centro") or "").strip()
        sc = str(reg.get("store_code") or "").strip()
        fz = str(reg.get("firma_z") or "").strip()
        if not fecha_es or not cen:
            continue

        dup_csv_fecha = _detectar_duplicado_contra_csv(reg, filas)
        es_dup_z = ((sc, fz) in claves_z_lote) or bool(dup_csv_fecha)
        if es_dup_z and not confirmar_duplicado_z:
            detalle = f"coincide con {dup_csv_fecha}" if dup_csv_fecha else f"firma_z {fz} repetida en el lote"
            bloqueadas_z.append(f"{fecha_es} · {cen} ({detalle})")
            continue

        nueva_fila = {
            "Fecha": fecha_es,
            "Dia_Semana": reg.get("Dia_Semana") or _dia_semana_en(fecha_es),
            "Centro": cen,
            "Glovo": f"{_d2(reg.get('Glovo')):.2f}",
            "Uber_Eats": f"{_d2(reg.get('Uber_Eats')):.2f}",
            "Just_Eat": f"{_d2(reg.get('Just_Eat')):.2f}",
            "Tarjeta": f"{_d2(reg.get('Tarjeta')):.2f}",
            "Efectivo": f"{_d2(reg.get('Efectivo')):.2f}",
            "Total_Sin_IVA": f"{_d2(reg.get('Total_Sin_IVA')):.2f}",
            "IVA": f"{_d2(reg.get('IVA')):.2f}",
            "Total_Con_IVA": f"{_d2(reg.get('Total_Con_IVA')):.2f}",
        }

        clave = (fecha_es, cen)
        if clave in indice_pos:
            if not sobrescribir_existentes:
                omitidas.append(f"{fecha_es} · {cen} (ya existe en CSV)")
                continue
            filas[indice_pos[clave]] = nueva_fila
            actualizadas += 1
        else:
            indice_pos[clave] = len(filas)
            filas.append(nueva_fila)
            insertadas += 1

    if insertadas == 0 and actualizadas == 0:
        return {
            "ok": False,
            "error": "No se guardó ninguna fila (bloqueadas por cierre Z duplicado o ya existentes).",
            "insertadas": 0,
            "actualizadas": 0,
            "omitidas": omitidas,
            "bloqueadas_z": bloqueadas_z,
        }

    # Ordenar cronológicamente manteniendo centros agrupados limpiamente
    def _sort_key(row):
        try:
            d_o = datetime.datetime.strptime(row["Fecha"], "%d/%m/%Y").date()
        except ValueError:
            d_o = datetime.date.max
        return (d_o, row["Centro"])

    filas.sort(key=_sort_key)

    tmp_p = ruta + ".tmp"
    with open(tmp_p, "w", newline="", encoding="utf-8-sig") as f_out:
        w = csv.DictWriter(f_out, fieldnames=COLUMNAS_VENTAS_DIARIAS)
        w.writeheader()
        w.writerows(filas)
    os.replace(tmp_p, ruta)

    sync_ok = True
    if sync_nube and ruta == ARCHIVO_VENTAS_DIARIAS:
        try:
            from sync_repo import sync_files_batch
            sync_ok = bool(sync_files_batch(
                ["Registro_Ventas_Diarias.csv"],
                commit_msg=f"Camarero 10 Fase 1 (manual): +{insertadas} nuevas / ~{actualizadas} actualizadas en ventas diarias",
            ))
        except Exception:
            sync_ok = False

    return {
        "ok": True,
        "error": "" if sync_ok else "Guardado en local, pero falló la subida a GitHub.",
        "insertadas": insertadas,
        "actualizadas": actualizadas,
        "omitidas": omitidas,
        "bloqueadas_z": bloqueadas_z,
        "sync_ok": sync_ok,
    }


def render_vista_previa_camarero10():
    """
    Fase 1 conservadora: vista previa y comparador en vivo contra Registro_Ventas_Diarias.csv.
    - NO escribe nada de forma automática.
    - NO modifica Registro_Ventas_Semanales.csv ni Stock_Actual.csv.
    """
    if st is None:
        return
    try:
        import pandas as pd
    except ImportError:
        pd = None

    st.info(
        "🔍 **Fase 1 — Vista Previa y Comparador (Modo Seguro):** consulta `/Ekon/getTickets` en **solo lectura** "
        "y compáralo con tus cierres del TPV y `Registro_Ventas_Diarias.csv`. "
        "No guarda nada automáticamente ni toca `Registro_Ventas_Semanales.csv` ni el stock."
    )
    flash_c10 = st.session_state.pop("c10_save_flash", "")
    if flash_c10:
        st.success(flash_c10)
    ui_nonce = int(st.session_state.get("c10_ui_nonce", 0) or 0)

    cfg = leer_config_camarero10()
    if not cfg["configured"]:
        st.warning(
            "⚠️ Faltan `CAMARERO10_BASE_URL` y/o `CAMARERO10_TOKEN` en los **Secrets** de este entorno "
            "(en local: `.streamlit/secrets.toml`; en Streamlit Cloud: *Settings → Secrets*)."
        )
        return

    hoy = datetime.date.today()
    ayer = hoy - datetime.timedelta(days=1)
    c1, c2, c3, c4 = st.columns([1.2, 1.2, 1.4, 1.2])
    with c1:
        f_ini = st.date_input("Desde fecha:", value=ayer, max_value=hoy, format="DD/MM/YYYY", key="c10_f_ini")
    with c2:
        f_fin = st.date_input("Hasta fecha:", value=ayer, max_value=hoy, format="DD/MM/YYYY", key="c10_f_fin")
    with c3:
        filtro_local = st.selectbox(
            "Local:",
            ["Todos (1 y 2)", "1 · Blitz Juan de Borbón", "2 · Blitz Ronda Sur"],
            key="c10_sel_local",
        )
    with c4:
        st.markdown("<div style='height:27px;'></div>", unsafe_allow_html=True)
        btn_consultar = st.button("🔍 Consultar API", type="primary", use_container_width=True, key="btn_c10_consultar")

    st.caption(
        "💡 **Prueba rápida sugerida:** consulta **`27/12/2026`** (debe dar `🟢 Cuadra`), luego **`24/12` al `25/12/2026`** "
        "(debe saltar la alerta roja de cierre Z repetido) y a partir de mañana **`30/12`**, **`31/12`**... frente a tu cierre del TPV."
    )

    if btn_consultar:
        sc_filtro = "1" if filtro_local.startswith("1") else ("2" if filtro_local.startswith("2") else None)
        with st.spinner("Consultando Camarero 10 en solo lectura..."):
            try:
                from sync_repo import refrescar_csv_desde_github
                refrescar_csv_desde_github("Registro_Ventas_Diarias.csv", ttl_segundos=10)
            except Exception:
                pass
            res_rango = obtener_rango_ventas_api(f_ini, f_fin, store_code=sc_filtro, max_dias=14, cfg=cfg)
        st.session_state["c10_preview_res"] = res_rango
        st.session_state["c10_ui_nonce"] = ui_nonce + 1
        ui_nonce += 1

    res_prev = st.session_state.get("c10_preview_res")
    if not res_prev:
        return

    if not res_prev.get("ok") and res_prev.get("error"):
        st.error(f"❌ No se pudo consultar Camarero 10: {res_prev['error']}")
        return
    if res_prev.get("errores_dia"):
        st.warning(f"⚠️ Algunos días devolvieron aviso: {'; '.join(res_prev['errores_dia'][:3])}")

    registros = res_prev.get("registros") or []
    alertas_z = res_prev.get("alertas_z") or []
    if not registros:
        st.info("ℹ️ La API no devolvió ventas para ese rango (días cerrados o aún sin cierre Z).")
        return

    if alertas_z:
        for az in alertas_z:
            st.error(
                f"🚨 **SESIÓN Z REPETIDA ({az['Centro']}):** las fechas **`{', '.join(az['fechas'])}`** devuelven "
                f"exactamente el mismo cierre (**{az['total_con_iva']:.2f} €**, firma `{az['firma_z']}`). "
                "Bloqueadas contra guardado para evitar duplicar ventas."
            )

    # Cargar CSV actual para comparar en vivo
    filas_csv = []
    mapa_csv = {}
    if os.path.isfile(ARCHIVO_VENTAS_DIARIAS):
        with open(ARCHIVO_VENTAS_DIARIAS, "r", encoding="utf-8-sig") as f_c:
            for row in csv.DictReader(f_c):
                filas_csv.append(row)
                mapa_csv[(str(row.get("Fecha") or "").strip(), str(row.get("Centro") or "").strip())] = row

    claves_z_rep = {(a["store_code"], a["firma_z"]) for a in alertas_z}
    filas_tabla = []
    opciones_guardar = {}
    n_cuadra = n_dif = n_nuevo = n_dupz = 0
    avisos_iva_otros = []

    for reg in registros:
        clave_fc = (reg["Fecha"], reg["Centro"])
        row_l = mapa_csv.get(clave_fc)
        dup_csv_f = _detectar_duplicado_contra_csv(reg, filas_csv)
        es_dup_z = ((reg["store_code"], reg["firma_z"]) in claves_z_rep) or bool(dup_csv_f)

        if es_dup_z:
            est = f"🚨 Z repetida ({dup_csv_f or 'en lote'})"
            n_dupz += 1
            con_csv = _d2(row_l.get("Total_Con_IVA")) if row_l else None
            dif_con = _d2(reg["Total_Con_IVA"] - con_csv) if row_l else None
            sin_csv = _d2(row_l.get("Total_Sin_IVA")) if row_l else None
        elif row_l is None:
            est = "🆕 Nuevo"
            n_nuevo += 1
            con_csv = None
            dif_con = None
            sin_csv = None
        else:
            con_csv = _d2(row_l.get("Total_Con_IVA"))
            sin_csv = _d2(row_l.get("Total_Sin_IVA"))
            dif_con = _d2(reg["Total_Con_IVA"] - con_csv)
            dif_canal = any(abs(reg[k] - _d2(row_l.get(k))) > 0.01 for k in ("Glovo", "Uber_Eats", "Just_Eat", "Tarjeta", "Efectivo"))
            if abs(dif_con) <= 0.01 and not dif_canal and reg["Otros"] == 0:
                est = "🟢 Cuadra"
                n_cuadra += 1
            else:
                est = "🟡 Diferencia"
                n_dif += 1

        if any(k != "10.00" for k in (reg.get("Tramos_IVA") or {})):
            avisos_iva_otros.append(f"{reg['Fecha']} {reg['Centro']}: IVA {reg['Tramos_IVA']}")
        if reg.get("Otros", 0.0) > 0:
            avisos_iva_otros.append(f"{reg['Fecha']} {reg['Centro']}: otros métodos {reg['Otros_Detalle']}")

        tramos_txt = " | ".join(f"{k}%: {v:.2f}€" for k, v in sorted((reg.get("Tramos_IVA") or {}).items()))
        filas_tabla.append({
            "Fecha": reg["Fecha"],
            "Centro": reg["Centro"],
            "Estado": est,
            "Glovo": reg["Glovo"],
            "Uber Eats": reg["Uber_Eats"],
            "Just Eat": reg["Just_Eat"],
            "Tarjeta": reg["Tarjeta"],
            "Efectivo": reg["Efectivo"],
            "Total Con IVA (API)": reg["Total_Con_IVA"],
            "Total Con IVA (CSV)": con_csv,
            "Dif. (€)": dif_con,
            "Sin IVA (API)": reg["Total_Sin_IVA"],
            "Sin IVA (CSV)": sin_csv,
            "Tramos IVA": tramos_txt,
            "Firma Z": reg["firma_z"],
        })
        etiq_opt = f"{reg['Fecha']} · {reg['Centro']} · {reg['Total_Con_IVA']:.2f} € ({est})"
        opciones_guardar[etiq_opt] = (reg, es_dup_z, row_l is not None)

    m1, m2, m3, m4 = st.columns(4)
    m1.metric("🟢 Cuadran", n_cuadra)
    m2.metric("🆕 Nuevos", n_nuevo)
    m3.metric("🟡 Diferencia", n_dif)
    m4.metric("🚨 Z repetida", n_dupz)

    if avisos_iva_otros:
        st.warning("ℹ️ **Conceptos especiales detectados:** " + " · ".join(avisos_iva_otros))

    if pd is not None:
        st.dataframe(pd.DataFrame(filas_tabla), use_container_width=True, hide_index=True)
    else:
        st.write(filas_tabla)

    with st.expander("💾 Guardar días seleccionados en Registro_Ventas_Diarias.csv (Manual y protegido)", expanded=False):
        st.caption(
            "Solo se guardarán las filas que selecciones y confirmes abajo. "
            "`Registro_Ventas_Semanales.csv` y el stock **no se modifican** en Fase 1."
        )
        default_sel = [k for k, (_, es_z, ya_ex) in opciones_guardar.items() if (not es_z and not ya_ex)]
        sel_keys = st.multiselect(
            "Selecciona los días a guardar:",
            options=list(opciones_guardar.keys()),
            default=default_sel,
            key=f"c10_sel_guardar_{ui_nonce}",
        )
        permitir_sobre = st.checkbox(
            "Permitir sobrescribir días que ya existen en Registro_Ventas_Diarias.csv",
            value=False,
            key=f"c10_chk_sobre_{ui_nonce}",
        )
        conf_manual = st.checkbox(
            "🔒 Confirmo que he revisado estos importes frente a mi cierre del TPV",
            value=False,
            key=f"c10_chk_confirmar_{ui_nonce}",
        )
        if st.button(
            "💾 Guardar selección en Ventas Diarias",
            type="primary",
            disabled=not (sel_keys and conf_manual),
            key=f"btn_c10_guardar_manual_{ui_nonce}",
        ):
            regs_sel = [opciones_guardar[k][0] for k in sel_keys]
            res_g = guardar_ventas_diarias_manual(
                regs_sel,
                sobrescribir_existentes=permitir_sobre,
                confirmar_duplicado_z=False,
                sync_nube=True,
            )
            if res_g["ok"]:
                msg_ok = f"✅ Guardado completado: **{res_g['insertadas']}** nueva(s), **{res_g['actualizadas']}** actualizada(s)."
                if res_g.get("sync_ok"):
                    msg_ok += " Sincronizado con GitHub."
                avisos_post = []
                if res_g.get("bloqueadas_z"):
                    avisos_post.append("🚨 Bloqueadas Z: " + "; ".join(res_g["bloqueadas_z"]))
                if res_g.get("omitidas"):
                    avisos_post.append("ℹ️ Omitidas (ya existían): " + "; ".join(res_g["omitidas"]))
                st.session_state["c10_save_flash"] = msg_ok + (" · " + " | ".join(avisos_post) if avisos_post else "")
                st.session_state["c10_ui_nonce"] = ui_nonce + 1
                st.rerun()
            else:
                st.error(f"⚠️ {res_g.get('error')}")
                if res_g.get("bloqueadas_z"):
                    st.error("🚨 Bloqueadas por cierre Z repetido: " + "; ".join(res_g["bloqueadas_z"]))
                if res_g.get("omitidas"):
                    st.info("ℹ️ Ya estaban guardadas en el CSV (marca *Permitir sobrescribir* si quieres actualizarlas): " + "; ".join(res_g["omitidas"]))

