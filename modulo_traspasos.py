# -*- coding: utf-8 -*-
"""
MÓDULO: Traspasos Internos de Mercancía entre Centros y Food Truck
Blitz Burger / Blitz Food S.L.
"""

import os
import csv
import html as _html
import json
import datetime
from datetime import timedelta
try:
    import streamlit as st
except ImportError:
    st = None
try:
    import pandas as pd
except ImportError:
    pd = None

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ARCHIVO_STOCK = os.path.join(BASE_DIR, "Stock_Actual.csv")
ARCHIVO_EQUIVALENCIAS = os.path.join(BASE_DIR, "Equivalencias.csv")
ARCHIVO_HISTORICO_PRECIOS = os.path.join(BASE_DIR, "Historico_Precios.csv")
ARCHIVO_COMPRAS_ALBARANES = os.path.join(BASE_DIR, "Registro_Albaranes_Compras.csv")
ARCHIVO_TRASPASOS = os.path.join(BASE_DIR, "Registro_Traspasos.csv")

CENTROS_OPCIONES = [
    "🚚 Eventos / Food Truck",
    "📍 Blitz Ronda Sur",
    "📍 Blitz Juan de Borbón"
]

def mapear_centro_para_stock(centro_display):
    """Mapea el nombre de centro al usado internamente en Stock_Actual.csv"""
    c_low = str(centro_display).lower()
    if "ronda" in c_low:
        return "Blitz Ronda Sur"
    elif "borbon" in c_low or "borbón" in c_low:
        return "Blitz Juan de Borbón"
    elif "food" in c_low or "evento" in c_low or "truck" in c_low:
        return "Food Truck Grande"
    return centro_display

def mapear_centro_para_consumos(centro_display):
    """Mapea el nombre de centro al usado en Registro_Albaranes_Compras.csv"""
    c_low = str(centro_display).lower()
    if "ronda" in c_low:
        return "Blitz Ronda Sur"
    elif "borbon" in c_low or "borbón" in c_low:
        return "Blitz Juan de Borbón"
    elif "food" in c_low or "evento" in c_low or "truck" in c_low:
        return "Eventos / Food Truck"
    return centro_display

def render_html_seguro(html_str):
    """Renderiza HTML eliminando sangrías para evitar que Markdown lo tome como código."""
    if not html_str or st is None:
        return
    html_limpio = "".join(l.strip() for l in html_str.splitlines() if l.strip())
    if hasattr(st, "html"):
        st.html(html_limpio)
    else:
        st.markdown(html_limpio, unsafe_allow_html=True)

def cargar_catalogo_maestro():
    """
    Carga exclusivamente los productos maestros de inventario real (desde Equivalencias.csv)
    y sus últimos precios registrados (desde Historico_Precios.csv).
    No incluye los formatos empaquetados de pedidos móviles (Catalogo_Pedidos.csv).
    """
    catalogo = {}

    # 1. Base desde Equivalencias.csv (maestro de inventario oficial)
    if os.path.exists(ARCHIVO_EQUIVALENCIAS):
        try:
            with open(ARCHIVO_EQUIVALENCIAS, "r", encoding="utf-8-sig") as f:
                reader = csv.DictReader(f)
                for r in reader:
                    p_nom = r.get("Producto_Maestro_Blitz", "").strip().upper()
                    if p_nom and p_nom not in catalogo:
                        try:
                            pr = float(r.get("Precio_Actual", 0.0) or 0.0)
                        except Exception:
                            pr = 0.0
                        catalogo[p_nom] = {
                            "nombre": p_nom,
                            "proveedor": r.get("Proveedor", "Varios").strip(),
                            "unidad": r.get("Unidad_Inventario", "UNIDADES").strip().upper(),
                            "precio": pr,
                            "ref": r.get("Referencia_Blitz", "").strip()
                        }
        except Exception as e:
            print(f"Error cargando Equivalencias: {e}")

    # 2. Precios más recientes desde Historico_Precios.csv (solo para los productos maestros ya existentes)
    if os.path.exists(ARCHIVO_HISTORICO_PRECIOS):
        try:
            with open(ARCHIVO_HISTORICO_PRECIOS, "r", encoding="utf-8-sig") as f:
                reader = csv.DictReader(f)
                for r in reader:
                    p_nom = r.get("Producto_Maestro", "").strip().upper()
                    if p_nom in catalogo:
                        try:
                            pr = float(r.get("Precio", 0.0) or 0.0)
                            if pr > 0:
                                catalogo[p_nom]["precio"] = pr
                                if r.get("Proveedor"):
                                    catalogo[p_nom]["proveedor"] = r.get("Proveedor").strip()
                        except Exception:
                            pass
        except Exception as e:
            print(f"Error cargando Historico_Precios: {e}")

    return catalogo

def calcular_semana_traspaso(fecha_obj):
    """Calcula la semana operativa para imputar los consumos."""
    try:
        import modulo_consumos
        return modulo_consumos.calcular_ciclo_operativo(fecha_obj)
    except Exception:
        # Fallback si no está disponible modulo_consumos
        offset = (fecha_obj.weekday() - 2) % 7
        miercoles = fecha_obj - timedelta(days=offset)
        sabado = miercoles + timedelta(days=3)
        return {
            "id_semana": f"{sabado.year}-M{sabado.month:02d}-Sem1",
            "etiqueta": f"Semana ({miercoles.strftime('%d/%m')})"
        }

def ejecutar_traspaso(centro_origen, centro_destino, fecha_traspaso, items, notas_generales="", sincronizar_nube=True):
    """
    Ejecuta el traspaso completo respetando el Origen y Destino individual de cada artículo
    (admite traspasos cruzados en ambas direcciones dentro del mismo lote):
    1. Modifica cantidades en Stock_Actual.csv (resta origen, suma destino por artículo).
    2. Modifica compras por ruta y proveedor en Registro_Albaranes_Compras.csv (- origen, + destino).
    3. Registra el traspaso detallado en Registro_Traspasos.csv con la ruta real de cada fila.
    4. Sincroniza en un único commit atómico con GitHub.
    """
    if not items:
        return False, "No hay artículos para traspasar."

    # Normalizar y validar ruta individual de cada artículo (retrocompatible con callers sin 'origen'/'destino')
    items_norm = []
    for item in items:
        it_orig = str(item.get("origen") or centro_origen or "").strip()
        it_dest = str(item.get("destino") or centro_destino or "").strip()
        if not it_orig or not it_dest:
            return False, f"El artículo '{item.get('articulo', '')}' no tiene origen o destino válido."
        if it_orig == it_dest:
            return False, f"El artículo '{item.get('articulo', '')}' tiene el mismo origen y destino ({it_orig})."
        it_copia = dict(item)
        it_copia["origen"] = it_orig
        it_copia["destino"] = it_dest
        items_norm.append(it_copia)

    now = datetime.datetime.now()
    id_traspaso = f"TR-{now.strftime('%y%m%d-%H%M%S')}"
    fecha_str = fecha_traspaso.strftime("%d/%m/%Y")
    hora_str = now.strftime("%H:%M:%S")
    ciclo = calcular_semana_traspaso(fecha_traspaso)
    id_semana = ciclo.get("id_semana", f"{fecha_traspaso.year}-M{fecha_traspaso.month:02d}-Sem1")

    total_traspaso_euros = round(sum(float(item["subtotal"]) for item in items_norm), 2)
    rutas_unicas = list(dict.fromkeys((it["origen"], it["destino"]) for it in items_norm))

    # ==========================================
    # 1. ACTUALIZAR STOCK_ACTUAL.CSV (por ruta de cada artículo)
    # ==========================================
    try:
        filas_stock = []
        indices_stock = {} # (Centro, Producto_Maestro) -> idx en filas_stock
        header_stock = ["Centro", "Producto_Maestro", "Referencia", "Cantidad_Stock", "Unidad_Inventario"]

        if os.path.exists(ARCHIVO_STOCK):
            with open(ARCHIVO_STOCK, "r", encoding="utf-8-sig") as f:
                reader = csv.reader(f)
                for r in reader:
                    if not r: continue
                    if not filas_stock:
                        header_stock = r
                        filas_stock.append(r)
                        continue
                    filas_stock.append(r)
                    k = (r[0].strip().lower(), r[1].strip().upper())
                    indices_stock[k] = len(filas_stock) - 1

        for item in items_norm:
            prod_nom = item["articulo"].strip().upper()
            cant = float(item["cantidad"])
            ud = item["unidad"]
            ref = item.get("ref", "")
            it_orig_stock = mapear_centro_para_stock(item["origen"])
            it_dest_stock = mapear_centro_para_stock(item["destino"])

            # 1.1 Restar a Origen de ESTA fila
            k_orig = (it_orig_stock.strip().lower(), prod_nom)
            if k_orig in indices_stock:
                idx = indices_stock[k_orig]
                try:
                    cant_actual = float(filas_stock[idx][3])
                except Exception:
                    cant_actual = 0.0
                nueva_cant = max(0.0, cant_actual - cant)
                filas_stock[idx][3] = f"{nueva_cant:.1f}"
            else:
                # Si no existía fila en origen, registramos fila en 0
                nueva_fila = [it_orig_stock, prod_nom, ref, "0.0", ud]
                filas_stock.append(nueva_fila)
                indices_stock[k_orig] = len(filas_stock) - 1

            # 1.2 Sumar a Destino de ESTA fila
            k_dest = (it_dest_stock.strip().lower(), prod_nom)
            if k_dest in indices_stock:
                idx = indices_stock[k_dest]
                try:
                    cant_actual = float(filas_stock[idx][3])
                except Exception:
                    cant_actual = 0.0
                nueva_cant = cant_actual + cant
                filas_stock[idx][3] = f"{nueva_cant:.1f}"
            else:
                nueva_fila = [it_dest_stock, prod_nom, ref, f"{cant:.1f}", ud]
                filas_stock.append(nueva_fila)
                indices_stock[k_dest] = len(filas_stock) - 1

        with open(ARCHIVO_STOCK, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.writer(f)
            writer.writerows(filas_stock)

    except Exception as e_stock:
        return False, f"Error actualizando Stock_Actual.csv: {e_stock}"

    # ==========================================
    # 2. ACTUALIZAR REGISTRO_ALBARANES_COMPRAS.CSV (AJUSTE FINANCIERO FOOD COST)
    # ==========================================
    try:
        # Agrupar importes por (origen, destino, proveedor) para respetar traspasos cruzados
        compras_por_ruta_prov = {}
        for item in items_norm:
            pr = item["proveedor"].strip() or "Varios"
            k_rp = (item["origen"], item["destino"], pr)
            compras_por_ruta_prov[k_rp] = round(compras_por_ruta_prov.get(k_rp, 0.0) + float(item["subtotal"]), 2)

        filas_nuevas_compras = []
        multi_ruta = len(rutas_unicas) > 1
        for idx_rp, ((it_orig, it_dest, prov_nom), subtotal_prov) in enumerate(compras_por_ruta_prov.items(), start=1):
            if subtotal_prov <= 0:
                continue
            orig_cons = mapear_centro_para_consumos(it_orig)
            dest_cons = mapear_centro_para_consumos(it_dest)
            suf_ruta = f"-{idx_rp}" if multi_ruta else ""

            # Apunte negativo en centro origen (reduce compras de ese proveedor en la semana)
            id_sal = f"{id_traspaso}{suf_ruta}-SAL"
            nota_sal = f"Traspaso salida hacia {it_dest} (Ref: {id_traspaso})"
            filas_nuevas_compras.append([
                id_sal, fecha_str, prov_nom, orig_cons, f"{-subtotal_prov:.2f}", id_semana, "", "", nota_sal
            ])

            # Apunte positivo en centro destino (suma compras de ese proveedor en la semana)
            id_ent = f"{id_traspaso}{suf_ruta}-ENT"
            nota_ent = f"Traspaso entrada desde {it_orig} (Ref: {id_traspaso})"
            filas_nuevas_compras.append([
                id_ent, fecha_str, prov_nom, dest_cons, f"{subtotal_prov:.2f}", id_semana, "", "", nota_ent
            ])

        if filas_nuevas_compras and os.path.exists(ARCHIVO_COMPRAS_ALBARANES):
            with open(ARCHIVO_COMPRAS_ALBARANES, "a", newline="", encoding="utf-8-sig") as f:
                writer = csv.writer(f)
                for f_compra in filas_nuevas_compras:
                    writer.writerow(f_compra)

    except Exception as e_comp:
        return False, f"Error actualizando Registro_Albaranes_Compras.csv: {e_comp}"

    # ==========================================
    # 3. REGISTRAR HISTORIAL AUDITABLE (REGISTRO_TRASPASOS.CSV)
    # ==========================================
    try:
        file_exists = os.path.exists(ARCHIVO_TRASPASOS) and os.path.getsize(ARCHIVO_TRASPASOS) > 0
        with open(ARCHIVO_TRASPASOS, "a", newline="", encoding="utf-8-sig") as f:
            writer = csv.writer(f)
            if not file_exists:
                writer.writerow([
                    "Id_Traspaso", "Fecha", "Hora", "Origen", "Destino",
                    "Articulo", "Cantidad", "Unidad", "Precio_Unitario",
                    "Total_Euros", "Proveedor", "Semana_Operativa", "Notas"
                ])
            for item in items_norm:
                writer.writerow([
                    id_traspaso, fecha_str, hora_str, item["origen"], item["destino"],
                    item["articulo"], f"{float(item['cantidad']):.2f}", item["unidad"],
                    f"{float(item['precio']):.2f}", f"{float(item['subtotal']):.2f}",
                    item["proveedor"], id_semana, notas_generales
                ])
    except Exception as e_hist:
        print(f"Error escribiendo histórico de traspasos: {e_hist}")

    # ==========================================
    # 4. AVISO POR TELEGRAM
    # ==========================================
    if sincronizar_nube:
        try:
            from sync_repo import enviar_telegram_seguro
            if len(rutas_unicas) == 1:
                r_orig, r_dest = rutas_unicas[0]
                resumen_articulos = ", ".join([f"{it['cantidad']} {it['unidad']} de {it['articulo']}" for it in items_norm[:3]])
                if len(items_norm) > 3:
                    resumen_articulos += f" y {len(items_norm)-3} más..."
                msg_tg = (
                    f"🔄 <b>TRASPASO DE MERCANCÍA REGISTRADO</b>\n\n"
                    f"📤 <b>Origen:</b> {_html.escape(str(r_orig))}\n"
                    f"📥 <b>Destino:</b> {_html.escape(str(r_dest))}\n"
                    f"💰 <b>Importe:</b> {total_traspaso_euros:,.2f} €\n"
                    f"📦 <b>Artículos:</b> {_html.escape(resumen_articulos)}\n"
                    f"📅 <b>Fecha:</b> {_html.escape(str(fecha_str))} ({_html.escape(str(ciclo.get('etiqueta', '')))})"
                )
            else:
                lineas_mov = [
                    f"• {_html.escape(it['origen'])} ➔ {_html.escape(it['destino'])}: "
                    f"{it['cantidad']} {it['unidad']} {_html.escape(it['articulo'])} ({float(it['subtotal']):.2f} €)"
                    for it in items_norm[:6]
                ]
                if len(items_norm) > 6:
                    lineas_mov.append(f"• ... y {len(items_norm)-6} línea(s) más")
                neto_c = {}
                for it in items_norm:
                    c_o = mapear_centro_para_consumos(it["origen"])
                    c_d = mapear_centro_para_consumos(it["destino"])
                    neto_c[c_o] = round(neto_c.get(c_o, 0.0) - float(it["subtotal"]), 2)
                    neto_c[c_d] = round(neto_c.get(c_d, 0.0) + float(it["subtotal"]), 2)
                lineas_neto = [f"• {_html.escape(c)}: {val:+.2f} €" for c, val in neto_c.items()]
                msg_tg = (
                    f"🔄 <b>TRASPASO CRUZADO REGISTRADO ({len(rutas_unicas)} rutas)</b>\n\n"
                    + "\n".join(lineas_mov)
                    + "\n\n📊 <b>Balance neto compras:</b>\n"
                    + "\n".join(lineas_neto)
                    + f"\n📅 <b>Fecha:</b> {_html.escape(str(fecha_str))} ({_html.escape(str(ciclo.get('etiqueta', '')))})"
                )
            enviar_telegram_seguro(msg_tg, parse_mode="HTML")
        except Exception:
            pass

    # ==========================================
    # 5. SINCRONIZACIÓN ATÓMICA CON GITHUB
    # ==========================================
    if not sincronizar_nube:
        return True, f"✅ Traspaso {id_traspaso} ({total_traspaso_euros:,.2f} €) ejecutado en local (sin sync)."

    ok_sync = False
    err_sync = ""
    try:
        from sync_repo import sync_files_batch
        ok_sync = bool(sync_files_batch(
            ["Stock_Actual.csv", "Registro_Albaranes_Compras.csv", "Registro_Traspasos.csv"],
            commit_msg=f"Traspaso {id_traspaso} ({len(rutas_unicas)} ruta(s), {total_traspaso_euros:.2f} EUR)",
        ))
    except Exception as e_sync:
        err_sync = str(e_sync)

    if not ok_sync:
        det = f": {err_sync}" if err_sync else " (Stock_Actual.csv, Registro_Albaranes_Compras.csv, Registro_Traspasos.csv)"
        return True, f"✅ Traspaso {id_traspaso} ({total_traspaso_euros:,.2f} €) guardado localmente, pero falló la subida a GitHub{det}"
    return True, f"✅ ¡Traspaso {id_traspaso} ({len(rutas_unicas)} ruta(s), volumen {total_traspaso_euros:,.2f} €) registrado y sincronizado con éxito!"


# ==========================================
# INTERFAZ GRÁFICA PRINCIPAL STREAMLIT
# ==========================================
def render_modulo_traspasos():
    """Renderiza la pantalla completa de Traspasos entre Centros."""
    try:
        from sync_repo import descargar_csvs_maestros
        descargar_csvs_maestros(
            ["Stock_Actual.csv", "Registro_Albaranes_Compras.csv", "Registro_Traspasos.csv"],
            ttl_segundos=10,
        )
    except Exception:
        pass

    # Encabezado visual estilo Blitz
    header_html = """
    <div style="background: linear-gradient(135deg, #0f172a 0%, #1e293b 100%); padding: 22px 26px; border-radius: 14px; margin-bottom: 22px; border: 1px solid #334155; box-shadow: 0 4px 16px rgba(0,0,0,0.25);">
        <div style="display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 12px;">
            <div>
                <h1 style="color: #f8fafc; font-size: 1.85rem; font-weight: 800; margin: 0; letter-spacing: -0.5px; display: flex; align-items: center; gap: 10px;">
                    🔄 Traspasos de Mercancía entre Centros y Food Truck
                </h1>
                <p style="color: #94a3b8; font-size: 0.95rem; margin: 6px 0 0 0;">
                    Reubicación de género sobrante de eventos e intercambio de stock entre locales con <strong>ajuste automático de costes, inventario y proveedores</strong>.
                </p>
            </div>
            <div style="background: rgba(30, 41, 59, 0.8); border: 1px solid #475569; padding: 6px 14px; border-radius: 20px;">
                <span style="color: #38bdf8; font-size: 0.85rem; font-weight: 700;">⚡ Ajuste Inmediato de Stock y Food Cost</span>
            </div>
        </div>
    </div>
    """
    render_html_seguro(header_html)

    # Estado de sesión para los artículos en el "carrito" de traspaso actual
    if "traspaso_items" not in st.session_state:
        st.session_state.traspaso_items = []

    # Cargar catálogo maestro de artículos y precios
    catalogo = cargar_catalogo_maestro()
    nombres_articulos = sorted(list(catalogo.keys()))

    # ==========================================
    # 1. SELECTORES DE ORIGEN, DESTINO Y FECHA
    # ==========================================
    st.markdown("### 📍 1. Datos del Traspaso (De ➔ Hacia)")
    
    col_c1, col_c2, col_c3 = st.columns([1.5, 1.5, 1.2])
    with col_c1:
        centro_de = st.selectbox(
            "📤 Centro Origen (\"DE\"): ",
            CENTROS_OPCIONES,
            index=0,
            key="sel_traspaso_de"
        )
    with col_c2:
        # Preseleccionar por defecto un centro distinto para que sea cómodo
        idx_def_hacia = 1 if centro_de == CENTROS_OPCIONES[0] else 0
        centro_hacia = st.selectbox(
            "📥 Centro Destino (\"HACIA\"): ",
            CENTROS_OPCIONES,
            index=idx_def_hacia,
            key="sel_traspaso_hacia"
        )
    with col_c3:
        fecha_traspaso = st.date_input(
            "📅 Fecha del traspaso:",
            value=datetime.date.today(),
            format="DD/MM/YYYY",
            key="input_fecha_traspaso"
        )

    if centro_de == centro_hacia:
        st.warning("⚠️ El centro de origen y destino deben ser diferentes.")

    st.markdown("<div style='margin-bottom: 12px;'></div>", unsafe_allow_html=True)

    # ==========================================
    # 2. FORMULARIO PARA AÑADIR ARTÍCULOS
    # ==========================================
    st.markdown("### 📦 2. Añadir Artículos al Traspaso")

    # Guardar catálogo en session_state para sincronizar widgets
    st.session_state["_cat_traspasos"] = catalogo

    def _sync_producto_callback():
        sel = st.session_state.get("sel_art_traspaso")
        cat = st.session_state.get("_cat_traspasos", {})
        if sel and sel in cat:
            item_info = cat[sel]
            st.session_state["num_precio_traspaso"] = float(item_info.get("precio", 0.0))
            st.session_state["txt_prov_traspaso"] = str(item_info.get("proveedor", "Varios"))
            st.session_state["num_cant_traspaso"] = 1.0

    # Inicialización la primera vez que se carga la pantalla
    if "sel_art_traspaso" not in st.session_state and nombres_articulos:
        first_p = nombres_articulos[0]
        first_d = catalogo.get(first_p, {})
        st.session_state["num_precio_traspaso"] = float(first_d.get("precio", 0.0))
        st.session_state["txt_prov_traspaso"] = str(first_d.get("proveedor", "Varios"))
        st.session_state["num_cant_traspaso"] = 1.0

    col_a1, col_a2, col_a3, col_a4, col_a5 = st.columns([2.5, 1, 1.1, 1.4, 1.2])

    with col_a1:
        art_sel = st.selectbox(
            "Selecciona Producto:",
            nombres_articulos,
            key="sel_art_traspaso",
            on_change=_sync_producto_callback
        )
        info_prod = catalogo.get(art_sel, {
            "nombre": art_sel, "proveedor": "Varios", "unidad": "KG", "precio": 0.0, "ref": ""
        })

    with col_a2:
        cant_input = st.number_input(
            f"Cantidad ({info_prod['unidad']}):",
            min_value=0.1,
            step=1.0,
            key="num_cant_traspaso"
        )

    with col_a3:
        precio_input = st.number_input(
            "Precio/Ud (€):",
            min_value=0.0,
            step=0.10,
            format="%.2f",
            key="num_precio_traspaso"
        )

    with col_a4:
        prov_input = st.text_input(
            "Proveedor:",
            key="txt_prov_traspaso"
        )

    with col_a5:
        st.markdown("<div style='margin-top: 28px;'></div>", unsafe_allow_html=True)
        if st.button("➕ Añadir Fila", type="secondary", use_container_width=True, disabled=(centro_de == centro_hacia), key="btn_add_item_traspaso"):
            subtot = round(cant_input * precio_input, 2)
            st.session_state.traspaso_items.append({
                "origen": centro_de,
                "destino": centro_hacia,
                "articulo": art_sel,
                "cantidad": cant_input,
                "unidad": info_prod["unidad"],
                "precio": precio_input,
                "subtotal": subtot,
                "proveedor": prov_input.strip() or "Varios",
                "ref": info_prod.get("ref", "")
            })
            st.rerun()

    st.caption(f"La próxima fila se añadirá con ruta: **{centro_de}** ➔ **{centro_hacia}** (puedes añadir líneas en ambas direcciones antes de confirmar).")
    st.markdown("<div style='margin-bottom: 14px;'></div>", unsafe_allow_html=True)

    # ==========================================
    # 3. TABLA DEL TRASPASO EN CURSO Y RESUMEN ECONÓMICO
    # ==========================================
    if st.session_state.traspaso_items:
        st.markdown("### 📋 Artículos en el Traspaso Actual")

        # Detectar si alguna fila antigua en sesión no tenía origen/destino propio
        hay_sin_ruta = any(not it.get("origen") or not it.get("destino") for it in st.session_state.traspaso_items)
        if hay_sin_ruta:
            st.warning(
                "⚠️ Hay filas añadidas antes de esta actualización sin ruta individual fijada. "
                "Pulsa **🧹 Vaciar Todo el Traspaso** y vuelve a añadirlas para asignar el origen/destino exacto de cada una."
            )

        items_vista = []
        for it in st.session_state.traspaso_items:
            it_o = it.get("origen") or centro_de
            it_d = it.get("destino") or centro_hacia
            items_vista.append((it, it_o, it_d))

        total_euros = sum(float(it["subtotal"]) for it, _, _ in items_vista)

        # Agrupación por proveedor, ruta y balance neto por centro
        prov_totales = {}
        rutas_totales = {}
        movs_centro = {}
        for it, it_o, it_d in items_vista:
            sub_v = float(it["subtotal"])
            pr = it["proveedor"]
            prov_totales[pr] = round(prov_totales.get(pr, 0.0) + sub_v, 2)
            r_key = (it_o, it_d)
            r_info = rutas_totales.setdefault(r_key, {"total": 0.0, "count": 0})
            r_info["total"] = round(r_info["total"] + sub_v, 2)
            r_info["count"] += 1

            c_o_nom = mapear_centro_para_consumos(it_o)
            c_d_nom = mapear_centro_para_consumos(it_d)
            m_o = movs_centro.setdefault(c_o_nom, {"salidas": 0.0, "entradas": 0.0, "display": it_o})
            m_o["salidas"] = round(m_o["salidas"] + sub_v, 2)
            m_d = movs_centro.setdefault(c_d_nom, {"salidas": 0.0, "entradas": 0.0, "display": it_d})
            m_d["entradas"] = round(m_d["entradas"] + sub_v, 2)

        filas_html = ""
        for idx, (it, it_o, it_d) in enumerate(items_vista):
            orig_lbl = _html.escape(mapear_centro_para_consumos(it_o))
            dest_lbl = _html.escape(mapear_centro_para_consumos(it_d))
            filas_html += f"""
            <tr style="border-bottom: 1px solid #334155;">
                <td style="padding: 10px 12px; font-weight: 700; color: #f8fafc;">{idx+1}</td>
                <td style="padding: 10px 12px; font-weight: 700; color: #38bdf8;">{_html.escape(str(it['articulo']))}</td>
                <td style="padding: 10px 12px; color: #cbd5e1; font-size: 0.83rem;">{orig_lbl} ➔ {dest_lbl}</td>
                <td style="padding: 10px 12px; color: #94a3b8;">{_html.escape(str(it['proveedor']))}</td>
                <td style="padding: 10px 12px; text-align: right; color: #f8fafc; font-weight: 700;">{it['cantidad']:.1f} {_html.escape(str(it['unidad']))}</td>
                <td style="padding: 10px 12px; text-align: right; color: #94a3b8;">{it['precio']:.2f} €</td>
                <td style="padding: 10px 12px; text-align: right; font-weight: 800; color: #fb923c;">{it['subtotal']:.2f} €</td>
            </tr>
            """

        tabla_html = f"""
        <div style="overflow-x: auto; background: #1e293b; border-radius: 12px; border: 1px solid #334155; margin-bottom: 16px;">
            <table style="width: 100%; border-collapse: collapse; font-family: 'Inter', sans-serif; font-size: 0.9rem;">
                <thead>
                    <tr style="background: #0f172a; border-bottom: 2px solid #475569; color: #94a3b8; text-transform: uppercase; font-size: 0.75rem;">
                        <th style="padding: 10px 12px; text-align: left;">#</th>
                        <th style="padding: 10px 12px; text-align: left;">Artículo</th>
                        <th style="padding: 10px 12px; text-align: left;">Ruta (De ➔ Hacia)</th>
                        <th style="padding: 10px 12px; text-align: left;">Proveedor</th>
                        <th style="padding: 10px 12px; text-align: right;">Cantidad</th>
                        <th style="padding: 10px 12px; text-align: right;">Precio/Ud</th>
                        <th style="padding: 10px 12px; text-align: right; color: #fb923c;">Subtotal</th>
                    </tr>
                </thead>
                <tbody>
                    {filas_html}
                    <tr style="background: #0f172a; border-top: 2px solid #38bdf8; font-weight: 800;">
                        <td colspan="6" style="padding: 12px; color: #f8fafc; text-align: right;">VOLUMEN TOTAL MOVIDO:</td>
                        <td style="padding: 12px; text-align: right; color: #38bdf8; font-size: 1.15rem;">{total_euros:,.2f} €</td>
                    </tr>
                </tbody>
            </table>
        </div>
        """
        render_html_seguro(tabla_html)

        # Botones para borrar una fila concreta, la última o vaciar
        col_btn_del1, col_btn_del2, col_btn_del3 = st.columns([1.4, 1.5, 2.5])
        with col_btn_del1:
            if st.button("🗑️ Quitar Último Artículo", use_container_width=True, key="btn_del_last"):
                st.session_state.traspaso_items.pop()
                st.rerun()
        with col_btn_del2:
            if st.button("🧹 Vaciar Todo el Traspaso", use_container_width=True, key="btn_clear_all"):
                st.session_state.traspaso_items = []
                st.rerun()
        with col_btn_del3:
            if len(st.session_state.traspaso_items) > 1:
                c_rm_s, c_rm_b = st.columns([2, 1])
                opciones_rm = list(range(len(st.session_state.traspaso_items)))
                idx_rm = c_rm_s.selectbox(
                    "Eliminar fila concreta:",
                    options=opciones_rm,
                    format_func=lambda i: f"#{i+1} · {st.session_state.traspaso_items[i]['articulo']}",
                    label_visibility="collapsed",
                    key="sel_rm_fila_traspaso",
                )
                if c_rm_b.button("Quitar fila", key="btn_rm_fila_traspaso", use_container_width=True):
                    st.session_state.traspaso_items.pop(idx_rm)
                    st.rerun()

        # Resumen del impacto financiero (exacto por ruta y balance neto por centro)
        desglose_prov_txt = ", ".join([f"<strong>{_html.escape(str(pr))}</strong> ({val:,.2f} €)" for pr, val in prov_totales.items()])
        ciclo_est = calcular_semana_traspaso(fecha_traspaso)
        if len(rutas_totales) == 1:
            (u_orig, u_dest), u_info = next(iter(rutas_totales.items()))
            bloque_rutas_html = f"""
                <div style="color: #ef4444; font-size: 0.9rem; margin-top: 6px;">
                    📉 <strong>Restará {u_info['total']:,.2f} €</strong> de compras e inventario a: <strong>{_html.escape(str(u_orig))}</strong>
                </div>
                <div style="color: #10b981; font-size: 0.9rem; margin-top: 4px;">
                    📈 <strong>Sumará {u_info['total']:,.2f} €</strong> de compras e inventario a: <strong>{_html.escape(str(u_dest))}</strong>
                </div>
            """
            subtitulo_der = f"{len(st.session_state.traspaso_items)} artículos en total"
        else:
            lineas_r_html = "".join(
                f"<div style='color:#cbd5e1;font-size:0.86rem;margin-top:3px;'>• <strong>{_html.escape(mapear_centro_para_consumos(ro))}</strong> ➔ <strong>{_html.escape(mapear_centro_para_consumos(rd))}</strong>: {info_r['total']:,.2f} € ({info_r['count']} art.)</div>"
                for (ro, rd), info_r in rutas_totales.items()
            )
            lineas_n_html = ""
            for c_nom, vals_c in movs_centro.items():
                neto_val = round(vals_c["entradas"] - vals_c["salidas"], 2)
                color_n = "#10b981" if neto_val > 0 else ("#ef4444" if neto_val < 0 else "#94a3b8")
                ico_n = "📈" if neto_val > 0 else ("📉" if neto_val < 0 else "⚖️")
                lineas_n_html += (
                    f"<div style='color:{color_n};font-size:0.9rem;margin-top:4px;'>"
                    f"{ico_n} <strong>{_html.escape(c_nom)}:</strong> "
                    f"-{vals_c['salidas']:,.2f} € (salida) / +{vals_c['entradas']:,.2f} € (entrada) ➔ "
                    f"<strong>Neto {neto_val:+,.2f} €</strong></div>"
                )
            bloque_rutas_html = (
                f"<div style='color:#38bdf8;font-size:0.82rem;font-weight:700;margin-top:8px;'>Movimientos por ruta:</div>"
                f"{lineas_r_html}"
                f"<div style='color:#38bdf8;font-size:0.82rem;font-weight:700;margin-top:8px;'>Balance neto por centro:</div>"
                f"{lineas_n_html}"
            )
            subtitulo_der = f"{len(st.session_state.traspaso_items)} artículos · {len(rutas_totales)} rutas"

        impacto_html = f"""
        <div style="background: #1e293b; border-left: 5px solid #10b981; border-radius: 12px; padding: 18px 22px; margin: 20px 0; border: 1px solid #334155;">
            <div style="display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 10px;">
                <div>
                    <h3 style="color: #f8fafc; margin: 0; font-size: 1.25rem;">💰 Impacto Financiero del Traspaso</h3>
                    <div style="color: #94a3b8; font-size: 0.88rem; margin-top: 6px;">
                        Semana de imputación: <strong style="color:#f8fafc;">{_html.escape(str(ciclo_est.get('etiqueta', '')))}</strong>
                    </div>
                    {bloque_rutas_html}
                    <div style="color: #94a3b8; font-size: 0.82rem; margin-top: 8px;">
                        🏢 Proveedores ajustados: {desglose_prov_txt}
                    </div>
                </div>
                <div style="text-align: right;">
                    <div style="font-size: 2.1rem; font-weight: 900; color: #38bdf8;">{total_euros:,.2f} €</div>
                    <div style="color: #94a3b8; font-size: 0.8rem;">{subtitulo_der}</div>
                </div>
            </div>
        </div>
        """
        render_html_seguro(impacto_html)

        notas_traspaso = st.text_input(
            "Notas u observaciones del traspaso (opcional):",
            placeholder="Ej. Sobrante hamburguesas y pan del evento de fin de semana...",
            key="txt_notas_traspaso"
        )

        # Botón maestro de confirmación (valida la ruta de cada artículo individualmente)
        puede_ejecutar = (not hay_sin_ruta) and all(o != d for _, o, d in items_vista) and total_euros > 0
        if st.button("💾 CONFIRMAR Y EJECUTAR TRASPASO", type="primary", use_container_width=True, disabled=not puede_ejecutar, key="btn_confirmar_traspaso"):
            with st.spinner("Procesando traspaso, actualizando stock y ajustando consumos..."):
                exito, mensaje = ejecutar_traspaso(
                    centro_origen=centro_de,
                    centro_destino=centro_hacia,
                    fecha_traspaso=fecha_traspaso,
                    items=st.session_state.traspaso_items,
                    notas_generales=notas_traspaso
                )
                if exito:
                    st.success(mensaje)
                    st.session_state.traspaso_items = []
                    import time; time.sleep(1.2)
                    st.rerun()
                else:
                    st.error(mensaje)
    else:
        st.info("ℹ️ Selecciona un artículo, indica la cantidad y pulsa **➕ Añadir Fila** para empezar a registrar el traspaso.")

    st.markdown("<div style='margin-top: 24px;'></div>", unsafe_allow_html=True)

    # ==========================================
    # 4. HISTORIAL DE TRASPASOS REALIZADOS
    # ==========================================
    with st.expander("📋 Histórico de Traspasos Realizados", expanded=False):
        if os.path.exists(ARCHIVO_TRASPASOS) and os.path.getsize(ARCHIVO_TRASPASOS) > 0:
            try:
                if pd is not None:
                    df_hist = pd.read_csv(ARCHIVO_TRASPASOS, encoding="utf-8-sig")
                    if not df_hist.empty:
                        st.markdown(f"Mostrando los últimos **{len(df_hist)}** registros de traspasos:")
                        df_show = df_hist.iloc[::-1].copy()
                        st.dataframe(df_show, use_container_width=True, hide_index=True)
                    else:
                        st.info("Aún no se han registrado traspasos.")
                else:
                    with open(ARCHIVO_TRASPASOS, "r", encoding="utf-8-sig") as f:
                        rows = list(csv.DictReader(f))
                        if rows:
                            st.write(rows[::-1])
                        else:
                            st.info("Aún no se han registrado traspasos.")
            except Exception as e_df:
                st.error(f"Error cargando histórico: {e_df}")
        else:
            st.info("Aún no se ha realizado ningún traspaso de mercancía entre centros.")
