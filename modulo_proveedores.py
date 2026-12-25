# -*- coding: utf-8 -*-
"""
MÓDULO: Maestro Dinámico de Proveedores (Alimentación y Suministros / Gastos Fijos)
Blitz Burger / Blitz Food S.L.
"""

import os
import re
import time
import unicodedata

try:
    import streamlit as st
except ImportError:
    st = None

try:
    import pandas as pd
except ImportError:
    pd = None


BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ARCHIVO_PROVEEDORES = os.path.join(BASE_DIR, "Proveedores.csv")

COLUMNAS_PROVEEDORES = [
    "Proveedor",
    "CIF",
    "Alias",
    "Categoria",
    "Tipo_Proveedor",
    "Periodicidad",
    "Subtipo_Gasto",
    "Centro_Defecto",
    "Tolerancia_Euros",
    "Correo",
    "Contacto",
    "Telefono",
    "Notas",
]

CATEGORIAS_PROVEEDOR = [
    "Alimentación / Mercancía",
    "Suministros / Gasto Fijo",
]

TIPOS_PROVEEDOR = [
    "Puntual",
    "Fijo",
]

PERIODICIDADES_FIJO = [
    "Quincenal",
    "Mensual",
    "Trimestral",
    "Anual",
]

SUBTIPOS_GASTO = [
    "-",
    "Suministros",
    "Suministros / Telefonía",
    "Suministros / Alarma",
    "Suministros / Software TPV",
    "Alquiler",
    "Gasto fijo / Software",
    "Gasto fijo / Asesoría",
    "Personal / Prevención",
    "Marketing / Otros Fijos",
    "Otros Fijos",
]

CENTROS_DEFECTO = [
    "Auto (según factura/albarán)",
    "Blitz Ronda Sur",
    "Blitz Juan de Borbón",
    "General",
]

_CIF_PROPIOS_IGNORAR = {"B75760785"}

_SEMILLA_PROVEEDORES = [
    # Alimentación / Mercancía
    {"Proveedor": "Makro", "CIF": "A28647451", "Alias": "makro distribucion mayorista", "Categoria": "Alimentación / Mercancía", "Subtipo_Gasto": "-", "Centro_Defecto": "Auto (según factura/albarán)", "Tolerancia_Euros": "0.05", "Correo": "", "Contacto": "", "Telefono": "", "Notas": ""},
    {"Proveedor": "Morales", "CIF": "", "Alias": "hermanos morales, servicio integral de alimentacion", "Categoria": "Alimentación / Mercancía", "Subtipo_Gasto": "-", "Centro_Defecto": "Auto (según factura/albarán)", "Tolerancia_Euros": "0.05", "Correo": "", "Contacto": "", "Telefono": "", "Notas": ""},
    {"Proveedor": "Joaquín Ayora", "CIF": "A46308433", "Alias": "ayora, jasa, joaquin ayora s.a.u.", "Categoria": "Alimentación / Mercancía", "Subtipo_Gasto": "-", "Centro_Defecto": "Auto (según factura/albarán)", "Tolerancia_Euros": "0.05", "Correo": "", "Contacto": "", "Telefono": "", "Notas": ""},
    {"Proveedor": "Lucas Caballero", "CIF": "", "Alias": "lucas caballero sl", "Categoria": "Alimentación / Mercancía", "Subtipo_Gasto": "-", "Centro_Defecto": "Auto (según factura/albarán)", "Tolerancia_Euros": "0.05", "Correo": "", "Contacto": "", "Telefono": "", "Notas": ""},
    {"Proveedor": "Pedro Díaz", "CIF": "", "Alias": "pedrodiaz, pedro diaz", "Categoria": "Alimentación / Mercancía", "Subtipo_Gasto": "-", "Centro_Defecto": "Auto (según factura/albarán)", "Tolerancia_Euros": "0.05", "Correo": "", "Contacto": "", "Telefono": "", "Notas": ""},
    {"Proveedor": "Macanao", "CIF": "", "Alias": "comercializadora macanao", "Categoria": "Alimentación / Mercancía", "Subtipo_Gasto": "-", "Centro_Defecto": "Auto (según factura/albarán)", "Tolerancia_Euros": "0.05", "Correo": "", "Contacto": "", "Telefono": "", "Notas": "Proveedor de alimentación (siempre con albarán)"},
    {"Proveedor": "Ángel Linares", "CIF": "", "Alias": "angel linares", "Categoria": "Alimentación / Mercancía", "Subtipo_Gasto": "-", "Centro_Defecto": "Auto (según factura/albarán)", "Tolerancia_Euros": "0.05", "Correo": "", "Contacto": "", "Telefono": "", "Notas": ""},
    {"Proveedor": "La Vaca Rosa", "CIF": "B05504725", "Alias": "vaca rosa, paco rosa, pacorosa, carnespacorosa", "Categoria": "Alimentación / Mercancía", "Subtipo_Gasto": "-", "Centro_Defecto": "Auto (según factura/albarán)", "Tolerancia_Euros": "0.07", "Correo": "", "Contacto": "", "Telefono": "", "Notas": "Redondeo admitido ±0,07 €"},
    {"Proveedor": "Aceites Manzano", "CIF": "", "Alias": "manzano, famosol, c05335, c05341", "Categoria": "Alimentación / Mercancía", "Subtipo_Gasto": "-", "Centro_Defecto": "Auto (según factura/albarán)", "Tolerancia_Euros": "0.05", "Correo": "", "Contacto": "", "Telefono": "", "Notas": ""},
    {"Proveedor": "Cielo de Boca", "CIF": "", "Alias": "cielo de boca", "Categoria": "Alimentación / Mercancía", "Subtipo_Gasto": "-", "Centro_Defecto": "Auto (según factura/albarán)", "Tolerancia_Euros": "0.05", "Correo": "", "Contacto": "", "Telefono": "", "Notas": "Promoción 10+1 en pan"},
    {"Proveedor": "Coca-Cola", "CIF": "", "Alias": "coca cola, cocacola, coca-cola europacific partners, cocoa-cola europacific partners", "Categoria": "Alimentación / Mercancía", "Subtipo_Gasto": "-", "Centro_Defecto": "Auto (según factura/albarán)", "Tolerancia_Euros": "0.05", "Correo": "", "Contacto": "", "Telefono": "", "Notas": ""},
    {"Proveedor": "Nicolás y Valero", "CIF": "", "Alias": "nicolas valero, nicolas y valero", "Categoria": "Alimentación / Mercancía", "Subtipo_Gasto": "-", "Centro_Defecto": "Auto (según factura/albarán)", "Tolerancia_Euros": "0.05", "Correo": "", "Contacto": "", "Telefono": "", "Notas": ""},
    {"Proveedor": "Riscales", "CIF": "", "Alias": "riscales alimentacion", "Categoria": "Alimentación / Mercancía", "Subtipo_Gasto": "-", "Centro_Defecto": "Auto (según factura/albarán)", "Tolerancia_Euros": "0.05", "Correo": "", "Contacto": "", "Telefono": "", "Notas": ""},
    {"Proveedor": "Andrés Mármol", "CIF": "", "Alias": "andres marmol", "Categoria": "Alimentación / Mercancía", "Subtipo_Gasto": "-", "Centro_Defecto": "Auto (según factura/albarán)", "Tolerancia_Euros": "0.05", "Correo": "", "Contacto": "", "Telefono": "", "Notas": ""},
    {"Proveedor": "Zambú", "CIF": "", "Alias": "zambu, zambu higiene", "Categoria": "Alimentación / Mercancía", "Subtipo_Gasto": "-", "Centro_Defecto": "Auto (según factura/albarán)", "Tolerancia_Euros": "0.05", "Correo": "", "Contacto": "", "Telefono": "", "Notas": ""},
    {"Proveedor": "Gloria", "CIF": "", "Alias": "gloria", "Categoria": "Alimentación / Mercancía", "Subtipo_Gasto": "-", "Centro_Defecto": "Auto (según factura/albarán)", "Tolerancia_Euros": "0.05", "Correo": "", "Contacto": "", "Telefono": "", "Notas": ""},
    # Suministros / Gasto Fijo (sin albarán -> Semáforo Azul)
    {"Proveedor": "Iris Energía Eficiente", "CIF": "", "Alias": "iris energia, iris energia eficiente", "Categoria": "Suministros / Gasto Fijo", "Subtipo_Gasto": "Suministros", "Centro_Defecto": "Auto (según factura/albarán)", "Tolerancia_Euros": "0.05", "Correo": "", "Contacto": "", "Telefono": "", "Notas": ""},
    {"Proveedor": "Iberdrola", "CIF": "", "Alias": "iberdrola clientes", "Categoria": "Suministros / Gasto Fijo", "Subtipo_Gasto": "Suministros", "Centro_Defecto": "Auto (según factura/albarán)", "Tolerancia_Euros": "0.05", "Correo": "", "Contacto": "", "Telefono": "", "Notas": ""},
    {"Proveedor": "Aguas de Murcia", "CIF": "", "Alias": "emuasa, aguas de murcia", "Categoria": "Suministros / Gasto Fijo", "Subtipo_Gasto": "Suministros", "Centro_Defecto": "Auto (según factura/albarán)", "Tolerancia_Euros": "0.05", "Correo": "", "Contacto": "", "Telefono": "", "Notas": ""},
    {"Proveedor": "Telefónica", "CIF": "", "Alias": "telefonica, movistar", "Categoria": "Suministros / Gasto Fijo", "Subtipo_Gasto": "Suministros / Telefonía", "Centro_Defecto": "Auto (según factura/albarán)", "Tolerancia_Euros": "0.05", "Correo": "", "Contacto": "", "Telefono": "", "Notas": "Fibra locales auto; 3 líneas móviles corporativas va a General"},
    {"Proveedor": "Camarero 10", "CIF": "B87965752", "Alias": "camarero10, digital restaurant", "Categoria": "Suministros / Gasto Fijo", "Subtipo_Gasto": "Suministros / Software TPV", "Centro_Defecto": "Auto (según factura/albarán)", "Tolerancia_Euros": "0.05", "Correo": "", "Contacto": "", "Telefono": "", "Notas": ""},
    {"Proveedor": "Supra Seguridad", "CIF": "", "Alias": "supra, supra seguridad", "Categoria": "Suministros / Gasto Fijo", "Subtipo_Gasto": "Suministros / Alarma", "Centro_Defecto": "Auto (según factura/albarán)", "Tolerancia_Euros": "0.05", "Correo": "", "Contacto": "", "Telefono": "", "Notas": "Alarma CRA locales"},
    {"Proveedor": "Ingeniatic", "CIF": "", "Alias": "ingeniatic, ubiot", "Categoria": "Suministros / Gasto Fijo", "Subtipo_Gasto": "Gasto fijo / Software", "Centro_Defecto": "General", "Tolerancia_Euros": "0.05", "Correo": "", "Contacto": "", "Telefono": "", "Notas": "Control de fichajes UbIoT"},
    {"Proveedor": "Gálvez Abogados", "CIF": "", "Alias": "galvez abogados", "Categoria": "Suministros / Gasto Fijo", "Subtipo_Gasto": "Gasto fijo / Asesoría", "Centro_Defecto": "General", "Tolerancia_Euros": "0.05", "Correo": "", "Contacto": "", "Telefono": "", "Notas": "Iguala mensual laboralista"},
    {"Proveedor": "Avanta Prevención", "CIF": "", "Alias": "avanta, avanta prevencion, avanta prevencion integral", "Categoria": "Suministros / Gasto Fijo", "Subtipo_Gasto": "Personal / Prevención", "Centro_Defecto": "General", "Tolerancia_Euros": "0.05", "Correo": "", "Contacto": "", "Telefono": "", "Notas": "Reconocimientos médicos y prevención"},
    {"Proveedor": "Argot Mediterráneo", "CIF": "", "Alias": "argot mediterraneo", "Categoria": "Suministros / Gasto Fijo", "Subtipo_Gasto": "Alquiler", "Centro_Defecto": "Blitz Juan de Borbón", "Tolerancia_Euros": "0.05", "Correo": "", "Contacto": "", "Telefono": "", "Notas": "Alquiler local Juan de Borbón"},
    {"Proveedor": "Clínica Veterinaria El Carmen", "CIF": "", "Alias": "clinica veterinaria el carmen", "Categoria": "Suministros / Gasto Fijo", "Subtipo_Gasto": "Alquiler", "Centro_Defecto": "Blitz Ronda Sur", "Tolerancia_Euros": "0.05", "Correo": "", "Contacto": "", "Telefono": "", "Notas": "Alquiler local Ronda Sur"},
    {"Proveedor": "eifaro (Fernando Méndez)", "CIF": "", "Alias": "eifaro, fernando mendez", "Categoria": "Suministros / Gasto Fijo", "Subtipo_Gasto": "Marketing / Otros Fijos", "Centro_Defecto": "General", "Tolerancia_Euros": "0.05", "Correo": "", "Contacto": "Fernando Méndez", "Telefono": "", "Notas": "Marketing mensual"},
    {"Proveedor": "LIMCAMAR, S.L.", "CIF": "", "Alias": "limcamar", "Categoria": "Suministros / Gasto Fijo", "Subtipo_Gasto": "Otros Fijos", "Centro_Defecto": "Auto (según factura/albarán)", "Tolerancia_Euros": "0.05", "Correo": "", "Contacto": "", "Telefono": "", "Notas": ""},
]


def _enriquecer_semilla_frecuencia():
    for r in _SEMILLA_PROVEEDORES:
        if "Tipo_Proveedor" not in r:
            es_fijo = ("suministro" in r.get("Categoria", "").lower() or "fijo" in r.get("Categoria", "").lower())
            r["Tipo_Proveedor"] = "Fijo" if es_fijo else "Puntual"
        if "Periodicidad" not in r:
            if r["Tipo_Proveedor"] == "Fijo":
                r["Periodicidad"] = "Anual" if "Avanta" in r.get("Proveedor", "") else "Mensual"
            else:
                r["Periodicidad"] = "-"


_enriquecer_semilla_frecuencia()


def _norm_prov_txt(texto):
    if not texto:
        return ""
    t = str(texto).strip().lower()
    t = unicodedata.normalize("NFD", t)
    t = "".join(c for c in t if unicodedata.category(c) != "Mn")
    t = re.sub(r"\b(s\.?a\.?u?\.?|s\.?l\.?u?\.?)\b", "", t)
    t = re.sub(r"[^\w\s]", "", t)
    return re.sub(r"\s+", " ", t).strip()


def normalizar_cif(cif):
    """Normaliza CIF/NIF dejando solo alfanuméricos en mayúscula y descartando el de Blitz Food."""
    c = re.sub(r"[^A-Za-z0-9]", "", str(cif or "")).upper().strip()
    if not c or c in _CIF_PROPIOS_IGNORAR:
        return ""
    return c


def inicializar_proveedores_si_falta():
    """Crea Proveedores.csv con la semilla de proveedores actuales si no existe o está vacío."""
    if pd is None:
        return
    if not os.path.isfile(ARCHIVO_PROVEEDORES) or os.path.getsize(ARCHIVO_PROVEEDORES) == 0:
        df = pd.DataFrame(_SEMILLA_PROVEEDORES, columns=COLUMNAS_PROVEEDORES).fillna("")
        df.to_csv(ARCHIVO_PROVEEDORES, index=False, encoding="utf-8-sig")


def cargar_proveedores(ruta_csv=None):
    """Carga Proveedores.csv garantizando todas las columnas estándar."""
    ruta = ruta_csv or ARCHIVO_PROVEEDORES
    if pd is None:
        return None
    if ruta == ARCHIVO_PROVEEDORES:
        inicializar_proveedores_si_falta()
    if not os.path.isfile(ruta) or os.path.getsize(ruta) == 0:
        return pd.DataFrame(columns=COLUMNAS_PROVEEDORES)
    try:
        df = pd.read_csv(ruta, encoding="utf-8-sig", dtype=str).fillna("")
    except Exception:
        return pd.DataFrame(columns=COLUMNAS_PROVEEDORES)
    for col in COLUMNAS_PROVEEDORES:
        if col not in df.columns:
            df[col] = ""
    return df[COLUMNAS_PROVEEDORES].copy()


_CACHE_REGLAS_DINAMICAS = {}


def invalidar_cache_proveedores():
    _CACHE_REGLAS_DINAMICAS.clear()


def guardar_proveedores_df(df, motivo="Actualización de Proveedores.csv", ruta_csv=None):
    """Guarda Proveedores.csv ordenado y sincroniza automáticamente con GitHub si aplica."""
    ruta = ruta_csv or ARCHIVO_PROVEEDORES
    out = df.copy()
    for col in COLUMNAS_PROVEEDORES:
        if col not in out.columns:
            out[col] = ""
    out = out[COLUMNAS_PROVEEDORES].fillna("")
    out.to_csv(ruta, index=False, encoding="utf-8-sig")
    invalidar_cache_proveedores()
    if os.path.abspath(ruta) == os.path.abspath(ARCHIVO_PROVEEDORES):
        try:
            from sync_repo import sync_file
            sync_file("Proveedores.csv", motivo)
        except Exception as e_sync:
            print(f"Error sincronizando Proveedores.csv a GitHub: {e_sync}")


def obtener_reglas_dinamicas(ruta_csv=None):
    """Devuelve diccionarios y conjuntos listos para aplicar en Radar, Facturas y Beneficios."""
    ruta = os.path.abspath(ruta_csv or ARCHIVO_PROVEEDORES)
    ahora = time.monotonic()
    cached = _CACHE_REGLAS_DINAMICAS.get(ruta)
    if cached and (ahora - cached["ts"]) < 3.0:
        return cached["reglas"]
    if ruta == os.path.abspath(ARCHIVO_PROVEEDORES):
        inicializar_proveedores_si_falta()
    try:
        st_f = os.stat(ruta)
        sig = (st_f.st_mtime_ns, st_f.st_size)
    except OSError:
        sig = None
    if cached and cached["sig"] == sig:
        cached["ts"] = ahora
        return cached["reglas"]

    df = cargar_proveedores(ruta_csv=ruta)
    reglas = {
        "alias_a_canon": {},
        "_claves_ord": [],
        "cif_a_canon": {},
        "sin_albaran_canons": set(),
        "mercancia_canons": set(),
        "tipo_gasto_map": {},
        "centro_defecto_map": {},
        "tolerancias_map": {},
    }
    if df is None or df.empty:
        _CACHE_REGLAS_DINAMICAS[ruta] = {"sig": sig, "ts": ahora, "reglas": reglas}
        return reglas

    for _, row in df.iterrows():
        prov = str(row.get("Proveedor", "")).strip()
        if not prov:
            continue
        p_norm = _norm_prov_txt(prov)
        if p_norm:
            reglas["alias_a_canon"][p_norm] = prov

        cif = normalizar_cif(row.get("CIF", ""))
        if cif:
            reglas["cif_a_canon"][cif] = prov
            reglas["alias_a_canon"][cif.lower()] = prov

        for al in str(row.get("Alias", "")).split(","):
            al_n = _norm_prov_txt(al)
            if al_n:
                reglas["alias_a_canon"][al_n] = prov

        cat = str(row.get("Categoria", "")).strip()
        if "suministro" in cat.lower() or "fijo" in cat.lower():
            if p_norm:
                reglas["sin_albaran_canons"].add(p_norm)
            subtipo = str(row.get("Subtipo_Gasto", "")).strip()
            if subtipo and subtipo != "-":
                reglas["tipo_gasto_map"][prov] = subtipo
        else:
            if p_norm:
                reglas["mercancia_canons"].add(p_norm)

        centro_def = str(row.get("Centro_Defecto", "")).strip()
        if centro_def and not centro_def.lower().startswith("auto"):
            reglas["centro_defecto_map"][prov] = centro_def

        try:
            tol_v = float(str(row.get("Tolerancia_Euros", "") or "0.05").replace(",", "."))
            if tol_v > 0:
                reglas["tolerancias_map"][prov] = tol_v
        except Exception:
            pass

    reglas["_claves_ord"] = [k for k in sorted(reglas["alias_a_canon"].keys(), key=len, reverse=True) if len(k) >= 4]
    _CACHE_REGLAS_DINAMICAS[ruta] = {"sig": sig, "ts": ahora, "reglas": reglas}
    return reglas


def resolver_proveedor_dinamico(nombre_crudo="", cif_crudo="", texto_doc="", ruta_csv=None):
    """Resuelve el nombre oficial de un proveedor usando CIF, nombre exacto o alias."""
    reglas = obtener_reglas_dinamicas(ruta_csv=ruta_csv)

    if cif_crudo:
        cif_limpio = normalizar_cif(cif_crudo)
        if cif_limpio and cif_limpio in reglas["cif_a_canon"]:
            return reglas["cif_a_canon"][cif_limpio]

    if texto_doc:
        up_txt = re.sub(r"[^A-Za-z0-9]", "", str(texto_doc).upper())
        for cif_k, canon in reglas["cif_a_canon"].items():
            if len(cif_k) >= 7 and cif_k in up_txt:
                return canon

    n = _norm_prov_txt(nombre_crudo)
    if n:
        if n in reglas["alias_a_canon"]:
            return reglas["alias_a_canon"][n]
        for k in reglas["_claves_ord"]:
            if k in n:
                return reglas["alias_a_canon"][k]

    return None


def render_modulo_proveedores():
    """Interfaz Streamlit para gestionar proveedores (alta, edición, CIF, categoría y contacto)."""
    st.title("🏢 Gestión de Proveedores")
    st.caption(
        "Configura tus proveedores de alimentación y gastos fijos. Todo cambio se aplica automáticamente en "
        "**Radar de Albaranes**, **Facturas (🔵 AZUL vs albarán)** y **Beneficios**."
    )

    try:
        from sync_repo import descargar_csvs_maestros
        descargar_csvs_maestros(["Proveedores.csv"], ttl_segundos=20)
    except Exception:
        pass

    df = cargar_proveedores()
    if df is None:
        st.error("Pandas no disponible.")
        return

    n_tot = len(df)
    n_alim = int((df["Categoria"] == "Alimentación / Mercancía").sum())
    n_sum = int((df["Categoria"] == "Suministros / Gasto Fijo").sum())
    n_con_cif = int((df["CIF"].astype(str).str.strip() != "").sum())

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Total Proveedores", n_tot)
    c2.metric("🍔 Alimentación", n_alim)
    c3.metric("💡 Suministros / Fijos", n_sum)
    c4.metric("🪪 Con CIF", n_con_cif)

    st.divider()
    tab_alta, tab_lista = st.tabs(["➕ Nuevo Proveedor", "📋 Lista y Edición"])

    with tab_alta:
        st.subheader("➕ Dar de alta un nuevo proveedor")
        col_cat1, col_cat2, col_cat3 = st.columns(3)
        cat_sel = col_cat1.selectbox("Categoría Principal *", CATEGORIAS_PROVEEDOR, key="prov_new_cat")
        tipo_def_idx = 1 if cat_sel == "Suministros / Gasto Fijo" else 0
        tipo_prov_sel = col_cat2.selectbox("Frecuencia (Puntual / Fijo) *", TIPOS_PROVEEDOR, index=tipo_def_idx, key="prov_new_tipo")
        es_puntual_new = (tipo_prov_sel == "Puntual")
        per_opts_new = ["No aplica (puntual)"] if es_puntual_new else PERIODICIDADES_FIJO
        per_sel_raw = col_cat3.selectbox(
            "Periodicidad (si es Fijo)",
            per_opts_new,
            index=0 if es_puntual_new else 1,
            disabled=es_puntual_new,
            key="prov_new_per",
        )
        per_guardar_new = "-" if es_puntual_new else per_sel_raw

        with st.form("form_nuevo_proveedor", clear_on_submit=True):
            f1, f2 = st.columns([2, 1])
            nom_new = f1.text_input("Nombre oficial del proveedor *", placeholder="Ej: Limpiezas Levante S.L.")
            cif_new = f2.text_input("CIF / NIF", placeholder="Ej: B12345678")

            f3, f4 = st.columns([2, 1])
            alias_new = f3.text_input(
                "Alias / Razón social en factura o albarán (separados por comas)",
                placeholder="Ej: limpiezas levante, comercial levante",
            )
            centro_new = f4.selectbox("Centro por defecto al imputar", CENTROS_DEFECTO, key="prov_new_centro")

            f5, f6, f7 = st.columns(3)
            correo_new = f5.text_input("Correo electrónico", placeholder="pedidos@proveedor.com")
            contacto_new = f6.text_input("Persona de contacto", placeholder="Nombre y apellidos")
            tel_new = f7.text_input("Teléfono de contacto", placeholder="600 000 000")

            with st.expander("⚙️ Opciones avanzadas (tolerancia, clasificación y notas)", expanded=False):
                av1, av2, av3 = st.columns([1, 1.3, 1.7])
                tol_new = av1.number_input("Tolerancia redondeo (€)", min_value=0.0, max_value=2.0, value=0.05, step=0.01)
                es_alim_new = (cat_sel == "Alimentación / Mercancía")
                sub_opts_adv = ["No aplica"] if es_alim_new else [s for s in SUBTIPOS_GASTO if s != "-"]
                sub_adv_sel = av2.selectbox("Clasificación gasto fijo:", sub_opts_adv, disabled=es_alim_new)
                subtipo_guardar_new = "-" if es_alim_new else sub_adv_sel
                notas_new = av3.text_input("Notas internas", placeholder="Ej: Llega a otro correo / sin albarán")

            enviado = st.form_submit_button("💾 Guardar Proveedor y Sincronizar", type="primary", use_container_width=True)
            if enviado:
                nom_clean = nom_new.strip()
                cif_clean = normalizar_cif(cif_new)
                if not nom_clean:
                    st.error("⚠️ El nombre oficial del proveedor es obligatorio.")
                else:
                    n_norm = _norm_prov_txt(nom_clean)
                    existe_nom = any(_norm_prov_txt(x) == n_norm for x in df["Proveedor"].tolist())
                    existe_cif = bool(cif_clean and any(normalizar_cif(x) == cif_clean for x in df["CIF"].tolist()))
                    if existe_nom:
                        st.error(f"🚨 Ya existe un proveedor llamado **{nom_clean}**. Edítalo en la pestaña *Lista y Edición*.")
                    elif existe_cif:
                        st.error(f"🚨 El CIF **{cif_clean}** ya está asignado a otro proveedor en la lista.")
                    else:
                        nueva_fila = {
                            "Proveedor": nom_clean,
                            "CIF": cif_clean,
                            "Alias": alias_new.strip(),
                            "Categoria": cat_sel,
                            "Tipo_Proveedor": tipo_prov_sel,
                            "Periodicidad": per_guardar_new,
                            "Subtipo_Gasto": subtipo_guardar_new,
                            "Centro_Defecto": centro_new,
                            "Tolerancia_Euros": f"{float(tol_new):.2f}",
                            "Correo": correo_new.strip(),
                            "Contacto": contacto_new.strip(),
                            "Telefono": tel_new.strip(),
                            "Notas": notas_new.strip(),
                        }
                        df_upd = pd.concat([df, pd.DataFrame([nueva_fila])], ignore_index=True)
                        guardar_proveedores_df(df_upd, motivo=f"Alta proveedor: {nom_clean}")
                        st.success(f"✅ Proveedor **{nom_clean}** guardado y sincronizado en GitHub.")
                        st.rerun()

    with tab_lista:
        fil1, fil2 = st.columns([1.2, 2])
        filtro_cat = fil1.selectbox("Filtrar por Categoría:", ["Todos"] + CATEGORIAS_PROVEEDOR, key="prov_filtro_cat")
        busqueda = fil2.text_input("🔎 Buscar por nombre, CIF, alias o contacto:", key="prov_busqueda").strip().lower()

        df_view = df.copy()
        if filtro_cat != "Todos":
            df_view = df_view[df_view["Categoria"] == filtro_cat]
        if busqueda:
            mask_b = df_view.apply(lambda r: busqueda in " ".join(str(v).lower() for v in r.values), axis=1)
            df_view = df_view[mask_b]

        st.dataframe(
            df_view[["Proveedor", "CIF", "Categoria", "Tipo_Proveedor", "Periodicidad", "Centro_Defecto", "Contacto", "Telefono", "Correo"]],
            use_container_width=True,
            hide_index=True,
            column_config={"Tipo_Proveedor": st.column_config.TextColumn("Tipo")},
        )

        st.divider()
        st.subheader("✏️ Editar o Eliminar Proveedor")
        lista_provs = sorted(df["Proveedor"].dropna().astype(str).tolist())
        if lista_provs:
            prov_sel = st.selectbox("Selecciona un proveedor para editar:", lista_provs, key="prov_edit_sel")
            idx_row = df[df["Proveedor"] == prov_sel].index[0]
            r_act = df.loc[idx_row]

            cat_act = r_act["Categoria"] if r_act["Categoria"] in CATEGORIAS_PROVEEDOR else CATEGORIAS_PROVEEDOR[0]
            tipo_act = r_act["Tipo_Proveedor"] if r_act["Tipo_Proveedor"] in TIPOS_PROVEEDOR else ("Fijo" if cat_act == "Suministros / Gasto Fijo" else "Puntual")
            per_act = r_act["Periodicidad"] if r_act["Periodicidad"] in PERIODICIDADES_FIJO else "Mensual"

            col_ec1, col_ec2, col_ec3 = st.columns(3)
            ed_cat = col_ec1.selectbox("Categoría:", CATEGORIAS_PROVEEDOR, index=CATEGORIAS_PROVEEDOR.index(cat_act), key=f"ed_cat_{prov_sel}")
            ed_tipo = col_ec2.selectbox("Frecuencia (Puntual / Fijo):", TIPOS_PROVEEDOR, index=TIPOS_PROVEEDOR.index(tipo_act), key=f"ed_tipo_{prov_sel}")
            es_puntual_ed = (ed_tipo == "Puntual")
            per_opts_ed = ["No aplica (puntual)"] if es_puntual_ed else PERIODICIDADES_FIJO
            ed_per_raw = col_ec3.selectbox(
                "Periodicidad:",
                per_opts_ed,
                index=0 if es_puntual_ed else per_opts_ed.index(per_act),
                disabled=es_puntual_ed,
                key=f"ed_per_{prov_sel}",
            )
            ed_per = "-" if es_puntual_ed else ed_per_raw

            with st.form(f"form_edit_{prov_sel}"):
                e1, e2 = st.columns([2, 1])
                ed_nom = e1.text_input("Nombre oficial:", value=str(r_act["Proveedor"]))
                ed_cif = e2.text_input("CIF / NIF:", value=str(r_act["CIF"]))

                e3, e4 = st.columns([2, 1])
                ed_alias = e3.text_input("Alias (separados por comas):", value=str(r_act["Alias"]))
                cdef_val = r_act["Centro_Defecto"] if r_act["Centro_Defecto"] in CENTROS_DEFECTO else CENTROS_DEFECTO[0]
                ed_centro = e4.selectbox("Centro por defecto:", CENTROS_DEFECTO, index=CENTROS_DEFECTO.index(cdef_val))

                e5, e6, e7 = st.columns(3)
                ed_correo = e5.text_input("Correo electrónico:", value=str(r_act["Correo"]))
                ed_contacto = e6.text_input("Persona de contacto:", value=str(r_act["Contacto"]))
                ed_tel = e7.text_input("Teléfono:", value=str(r_act["Telefono"]))

                e8, e9, e10 = st.columns([1, 1.3, 1.7])
                try:
                    tol_def = float(str(r_act["Tolerancia_Euros"] or "0.05").replace(",", "."))
                except Exception:
                    tol_def = 0.05
                ed_tol = e8.number_input("Tolerancia (€):", min_value=0.0, max_value=2.0, value=tol_def, step=0.01)
                es_alim_ed = (ed_cat == "Alimentación / Mercancía")
                sub_opts = ["No aplica"] if es_alim_ed else [s for s in SUBTIPOS_GASTO if s != "-"]
                sub_val = r_act["Subtipo_Gasto"] if r_act["Subtipo_Gasto"] in sub_opts else sub_opts[0]
                ed_sub_raw = e9.selectbox("Clasificación gasto fijo:", sub_opts, index=sub_opts.index(sub_val), disabled=es_alim_ed)
                ed_sub = "-" if es_alim_ed else ed_sub_raw
                ed_notas = e10.text_input("Notas:", value=str(r_act["Notas"]))

                if st.form_submit_button("💾 Guardar Cambios", type="primary", use_container_width=True):
                    nom_f = ed_nom.strip() or prov_sel
                    cif_f = normalizar_cif(ed_cif)
                    otros_df = df[df.index != idx_row]
                    dup_nom = any(_norm_prov_txt(x) == _norm_prov_txt(nom_f) for x in otros_df["Proveedor"].tolist())
                    dup_cif = bool(cif_f and any(normalizar_cif(x) == cif_f for x in otros_df["CIF"].tolist()))
                    if dup_nom:
                        st.error(f"🚨 Ya existe otro proveedor llamado **{nom_f}**.")
                    elif dup_cif:
                        st.error(f"🚨 El CIF **{cif_f}** ya pertenece a otro proveedor.")
                    else:
                        df.loc[idx_row, "Proveedor"] = nom_f
                        df.loc[idx_row, "CIF"] = cif_f
                        df.loc[idx_row, "Alias"] = ed_alias.strip()
                        df.loc[idx_row, "Categoria"] = ed_cat
                        df.loc[idx_row, "Tipo_Proveedor"] = ed_tipo
                        df.loc[idx_row, "Periodicidad"] = ed_per
                        df.loc[idx_row, "Subtipo_Gasto"] = ed_sub
                        df.loc[idx_row, "Centro_Defecto"] = ed_centro
                        df.loc[idx_row, "Tolerancia_Euros"] = f"{float(ed_tol):.2f}"
                        df.loc[idx_row, "Correo"] = ed_correo.strip()
                        df.loc[idx_row, "Contacto"] = ed_contacto.strip()
                        df.loc[idx_row, "Telefono"] = ed_tel.strip()
                        df.loc[idx_row, "Notas"] = ed_notas.strip()
                        guardar_proveedores_df(df, motivo=f"Edición proveedor: {nom_f}")
                        st.success(f"✅ Cambios en **{nom_f}** guardados y sincronizados.")
                        st.rerun()

            with st.expander("🗑️ Zona de borrado", expanded=False):
                chk_del = st.checkbox(f"Confirmar borrado definitivo de '{prov_sel}'", value=False, key=f"chk_del_prov_{prov_sel}")
                if st.button("🗑️ Eliminar Proveedor", disabled=not chk_del, key=f"btn_del_prov_{prov_sel}"):
                    df_del = df[df["Proveedor"] != prov_sel].reset_index(drop=True)
                    guardar_proveedores_df(df_del, motivo=f"Eliminado proveedor: {prov_sel}")
                    st.warning(f"🗑️ Proveedor **{prov_sel}** eliminado.")
                    st.rerun()
