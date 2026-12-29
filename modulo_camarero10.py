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
