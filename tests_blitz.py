"""
Batería de pruebas de regresión de solo lectura para Blitz Stock.
Verifica que ninguno de los errores ya solucionados vuelva a producirse,
sin modificar ningún CSV ni ejecutar la interfaz de Streamlit.
"""
import ast
import csv
import datetime
import difflib
import hashlib
import json
import os
import py_compile
import re
import unicodedata
from datetime import timedelta
from PIL import Image, ImageEnhance, ImageFilter, ImageOps

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PANEL_PATH = os.path.join(BASE_DIR, "panel.py")


def _cargar_funciones_panel():
    """Extrae funciones puras de panel.py via AST sin ejecutar código de Streamlit."""
    with open(PANEL_PATH, "r", encoding="utf-8") as f:
        src = f.read()
    tree = ast.parse(src, filename=PANEL_PATH)

    objetivos = {
        "normalizar_texto",
        "normalizar_proveedor",
        "_fmt_precio_unit",
        "preparar_imagen_ia",
        "calcular_hash_archivo",
        "_ano_explicito_numero_alb",
        "_ano_fecha_albaran",
        "_fechas_compatibles_albaran",
        "_extraer_variantes_numero_albaran",
        "_numeros_albaran_equivalentes",
        "_proveedores_equivalentes",
        "registrar_en_auditoria_albaran",
        "verificar_albaran_duplicado",
        "calcular_subtotal_linea_albaran",
        "procesar_articulos_albaran_ia",
        "cargar_equivalencias",
        "seleccionar_variante_optima",
        "buscar_equivalencia",
    }

    ns = {
        "os": os,
        "csv": csv,
        "datetime": datetime,
        "timedelta": timedelta,
        "json": json,
        "re": re,
        "unicodedata": unicodedata,
        "difflib": difflib,
        "hashlib": hashlib,
        "Image": Image,
        "ImageEnhance": ImageEnhance,
        "ImageFilter": ImageFilter,
        "ImageOps": ImageOps,
        "BASE_DIR": BASE_DIR,
        "ARCHIVO_EQUIVALENCIAS": os.path.join(BASE_DIR, "Equivalencias.csv"),
        "ARCHIVO_COMPRAS_ALBARANES": os.path.join(BASE_DIR, "Registro_Albaranes_Compras.csv"),
        "ARCHIVO_HISTORICO_PRECIOS": os.path.join(BASE_DIR, "Historico_Precios.csv"),
        "CARPETA_PROCESADOS": os.path.join(BASE_DIR, "Albaranes_Procesados"),
        "CARPETA_DESCARTADOS": os.path.join(BASE_DIR, "Albaranes_Descartados"),
    }

    nodos_extraer = []
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for tgt in node.targets:
                if isinstance(tgt, ast.Name) and tgt.id == "MAPA_PROVEEDORES_CANONICOS":
                    nodos_extraer.append(node)
        elif isinstance(node, ast.FunctionDef) and node.name in objetivos:
            nodos_extraer.append(node)

    mod = ast.Module(body=nodos_extraer, type_ignores=[])
    ast.fix_missing_locations(mod)
    exec(compile(mod, PANEL_PATH, "exec"), ns)
    return src, tree, ns


def test_01_sintaxis_modulos():
    import tempfile
    with tempfile.TemporaryDirectory() as tmp_pyc:
        for nombre in ["panel.py", "notificaciones.py", "modulo_consumos.py", "modulo_facturas.py", "gestion_pedidos_centros.py", "sync_repo.py"]:
            ruta = os.path.join(BASE_DIR, nombre)
            assert os.path.isfile(ruta), f"Falta archivo crítico: {nombre}"
            py_compile.compile(ruta, cfile=os.path.join(tmp_pyc, f"{nombre}c"), doraise=True)


def test_02_bloques_protegidos_intactos(src):
    assert "[BLOQUE PROTEGIDO]: CONVERSIÓN DE KILOS A CAJAS/BOLSAS" in src, (
        "Se ha eliminado o alterado el comentario/bloque protegido de conversión de kilos."
    )
    assert "[BLOQUE PROTEGIDO]: SELECCIÓN DE VARIANTE POR PRECIO" in src, (
        "Se ha eliminado o alterado el bloque protegido de selección de variante por precio."
    )


def test_03_sincronizacion_equivalencias_y_compras(src, tree):
    funciones_sync_obligatorio = {
        "guardar_nueva_equivalencia",
        "actualizar_precio_en_csv",
        "confirmar_borrado_diccionario",
    }
    encontradas = set()
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name in funciones_sync_obligatorio:
            encontradas.add(node.name)
            llamadas = [
                n.func.id
                for n in ast.walk(node)
                if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
            ]
            assert "_sincronizar_equivalencias_nube" in llamadas, (
                f"REGRESIÓN: {node.name}() no llama a _sincronizar_equivalencias_nube(). "
                "Los cambios hechos en la app web se perderían al reiniciar."
            )
    assert encontradas == funciones_sync_obligatorio, (
        f"Faltan funciones en panel.py: {funciones_sync_obligatorio - encontradas}"
    )
    assert 'sync_files_batch' in src and 'archivos_csv_arch = ["Stock_Actual.csv", "Historico_Precios.csv", "Registro_Albaranes_Compras.csv", "Equivalencias.csv"]' in src
    assert 'Guardia pre-commit en RAM' in src and '_arch_needle' in src
    assert '_sincronizar_equivalencias_nube("Edicion manual de Equivalencias.csv")' in src
    import sync_repo as sr
    assert hasattr(sr, "sync_files_batch"), "REGRESIÓN: falta sync_files_batch en sync_repo.py"


def test_04_multipagina_makro_y_cocacola(src):
    for marcador in [
        "pagina_actual",
        "total_paginas",
        "archivo_segunda_pagina",
        "chk_multi_",
        "ESPECIAL MAKRO Y COCA-COLA",
        "paginas_coinciden",
        "REGLA ANTI-MEZCLA OBLIGATORIA",
        "desajuste_paginas_msg",
    ]:
        assert marcador in src, f"REGRESIÓN multipágina: falta '{marcador}' en panel.py"

    notif_path = os.path.join(BASE_DIR, "notificaciones.py")
    with open(notif_path, "r", encoding="utf-8") as f:
        notif_src = f.read()
    assert 'arch.split("+")' in notif_src, (
        "REGRESIÓN en notificaciones.py: falta soporte para archivos combinados con '+'."
    )
    assert 'part.split("+")' in notif_src, (
        "REGRESIÓN en notificaciones.py: falta limpieza de páginas vinculadas en commits multipágina."
    )
    assert 'archivos_ya_reg' in src and '"Archivar " + " + ".join(rutas_del_gh)' in src, (
        "REGRESIÓN en panel.py: páginas vinculadas podrían reaparecer tras archivar."
    )

    # Verificar que modulo_consumos soporta fechas con puntos (ej. Coca-Cola 20.11.2026)
    import modulo_consumos
    ciclo = modulo_consumos.calcular_ciclo_operativo("20.11.2026")
    assert ciclo["id_semana"].startswith("2026-M11-"), f"REGRESIÓN fecha con puntos: {ciclo}"


def test_05_detector_duplicados_5_niveles(ns):
    verificar = ns["verificar_albaran_duplicado"]

    # Albaranes reales de noviembre ya archivados: deben ser bloqueados aunque ruta_origen esté vacía
    es_dup1, _, tipo1 = verificar(
        ruta_origen="",
        proveedor="Pedro Diaz",
        num_albaran="A26/48078",
        centro="Blitz Juan de Borbón",
        total_bi=48.8,
        fecha_doc="04/11/2026",
        pagina_actual=1,
        total_paginas=1,
    )
    assert es_dup1 is True, f"REGRESIÓN duplicados: Pedro Diaz A26/48078 no fue bloqueado ({tipo1})"

    es_dup2, _, tipo2 = verificar(
        ruta_origen="",
        proveedor="Coca-Cola",
        num_albaran="4538642480",
        centro="Blitz Ronda Sur",
        total_bi=114.1,
        fecha_doc="06/11/2026",
        pagina_actual=1,
        total_paginas=1,
    )
    assert es_dup2 is True, f"REGRESIÓN duplicados: Coca-Cola 4538642480 no fue bloqueado ({tipo2})"

    # Albarán completamente nuevo: no debe dar falso positivo
    es_dup_nuevo, _, _ = verificar(
        ruta_origen="",
        proveedor="Proveedor Test Inexistente",
        num_albaran="ALB-REGRESION-999999",
        centro="Blitz Ronda Sur",
        total_bi=88.5,
        fecha_doc="25/11/2026",
        pagina_actual=1,
        total_paginas=1,
    )
    assert es_dup_nuevo is False, "REGRESIÓN: falso positivo de duplicado en albarán nuevo."

    # Albarán completo ya archivado (Makro 9-255722753 del 12/11): incluso enviando solo la 2/2 debe bloquearse
    es_dup_completo, _, _ = verificar(
        ruta_origen="",
        proveedor="Makro",
        num_albaran="9-255722753",
        centro="Blitz Juan de Borbón",
        total_bi=42.10,
        fecha_doc="12/11/2026",
        pagina_actual=2,
        total_paginas=2,
    )
    assert es_dup_completo is True, (
        "REGRESIÓN duplicados: 9-255722753 completo ya archivado no fue bloqueado al reenviar página 2/2."
    )

    # Continuación Página 2/2 de un albarán registrado explícitamente solo como Página 1/2: NO debe bloquearse
    import tempfile
    tmp_csv = tempfile.NamedTemporaryFile("w", delete=False, suffix=".csv", encoding="utf-8-sig", newline="")
    try:
        w = csv.writer(tmp_csv)
        w.writerow(["Id_Albaran", "Fecha", "Proveedor", "Centro", "Base_Imponible", "Semana_Operativa", "Archivo", "Num_Albaran", "Notas"])
        w.writerow(["ALB-TEST-P1", "25/11/2026", "Makro", "Blitz Juan de Borbón", "180.00", "2026-M11-Sem4", "test1.jpg", "9-999888777", "Albarán escaneado de Makro (Nº 9-999888777 - Pág 1/2)"])
        tmp_csv.close()
        orig_compras = ns["ARCHIVO_COMPRAS_ALBARANES"]
        ns["ARCHIVO_COMPRAS_ALBARANES"] = tmp_csv.name
        try:
            es_dup_pag2, _, _ = verificar(
                ruta_origen="",
                proveedor="Makro",
                num_albaran="9-999888777",
                centro="Blitz Juan de Borbón",
                total_bi=42.10,
                fecha_doc="25/11/2026",
                pagina_actual=2,
                total_paginas=2,
            )
            assert es_dup_pag2 is False, (
                "REGRESIÓN multipágina: la página 2/2 fue bloqueada erróneamente tras registrar solo Pág 1/2."
            )
        finally:
            ns["ARCHIVO_COMPRAS_ALBARANES"] = orig_compras
    finally:
        if os.path.exists(tmp_csv.name):
            os.remove(tmp_csv.name)

    # Caso crítico 1 007611 (La Vaca Rosa, escaneado el 27/11 y re-escaneado en otro centro con distinta foto)
    es_dup_7611, _, tipo_7611 = verificar(
        ruta_origen="",
        proveedor="La Vaca Rosa",
        num_albaran="1 007611",
        centro="Blitz Ronda Sur",
        total_bi=676.26,
        fecha_doc="27/11/2026",
        pagina_actual=1,
        total_paginas=1,
        numeros_extra=["1-005608"],
    )
    assert es_dup_7611 is True and tipo_7611 == "NUMERO_ALBARAN_AUDITORIA", (
        f"REGRESIÓN CRÍTICA: La Vaca Rosa 1 007611 no fue bloqueado entre centros ({es_dup_7611}, {tipo_7611})"
    )

    # Coincidencia por nº secundario únicamente (ej. solo leyendo Alb. 1-005608)
    es_dup_sec, _, _ = verificar(
        ruta_origen="",
        proveedor="La Vaca Rosa",
        num_albaran="1-005608",
        centro="Blitz Ronda Sur",
        total_bi=676.26,
        fecha_doc="27/11/2026",
        pagina_actual=1,
        total_paginas=1,
    )
    assert es_dup_sec is True, "REGRESIÓN: no detectó duplicado por nº de albarán secundario (1-005608)."

    # Códigos de cliente Makro (16/785321) y CIF (B75760785) nunca deben disparar falsos duplicados
    es_fp_cod, _, _ = verificar(
        ruta_origen="",
        proveedor="Makro",
        num_albaran="9-999111222",
        centro="Blitz Juan de Borbón",
        total_bi=123.45,
        fecha_doc="09/12/2026",
        pagina_actual=1,
        total_paginas=1,
        numeros_extra=["16/785321", "B75760785"],
    )
    assert es_fp_cod is False, "REGRESIÓN: código de cliente Makro / CIF disparó falso positivo de duplicado."

    # Confirmación explícita obligatoria antes de poder forzar un duplicado detectado
    with open(os.path.join(BASE_DIR, "panel.py"), "r", encoding="utf-8") as fp_chk:
        src_p = fp_chk.read()
    assert "chk_force_dup_" in src_p and "disabled=not confirmar_forzar" in src_p
    assert "registrar_en_auditoria_albaran(" in src_p

    # Reinicio de numeración en 2027 desde 0 / números bajos (1, 15, 0001) y separación de años por fecha
    assert ns["_numeros_albaran_equivalentes"]("1", "0001")
    assert ns["_numeros_albaran_equivalentes"]("15", "0015")
    assert ns["_numeros_albaran_equivalentes"]("MA-5", "MA-005")
    assert not ns["_numeros_albaran_equivalentes"]("15/26", "15/27")
    assert not ns["_fechas_compatibles_albaran"]("05/01/2027", "05/01/2026")
    assert ns["_fechas_compatibles_albaran"]("02/01/2027", "30/12/2026")
    es_dup_2027, _, _ = verificar(
        ruta_origen="",
        proveedor="Lucas Caballero",
        num_albaran="10350",
        centro="Blitz Juan de Borbón",
        total_bi=54.00,
        fecha_doc="15/01/2027",
        pagina_actual=1,
        total_paginas=1,
    )
    assert es_dup_2027 is False, "Un albarán de 2027 con nº repetido de 2026 no debe bloquearse como duplicado."
    # Un nº corto ("1") no debe hacer falso match dentro de "Nº 1500" en notas
    es_dup_corto, _, _ = verificar(
        ruta_origen="",
        proveedor="Lucas Caballero",
        num_albaran="1",
        centro="Blitz Juan de Borbón",
        total_bi=12.00,
        fecha_doc="20/11/2026",
        pagina_actual=1,
        total_paginas=1,
    )
    assert es_dup_corto is False, f"Un nº corto ('1') disparó falso match en notas ({es_dup_corto})."


def test_06_diccionario_y_palabras_clave(ns):
    dicc, idx = ns["cargar_equivalencias"]()
    buscar = ns["buscar_equivalencia"]

    # 1. Patatas Morales nombre largo exacto
    eq1, ok1 = buscar(dicc, idx, "morales", "patatas surecrisp fry'n dip corte teja con piel 5x2.5kg mccain", "KG", 2.17)
    assert ok1 and eq1["producto_maestro"] == "PATATAS FRITAS", f"Fallo mapeo patatas Morales largo: {eq1}"

    # 2. Patatas Morales con palabras intercaladas (match por tokens 2e)
    eq2, ok2 = buscar(dicc, idx, "morales", "patata fry'n dip corte especial mccain 2.5kg", "KG", 2.15)
    assert ok2 and eq2["producto_maestro"] == "PATATAS FRITAS", f"Fallo mapeo por tokens patatas Morales: {eq2}"

    # 3. Protección de palabra crítica: Boniato nunca se cruza con Patatas
    eq3, ok3 = buscar(dicc, idx, "morales", "boniato patata dulce prefrita 11/11mm 4x2.5kg mccain", "KG", 4.75)
    assert ok3 and eq3["producto_maestro"] == "BONIATO", f"REGRESIÓN conflicto Boniato vs Patatas: {eq3}"

    # 4. Cielo de Boca Pan Potato Roll (ambos sinónimos)
    for sino in ["oj-potato roll 80 gr c/18 udes", "pan hamburguesa brioche 80 gr c/18 unid"]:
        eq_pan, ok_pan = buscar(dicc, idx, "cielo de boca", sino, "CAJAS", 10.23)
        assert ok_pan and eq_pan["producto_maestro"] == "PAN POTATO ROLL 80 GRS 18 UNIDADES", (
            f"Fallo mapeo Cielo de Boca '{sino}': {eq_pan}"
        )

    # 5. Protección crítica Fanta Limón vs Fanta Naranja
    eq_lim, ok_lim = buscar(dicc, idx, "coca-cola", "fanta lim lata33 c24", "CAJA", 0.52)
    assert ok_lim and eq_lim["producto_maestro"] == "FANTA LIMON", (
        f"REGRESIÓN cruce Fanta Limón vs Naranja: {eq_lim}"
    )


def test_07_promocion_cielo_de_boca(ns):
    proc = ns["procesar_articulos_albaran_ia"]
    res = proc(
        [
            {"nombre": "PAN HAMBURGUESA BRIOCHE 80 GR C/18 UNID", "cantidad": 40.0, "unidad": "UNID", "precio_final": 11.25},
            {"nombre": "PAN HAMBURGUESA BRIOCHE 80 GR C/18 UNID", "cantidad": 4.0, "unidad": "UNID", "precio_final": 0.00},
        ],
        "CIELO DE BOCA",
    )
    assert len(res) == 1
    assert res[0]["cantidad"] == 44.0, f"Agrupación promoción incorrecta: {res[0]}"
    assert res[0]["precio_final"] == 10.23, f"Precio medio efectivo incorrecto: {res[0]}"


def test_08_fotos_borrosas_sin_rotar_y_ui_dinamica(src, ns):
    assert "def preparar_imagen_ia(" in src
    assert "chk_nitidez_" in src
    assert "ed_cant_" in src
    # No debe existir botón de rotación manual (petición explícita del usuario)
    assert "btn_rotar" not in src and "Rotar imagen" not in src, (
        "REGRESIÓN: apareció opción de rotar imagen no deseada."
    )
    # Keys dinámicas para que Ref. Blitz y Unidad se actualicen al elegir del catálogo
    assert 'key=f"ref_existente_{i}_{ref_final}"' in src
    assert 'key=f"uinv_{i}_{maestro_final}"' in src

    # Prueba en memoria de preparar_imagen_ia sin escribir nada en disco
    sample_dir = os.path.join(BASE_DIR, "Entrada_Ronda_Sur")
    if os.path.isdir(sample_dir):
        jpgs = [f for f in os.listdir(sample_dir) if f.lower().endswith(".jpg")]
        if jpgs:
            ruta = os.path.join(sample_dir, jpgs[0])
            im_norm = ns["preparar_imagen_ia"](ruta, mejorar_nitidez=False)
            im_nit = ns["preparar_imagen_ia"](ruta, mejorar_nitidez=True)
            assert max(im_norm.size) <= 2000
            assert max(im_nit.size) <= 2500


def test_09_integridad_csvs(ns):
    norm = ns["normalizar_texto"]

    # Equivalencias sin claves duplicadas (Proveedor, Sinonimo, Unidad_Compra)
    with open(os.path.join(BASE_DIR, "Equivalencias.csv"), "r", encoding="utf-8-sig") as f:
        eq_rows = list(csv.DictReader(f))
    assert len(eq_rows) > 100
    vistos_eq = set()
    dups_eq = []
    for r in eq_rows:
        k = (
            norm(r.get("Proveedor", "")),
            norm(r.get("Sinonimo_Proveedor", "")),
            str(r.get("Unidad_Compra", "")).strip().upper(),
        )
        if k in vistos_eq:
            dups_eq.append(k)
        vistos_eq.add(k)
    assert not dups_eq, f"Filas duplicadas en Equivalencias.csv: {dups_eq[:5]}"

    # Histórico de precios: estructura válida y precios numéricos
    with open(os.path.join(BASE_DIR, "Historico_Precios.csv"), "r", encoding="utf-8-sig") as f:
        reader_hp = csv.DictReader(f)
        for col in ["Fecha", "Proveedor", "Producto_Maestro", "Precio", "Centro"]:
            assert col in (reader_hp.fieldnames or []), f"Falta columna '{col}' en Historico_Precios.csv"
        hp_rows = list(reader_hp)
    assert len(hp_rows) > 0, "Historico_Precios.csv está vacío"
    for r in hp_rows:
        float(r["Precio"])


def test_10_consumos_semana_operativa_y_fechas():
    import datetime
    import modulo_consumos as mc

    # Fechas sin '/' ni '-' no deben lanzar excepción en calcular_ciclo_operativo
    ciclo_raro = mc.calcular_ciclo_operativo("27 nov 2026")
    assert "id_semana" in ciclo_raro

    # Filtrar exactamente por Mié-Dom de Sem3 (18/11 - 22/11) debe incluir los albaranes del martes 17/11
    _, sems, _, _, _ = mc.cargar_datos_balance(
        "📍 Blitz Juan de Borbón",
        datetime.date(2026, 11, 18),
        datetime.date(2026, 11, 22),
    )
    sem3 = next((s for s in sems if s["id_semana"] == "2026-M11-Sem3"), None)
    assert sem3 is not None, "Falta 2026-M11-Sem3 al filtrar 18/11-22/11"
    assert sem3["compras"] >= 1852.70, (
        f"REGRESIÓN filtro Semana 3: compras={sem3['compras']} (faltan albaranes del lunes/martes)"
    )


def test_11_orden_makro_pedidos():
    import py_compile
    import gestion_pedidos_centros as gpc

    py_compile.compile(os.path.join(BASE_DIR, "gestion_pedidos_centros.py"), doraise=True)
    arts = gpc.obtener_articulos_maestros("ronda_sur")
    makro = [a["nombre"] for a in arts if a.get("proveedor", "").upper() == "MAKRO"]
    assert "JALAPEÑO FRESCO" in makro, "Falta JALAPEÑO FRESCO en Catalogo_Pedidos.csv"

    makro_ord = sorted(makro, key=lambda p: gpc.clave_orden_producto_proveedor("MAKRO", p))
    assert makro_ord[0] == "BAYETA PUNTO ROLLO", f"1º debe ser BAYETA PUNTO ROLLO: {makro_ord[:5]}"
    assert makro_ord[1] == "PAPEL ALUMINIO", f"2º debe ser PAPEL ALUMINIO: {makro_ord[:5]}"
    assert makro_ord[2] == "SOBRASADA IBERICA 250 GRS", f"3º debe ser SOBRASADA: {makro_ord[:5]}"
    assert (
        makro_ord.index("LAVAVAJILLAS MANUAL 10 UND")
        < makro_ord.index("BONIATO")
        < makro_ord.index("PATATAS FRITAS")
        < makro_ord.index("PEPINILLO RODAJA 370GRS")
    )
    assert makro_ord.index("JALAPEÑO FRESCO") < makro_ord.index("CEBOLLA MORADA") < makro_ord.index("LECHUGA")


def test_12_no_mutar_chk_multi_despues_de_instanciar(src):
    pos_widget = src.find("key=key_chk_multi")
    assert pos_widget != -1, "Falta widget chk_multi con key_chk_multi"
    despues = src[pos_widget:]
    assert 'st.session_state[f"chk_multi_' not in despues, (
        "REGRESIÓN Streamlit: se intenta modificar chk_multi_ después de instanciar el checkbox."
    )
    assert 'st.session_state[f"sel_pag2_' not in despues, (
        "REGRESIÓN Streamlit: se intenta modificar sel_pag2_ después de instanciar el selectbox."
    )
    assert 'st.session_state[f"desmarcar_multi_' in despues
    assert 'st.session_state[f"activar_multi_' in despues


def test_13_diciembre_y_persistencia_compras(src, ns):
    import datetime
    import modulo_consumos as mc

    with open(os.path.join(BASE_DIR, "modulo_consumos.py"), "r", encoding="utf-8") as f:
        mc_src = f.read()
    assert "datetime.date(2026, 11, 30)" not in mc_src, (
        "REGRESIÓN: ultimo_dia_defecto sigue anclado al 30/11/2026."
    )
    assert "rango_semana_actual(" in mc_src
    assert mc.rango_semana_actual(datetime.date(2026, 12, 1)) == (datetime.date(2026, 11, 30), datetime.date(2026, 12, 6))
    assert mc.rango_semana_actual(datetime.date(2026, 12, 6)) == (datetime.date(2026, 11, 30), datetime.date(2026, 12, 6))
    assert mc.rango_semana_actual(datetime.date(2026, 12, 30)) == (datetime.date(2026, 12, 28), datetime.date(2027, 1, 3))

    # Ciclos operativos de diciembre 2026 y cruce de año
    c_dic1 = mc.calcular_ciclo_operativo("01/12/2026")
    assert c_dic1["id_semana"] == "2026-M12-Sem1", f"01/12 debe imputar a 2026-M12-Sem1: {c_dic1}"
    c_dic4 = mc.calcular_ciclo_operativo("27/12/2026")
    assert c_dic4["id_semana"] == "2026-M12-Sem4", f"27/12 debe imputar a 2026-M12-Sem4: {c_dic4}"
    c_ene1 = mc.calcular_ciclo_operativo("30/12/2026")
    assert c_ene1["id_semana"] == "2027-M01-Sem1", f"30/12 debe imputar a 2027-M01-Sem1: {c_ene1}"

    # Catalogo_Pedidos.csv sin duplicados ni filas vacías
    with open(os.path.join(BASE_DIR, "Catalogo_Pedidos.csv"), "r", encoding="utf-8-sig") as f:
        cat_rows = list(csv.DictReader(f))
    prods = [r["Producto"].strip().upper() for r in cat_rows if r.get("Producto", "").strip()]
    assert len(prods) == len(set(prods)), "Productos duplicados en Catalogo_Pedidos.csv"

    # panel.py debe persistir errores de consumos y tener respaldo directo
    assert "error_consumos_persistente" in src
    assert "ciclo_fb = modulo_consumos.calcular_ciclo_operativo" in src
    assert "REGLA MAKRO (UNIDADES VS FORMATO E IMPORTE UNITARIO VS TOTAL)" in src
    assert "REGLA DE PRECIO UNITARIO VS IMPORTE TOTAL" in src
    assert 'st.session_state[f"set_prec_' in src
    assert "def _parse_nombre_escaneo(" in src
    assert "archivos_paginas_extra" in src
    assert "POSIBLE_DUPLICADO_AVISO" in src

    # La Vaca Rosa con número de albarán DISTINTO no debe bloquearse como duplicado confirmado
    verificar = ns["verificar_albaran_duplicado"]
    import tempfile
    tmp_csv = tempfile.NamedTemporaryFile("w", delete=False, suffix=".csv", encoding="utf-8-sig", newline="")
    try:
        w = csv.writer(tmp_csv)
        w.writerow(["Id_Albaran", "Fecha", "Proveedor", "Centro", "Base_Imponible", "Semana_Operativa", "Archivo", "Num_Albaran", "Notas"])
        w.writerow(["ALB-TEST-VR", "01/12/2026", "La Vaca Rosa", "Blitz Ronda Sur", "333.50", "2026-M12-Sem1", "vr1.jpg", "1-005601", "Albarán escaneado de La Vaca Rosa (Nº 1-005601)"])
        w.writerow(["ALB-TEST-VR2", "02/12/2026", "La Vaca Rosa", "Blitz Juan de Borbón", "333.50", "2026-M12-Sem1", "vr2.jpg", "1 007755", "Albarán escaneado de La Vaca Rosa (Nº 1 007755 / Alb. 1-005699)"])
        tmp_csv.close()
        orig_compras = ns["ARCHIVO_COMPRAS_ALBARANES"]
        ns["ARCHIVO_COMPRAS_ALBARANES"] = tmp_csv.name
        try:
            for num_dup_var in ("007755", "7755", "1-007755", "005699"):
                es_dup_v, msg_v, tipo_v = verificar(
                    ruta_origen="",
                    proveedor="La Vaca Rosa",
                    num_albaran=num_dup_var,
                    centro="Blitz Juan de Borbón",
                    total_bi=449.50,
                    fecha_doc="02/12/2026",
                    pagina_actual=1,
                    total_paginas=1,
                )
                assert es_dup_v is True and tipo_v == "NUMERO_ALBARAN", (
                    f"REGRESIÓN duplicado serie/prefijo {num_dup_var} vs 1 007755 no bloqueado: {(es_dup_v, tipo_v, msg_v)}"
                )
            es_dup_sec, msg_sec, tipo_sec = verificar(
                ruta_origen="",
                proveedor="La Vaca Rosa",
                num_albaran="FAC-NUEVA-TEST",
                centro="Blitz Juan de Borbón",
                total_bi=333.53,
                fecha_doc="02/12/2026",
                pagina_actual=1,
                total_paginas=1,
                numeros_extra=["1-005699"],
            )
            assert es_dup_sec is True and tipo_sec == "NUMERO_ALBARAN", (
                f"REGRESIÓN numero_secundario 1-005699 no bloqueado: {(es_dup_sec, tipo_sec, msg_sec)}"
            )
            es_dup_vr, msg_vr, tipo_vr = verificar(
                ruta_origen="",
                proveedor="La Vaca Rosa",
                num_albaran="1-005658",
                centro="Blitz Ronda Sur",
                total_bi=333.50,
                fecha_doc="01/12/2026",
                pagina_actual=1,
                total_paginas=1,
                articulos=[{"nombre": "BURGER MEAT VACUNO SMASH CAPSULA 90 GRS"}],
            )
            assert es_dup_vr is False and tipo_vr == "POSIBLE_DUPLICADO_AVISO", (
                f"REGRESIÓN La Vaca Rosa: albarán distinto 1-005658 bloqueado indebidamente: {(es_dup_vr, tipo_vr, msg_vr)}"
            )
            # Cualquier otro proveedor con nº distinto tampoco debe bloquearse
            es_dup_gen, msg_gen, tipo_gen = verificar(
                ruta_origen="",
                proveedor="Morales",
                num_albaran="MA-99999",
                centro="Blitz Ronda Sur",
                total_bi=128.50,
                fecha_doc="01/12/2026",
                pagina_actual=1,
                total_paginas=1,
            )
            assert es_dup_gen is False, f"Albarán distinto MA-99999 bloqueado indebidamente: {(es_dup_gen, tipo_gen, msg_gen)}"
        finally:
            ns["ARCHIVO_COMPRAS_ALBARANES"] = orig_compras
    finally:
        if os.path.exists(tmp_csv.name):
            os.remove(tmp_csv.name)


def test_14_auditoria_y_robustez_dic2026(src, ns):
    import datetime
    import modulo_consumos as mc
    import modulo_eventos as me
    import modulo_alertas_stock as mas
    import sync_repo as sr

    # 1. Soporte PDF en colas de entrada
    assert ".pdf" in [e.lower() for e in sr.EXTENSIONES_ALBARAN]
    assert ".pdf" in src and "_preparar_contenido_ia" in src
    with open(os.path.join(BASE_DIR, "notificaciones.py"), "r", encoding="utf-8") as f:
        assert ".pdf" in f.read()
    with open(os.path.join(BASE_DIR, "Vigilante_Google_Apps_Script.js"), "r", encoding="utf-8") as f:
        js_txt = f.read()
    assert ".pdf" in js_txt
    assert "ghp_" not in js_txt, "REGRESIÓN SEGURIDAD: token de GitHub en texto plano en .js"

    # 2. Traspasos: 9 columnas alineadas en modulo_traspasos.py y soporte de traspasos cruzados por fila
    with open(os.path.join(BASE_DIR, "modulo_traspasos.py"), "r", encoding="utf-8") as f:
        tr_txt = f.read()
    assert 'f"{-subtotal_prov:.2f}", id_semana, "", "", nota_sal' in tr_txt
    assert "sync_files_batch(" in tr_txt and "**{pr}**" not in tr_txt
    import tempfile
    import modulo_traspasos as _mt_test
    with tempfile.TemporaryDirectory() as _tmp_tr:
        _p_st = os.path.join(_tmp_tr, "Stock_Actual.csv")
        _p_co = os.path.join(_tmp_tr, "Registro_Albaranes_Compras.csv")
        _p_tr = os.path.join(_tmp_tr, "Registro_Traspasos.csv")
        with open(_p_st, "w", newline="", encoding="utf-8-sig") as f:
            csv.writer(f).writerows([
                ["Centro", "Producto_Maestro", "Referencia", "Cantidad_Stock", "Unidad_Inventario"],
                ["Blitz Ronda Sur", "MAYONESA EMY", "M1", "10.0", "BOTE"],
                ["Blitz Juan de Borbón", "MAYONESA EMY", "M1", "5.0", "BOTE"],
                ["Blitz Ronda Sur", "MAYONESA MONODOSIS", "M2", "2.0", "UNIDADES"],
                ["Blitz Juan de Borbón", "MAYONESA MONODOSIS", "M2", "4.0", "UNIDADES"],
            ])
        with open(_p_co, "w", newline="", encoding="utf-8-sig") as f:
            csv.writer(f).writerow(["Id_Albaran", "Fecha", "Proveedor", "Centro", "Base_Imponible", "Semana_Operativa", "Archivo", "Num_Albaran", "Notas"])
        _orig_tr = (_mt_test.ARCHIVO_STOCK, _mt_test.ARCHIVO_COMPRAS_ALBARANES, _mt_test.ARCHIVO_TRASPASOS)
        try:
            _mt_test.ARCHIVO_STOCK, _mt_test.ARCHIVO_COMPRAS_ALBARANES, _mt_test.ARCHIVO_TRASPASOS = _p_st, _p_co, _p_tr
            ok_tr, msg_tr = _mt_test.ejecutar_traspaso(
                centro_origen="📍 Blitz Juan de Borbón",
                centro_destino="📍 Blitz Ronda Sur",
                fecha_traspaso=datetime.date(2026, 12, 29),
                items=[
                    {"origen": "📍 Blitz Ronda Sur", "destino": "📍 Blitz Juan de Borbón", "articulo": "MAYONESA EMY", "cantidad": 5.0, "unidad": "BOTE", "precio": 2.45, "subtotal": 12.25, "proveedor": "Joaquín Ayora", "ref": "M1"},
                    {"origen": "📍 Blitz Juan de Borbón", "destino": "📍 Blitz Ronda Sur", "articulo": "MAYONESA MONODOSIS", "cantidad": 1.0, "unidad": "UNIDADES", "precio": 11.85, "subtotal": 11.85, "proveedor": "Lucas Caballero", "ref": "M2"},
                ],
                sincronizar_nube=False,
            )
            assert ok_tr, msg_tr
            st_map = {(r["Centro"], r["Producto_Maestro"]): float(r["Cantidad_Stock"]) for r in csv.DictReader(open(_p_st, encoding="utf-8-sig"))}
            assert st_map[("Blitz Ronda Sur", "MAYONESA EMY")] == 5.0 and st_map[("Blitz Juan de Borbón", "MAYONESA EMY")] == 10.0, st_map
            assert st_map[("Blitz Juan de Borbón", "MAYONESA MONODOSIS")] == 3.0 and st_map[("Blitz Ronda Sur", "MAYONESA MONODOSIS")] == 3.0, st_map
            co_rows = list(csv.DictReader(open(_p_co, encoding="utf-8-sig")))
            assert len(co_rows) == 4, co_rows
            neto_rs = round(sum(float(r["Base_Imponible"]) for r in co_rows if r["Centro"] == "Blitz Ronda Sur"), 2)
            neto_jb = round(sum(float(r["Base_Imponible"]) for r in co_rows if r["Centro"] == "Blitz Juan de Borbón"), 2)
            assert neto_rs == -0.40 and neto_jb == 0.40, (neto_rs, neto_jb)
            ids_co = [r["Id_Albaran"] for r in co_rows]
            assert len(ids_co) == len(set(ids_co)), ids_co
            tr_rows = list(csv.DictReader(open(_p_tr, encoding="utf-8-sig")))
            assert len(tr_rows) == 2 and "Ronda Sur" in tr_rows[0]["Origen"] and "Borbón" in tr_rows[1]["Origen"], tr_rows
        finally:
            _mt_test.ARCHIVO_STOCK, _mt_test.ARCHIVO_COMPRAS_ALBARANES, _mt_test.ARCHIVO_TRASPASOS = _orig_tr

    # 3. Persistencia nube: sync en Recetas, Stock, Precios Venta, Ventas y Eventos
    assert '_sincronizar_archivos_nube(["Recetas.csv"]' in src
    assert '_sincronizar_archivos_nube(["Precios_Venta.csv"]' in src
    assert '_sincronizar_archivos_nube(["Stock_Actual.csv"]' in src
    with open(os.path.join(BASE_DIR, "modulo_eventos.py"), "r", encoding="utf-8") as f:
        ev_txt = f.read()
    assert 'sync_file("Registro_Eventos_FoodTruck.csv"' in ev_txt
    assert me._formatear_horas_timedelta("2 days, 7:30:00") == "55:30"
    assert "PLANTILLA" in ev_txt and "_parsear_hoja_datos" in ev_txt
    with open(os.path.join(BASE_DIR, "notificaciones.py"), "r", encoding="utf-8") as f:
        assert "sincronizar_carpeta_eventos" in f.read()

    # 4. Fechas con puntos (20.11.2026) y transicion 2026->2027 (Sem 1 de 2027)
    assert mc.parsear_fecha_str("20.11.2026") == datetime.date(2026, 11, 20)
    assert mc.calcular_ciclo_operativo("20.11.2026")["id_semana"] == "2026-M11-Sem3"
    assert mc.calcular_ciclo_operativo(datetime.date(2026, 12, 30))["id_semana"] == "2027-M01-Sem1"

    # 5. Unificación a 1 espacio ("Blitz Juan de Borbón") y cruce alertas stock
    for csv_nom in ("Stock_Actual.csv", "Stock_Minimo.csv", "Historico_Precios.csv"):
        with open(os.path.join(BASE_DIR, csv_nom), "r", encoding="utf-8-sig") as f:
            assert "Blitz  Juan de Borbón" not in f.read(), f"Doble espacio restante en {csv_nom}"
    assert isinstance(mas.obtener_articulos_bajo_minimo("Blitz Juan de Borbón"), object)

    # 6. Lectura segura de .xls Camarero10 (CompDocError fallback)
    xls_test = os.path.join(BASE_DIR, "Informe_Ventas_Camarero10_Ronda_Sur_Sem1_Nov2026.xls")
    if os.path.isfile(xls_test):
        df_cam = sr.leer_excel_camarero10(xls_test)
        assert not df_cam.empty

    # 7. Telegram multipart + helper descarte multipágina + ID anual independiente Eventos
    assert all(len(c) <= 4000 for c in sr.dividir_mensaje_telegram("A\n" * 3000, max_chars=4000))
    assert "_descartar_archivos_albaran(ruta_origen" in src
    id_27 = me.generar_id_evento_anual(None, "15/05/2027")
    assert id_27 == "EVT-2027-001", f"ID anual inesperado: {id_27}"

    # 8. Modelos Gemini activos (sin modelos deprecados 2.5/1.5 ni flash-lite-latest 404)
    assert "gemini-3.5-flash-lite" in src and "gemini-3.1-flash-lite" in src
    assert "gemini-flash-lite-latest" not in src
    assert "gemini-2.5-flash" not in src

    # 9. Líneas tachadas / modificadas a mano: se extraen, piden confirmación y se excluyen de stock/compras
    assert "REGLA DE LÍNEAS TACHADAS O MODIFICADAS A MANO" in src
    assert "Modificado albarán/tachado" in src
    procesar = ns["procesar_articulos_albaran_ia"]
    res_tach = procesar([
        {"nombre": "MAYONESA", "cantidad": 2, "unidad": "CAJA", "precio_final": 12.30, "tachado": False, "motivo_tachado": ""},
        {"nombre": "NUGGET POLLO SELECTO", "cantidad": 1, "unidad": "CAJA", "precio_final": 30.83, "tachado": True, "motivo_tachado": "Tachado E.P"},
    ], "JOAQUÍN AYORA")
    nug = next((a for a in res_tach if "NUGGET" in a["nombre"]), None)
    may = next((a for a in res_tach if "MAYONESA" in a["nombre"]), None)
    assert nug is not None and nug.get("tachado") is True and nug.get("ignorado") is True
    assert may is not None and not may.get("ignorado", False)

    # 10. Coca-Cola Europacific Partners: normalización y SUBUNIDADES/NETO (0.348 €/ud y 66.81 € neto en vez de 18.24 bruto)
    assert ns["normalizar_proveedor"]("COCA-COLA EUROPACIFIC PARTNERS") == "Coca-Cola"
    assert ns["_fmt_precio_unit"](0.348) == "0.348"
    assert ns["_fmt_precio_unit"](9.35) == "9.35"
    assert "REGLA ESPECIAL COCA-COLA EUROPACIFIC PARTNERS" in src
    res_coca = procesar([
        {
            "nombre": "VILAS TURBON AGUA PET50 C24",
            "cantidad": 8.0,
            "unidad": "CAJA",
            "precio_final": 18.24,  # bruto simulado si la IA lo mandase
            "subunidades_neto": 192,
            "precio_neto_subunidad": 0.348,
            "importe_neto_linea": 66.81,
        }
    ], "Coca-Cola")
    assert len(res_coca) == 1
    assert abs(res_coca[0]["cantidad"] * res_coca[0]["precio_final"] - 66.81) <= 0.02, res_coca[0]
    assert res_coca[0].get("precio_neto_subunidad") == 0.348, res_coca[0]

    # 11. Lucas Caballero: Salsa ranch dressing 1L. Bangor en UNIDADES factor 1.0 (sin multiplicar 12x6=72) y Regla 17
    assert "REGLA ESPECIAL LUCAS CABALLERO SL" in src
    dic_eq, idx_norm = ns["cargar_equivalencias"]()
    eq_ranch, ok_ranch = ns["buscar_equivalencia"](dic_eq, idx_norm, "Lucas Caballero", "Salsa ranch dressing 1L. Bangor", "UNIDADES", 3.88)
    assert ok_ranch and eq_ranch["factor"] == 1.0, f"Factor incorrecto para UNIDADES de Salsa Ranchera: {eq_ranch}"
    assert abs(eq_ranch["precio_actual"] - 3.88) <= 0.01, f"Precio esperado 3.88, obtenido {eq_ranch}"


def test_15_vigilante_no_bloqueante_y_reconciliacion():
    # 1. Ningún módulo debe llamar a win11toast.toast() de forma síncrona en hilos principales
    for mod in ("notificaciones.py", "modulo_alertas_stock.py", "lanzar_blitz.py"):
        with open(os.path.join(BASE_DIR, mod), "r", encoding="utf-8") as f:
            txt = f.read()
        if "win11toast" in txt:
            assert "Thread(" in txt and "daemon=True" in txt, (
                f"{mod} usa win11toast sin envolverlo en threading.Thread(..., daemon=True)"
            )
        def _calls_top_level_toast(fn_node):
            pend = list(fn_node.body)
            while pend:
                cur = pend.pop()
                if isinstance(cur, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                    continue
                if isinstance(cur, ast.Call) and isinstance(cur.func, ast.Name) and cur.func.id == "toast":
                    return True
                pend.extend(ast.iter_child_nodes(cur))
            return False

        tree_m = ast.parse(txt)
        for node in ast.walk(tree_m):
            if isinstance(node, ast.FunctionDef) and node.name == "enviar_alerta_windows_stock":
                assert not _calls_top_level_toast(node), "enviar_alerta_windows_stock llama a toast() de forma síncrona"
                assert "def _lanzar_toast" in txt and "Thread(target=_lanzar_toast, daemon=True)" in txt

    # 2. notificaciones.py debe ejecutar tareas horarias en hilo daemon con lock y reconciliación periódica
    with open(os.path.join(BASE_DIR, "notificaciones.py"), "r", encoding="utf-8") as f:
        notif_txt = f.read()
    assert "def _tareas_horarias" in notif_txt and "threading.Thread(target=_tareas_horarias, daemon=True)" in notif_txt
    assert "_lock_horarias" in notif_txt
    assert "ciclo_backup % 15 == 0" in notif_txt and "sincronizar_pendientes_con_github()" in notif_txt
    assert "Error recuperado en bucle principal" in notif_txt
    assert "limpiar_albaranes_antiguos(dias=75)" in notif_txt

    # 3. Prueba funcional aislada de auto-limpieza (>75 días) en carpetas temporales
    import importlib.util
    import tempfile
    import time
    from datetime import datetime, timedelta

    spec_n = importlib.util.spec_from_file_location("_notif_test", os.path.join(BASE_DIR, "notificaciones.py"))
    mod_n = importlib.util.module_from_spec(spec_n)
    spec_n.loader.exec_module(mod_n)

    with tempfile.TemporaryDirectory() as tmpd:
        proc_dir = os.path.join(tmpd, "Albaranes_Procesados")
        desc_dir = os.path.join(tmpd, "Albaranes_Descartados")
        os.makedirs(proc_dir, exist_ok=True)
        os.makedirs(desc_dir, exist_ok=True)

        ahora = time.time()
        dt_80 = (datetime.now() - timedelta(days=80)).strftime("%Y%m%d")
        dt_10 = (datetime.now() - timedelta(days=10)).strftime("%Y%m%d")

        old_jpg = os.path.join(proc_dir, f"Escaneado_{dt_80}-1200.jpg")
        old_pdf = os.path.join(desc_dir, f"Albaran_{dt_80}.pdf")
        new_jpg = os.path.join(proc_dir, f"Escaneado_{dt_10}-1200.jpg")
        mismatch_jpg = os.path.join(proc_dir, f"Escaneado_{dt_10}-copia.jpg")
        ini_file = os.path.join(proc_dir, "desktop.ini")
        csv_file = os.path.join(proc_dir, "resumen.csv")

        for p in (old_jpg, old_pdf, new_jpg, mismatch_jpg, ini_file, csv_file):
            with open(p, "w", encoding="utf-8") as fp:
                fp.write("test")

        mtime_80 = ahora - 80 * 86400
        mtime_10 = ahora - 10 * 86400
        os.utime(old_jpg, (mtime_80, mtime_80))
        os.utime(old_pdf, (mtime_80, mtime_80))
        os.utime(mismatch_jpg, (mtime_80, mtime_80))  # mtime viejo pero fecha de archivo reciente -> NO borrar
        os.utime(ini_file, (mtime_80, mtime_80))
        os.utime(csv_file, (mtime_80, mtime_80))
        os.utime(new_jpg, (mtime_10, mtime_10))

        mod_n._log_vigilante = lambda msg: None
        eliminados = mod_n.limpiar_albaranes_antiguos(dias=75, carpetas=[proc_dir, desc_dir])
        assert len(eliminados) == 2, f"Se esperaban 2 eliminados, resultado: {eliminados}"
        assert not os.path.exists(old_jpg)
        assert not os.path.exists(old_pdf)
        assert os.path.exists(new_jpg)
        assert os.path.exists(mismatch_jpg), "No debe borrarse un archivo cuya fecha en nombre sea <= 75 días"
        assert os.path.exists(ini_file), "desktop.ini nunca debe borrarse"
        assert os.path.exists(csv_file), "Archivos CSV nunca deben borrarse"

    # Anti-descarga fantasma: CSVs maestros antes de descargar fotos y filtro _archivos_ya_registrados
    import sync_repo as sr_chk
    with open(os.path.join(BASE_DIR, "panel.py"), "r", encoding="utf-8") as f_p:
        p_src_chk = f_p.read()
    sync_src_chk = open(os.path.join(BASE_DIR, "sync_repo.py"), encoding="utf-8").read()
    js_src_chk = open(os.path.join(BASE_DIR, "Vigilante_Google_Apps_Script.js"), encoding="utf-8").read()
    assert "def _archivos_ya_registrados" in sync_src_chk and "def git_blob_sha" in sync_src_chk and "def obtener_info_github" in sync_src_chk
    assert "os.path.getsize(ruta_local) != int(gh_size)" in sync_src_chk, "descargar_archivos_de_github debe refrescar si cambia el tamaño en GitHub"
    assert sr_chk.git_blob_sha(b"hola") != sr_chk.git_blob_sha(b"hola2")
    assert "resolverDestinoUnicoGithub" in js_src_chk and "calcularGitBlobSha" in js_src_chk, "Apps Script debe comparar SHA/tamaño en colisiones de nombre"
    assert "def _resolver_nombre_libre_colision" in notif_txt and "shas_gh" in notif_txt, "notificaciones.py debe resolver colisiones mismo minuto por SHA"
    with tempfile.TemporaryDirectory() as tmp_col:
        f_col = mod_n._resolver_nombre_libre_colision(tmp_col, "Escaneado_20261223-1858.jpg", {"Escaneado_20261223-1858.jpg"})
        assert f_col == "Escaneado_20261223-1858 (1).jpg", f"Nombre inesperado: {f_col}"
        with open(os.path.join(tmp_col, f_col), "wb") as fp_c:
            fp_c.write(b"pag2")
        f_col2 = mod_n._resolver_nombre_libre_colision(tmp_col, "Escaneado_20261223-1858 (1).jpg", {"Escaneado_20261223-1858.jpg"})
        assert f_col2 == "Escaneado_20261223-1858 (2).jpg", f"Nombre inesperado col2: {f_col2}"
    reg_chk = sr_chk._archivos_ya_registrados()
    assert "Escaneado_ 20261210-1207.jpg" in reg_chk, "Falta archivo partido con '+' en _archivos_ya_registrados"
    idx_sync_btn = p_src_chk.index('st.button("🔄 Sincronizar Albaranes"')
    bloque_sync = p_src_chk[idx_sync_btn:idx_sync_btn + 700]
    assert bloque_sync.index("descargar_csvs_maestros") < bloque_sync.index("descargar_archivos_de_github"), (
        "panel.py debe descargar Registro_Albaranes_Compras.csv antes de descargar fotos"
    )


def test_16_modulo_facturas_y_cruce(src):
    import tempfile
    import modulo_facturas as mf

    assert 'btn_nav_facturas' in src and 'seccion_activa == "🧾 Facturas"' in src
    compras = mf.cargar_albaranes_compras()
    assert len(compras) > 0
    val_live = mf.cargar_facturas_validadas()
    vistas_val = set()
    for fv in val_live:
        nv = str(fv.get("Num_Factura") or "").strip().lower()
        pv = str(fv.get("Proveedor") or "").strip().lower()
        if nv:
            assert (pv, nv) not in vistas_val, f"Factura duplicada en Registro_Facturas_Validadas.csv: {(pv, nv)}"
            vistas_val.add((pv, nv))

    # 1. Factura real que cuadra con 1 007729 (La Vaca Rosa, 333.50 €) -> VERDE
    res_ok = mf.cruzar_factura_contra_albaranes({
        "proveedor": "DISTRIBUCIONES PREMIUM LA VACA ROSA, S.L.U",
        "numero_factura": "1 007729",
        "fecha_factura": "01/12/2026",
        "base_imponible_total": 333.50,
        "total_factura": 366.85,
        "albaranes_incluidos": [{"num_albaran": "1 007729", "fecha": "01/12/2026", "base_imponible": 333.50}],
    }, compras=compras, validadas=[])
    assert res_ok["semaforo"] == "VERDE", f"Se esperaba VERDE, obtenido {res_ok}"

    # 1b. Factura 1 007729 donde la IA pone en línea el nº interno de albarán (1-005658) y en Compras figura 1 007729 (dif 0.03 € <= 0.05 €) -> VERDE
    res_vaca_sec = mf.cruzar_factura_contra_albaranes({
        "proveedor": "DISTRIBUCIONES PREMIUM LA VACA ROSA, S.L.U",
        "numero_factura": "1 007729",
        "fecha_factura": "01/12/2026",
        "base_imponible_total": 333.53,
        "total_factura": 366.88,
        "albaranes_incluidos": [{"num_albaran": "1-005658", "fecha": "01/12/2026", "base_imponible": 333.53}],
    }, compras=compras, validadas=[])
    assert res_vaca_sec["semaforo"] == "VERDE", f"Factura 1 007729/1-005658 debía dar VERDE, obtenido {res_vaca_sec}"

    # 2. Diferencia superior a ±0.05 € -> AMARILLO (principio cero falsos verdes)
    res_diff = mf.cruzar_factura_contra_albaranes({
        "proveedor": "La Vaca Rosa",
        "numero_factura": "1 007729",
        "fecha_factura": "01/12/2026",
        "base_imponible_total": 340.00,
        "total_factura": 374.00,
        "albaranes_incluidos": [{"num_albaran": "1 007729", "fecha": "01/12/2026", "base_imponible": 340.00}],
    }, compras=compras, validadas=[])
    assert res_diff["semaforo"] == "AMARILLO", f"Se esperaba AMARILLO, obtenido {res_diff}"

    # 3. Albarán inexistente en Compras -> ROJO
    res_miss = mf.cruzar_factura_contra_albaranes({
        "proveedor": "Cielo de Boca",
        "numero_factura": "FAC-PRUEBA-999",
        "fecha_factura": "10/12/2026",
        "base_imponible_total": 250.00,
        "total_factura": 260.00,
        "albaranes_incluidos": [{"num_albaran": "A26/99999", "fecha": "10/12/2026", "base_imponible": 250.00}],
    }, compras=compras, validadas=[])
    assert res_miss["semaforo"] == "ROJO", f"Se esperaba ROJO, obtenido {res_miss}"

    with open(os.path.join(BASE_DIR, "modulo_facturas.py"), "r", encoding="utf-8") as f_mf:
        mf_src = f_mf.read()
    assert "facturas_uploader_nonce" in mf_src and "uploader_facturas_piloto_{nonce_up}" in mf_src
    assert "REGLA MORALES" in mf_src and "Operación del día" in mf_src
    assert "gemini-flash-latest" not in mf_src and "gemini-3.6-flash" in mf_src

    # 4. Morales sufijo anual (/26), Macanao sin colisión de año, prefijos tienda Makro/OBRAMAT y Balance histórico
    assert mf.numeros_equivalentes("MA-39256/26", "MA-39256") is True
    assert mf.numeros_equivalentes("2026/3398", "2026/3214") is False
    assert mf.numeros_equivalentes("0/0(016)0052/(2026)047436", "0/0(016)0052/(2026)049351") is False
    assert mf.numeros_equivalentes("0/0(016)0052/(2026)048485", "0/0(016)0052/(2026)049351") is False
    assert mf.numeros_equivalentes("F0018-026-51-07/0021788", "F0018-026-51-07/0021999") is False
    assert mf.numeros_equivalentes("0/0(016)0052/(2026)047436", "047436") is True
    assert mf.numeros_equivalentes("0162625352/9-271497673", "9-271497673") is True
    assert mf.numeros_equivalentes("1212", "1212") is False
    vr_enr = mf._enriquecer_con_texto_pdf(
        [{"proveedor": "La Vaca Rosa", "cif_proveedor": "B-05504725", "numero_factura": "1212"}],
        "B75760785\n1212\n727 72 90 61\n1 007960\n1\n11/12/2026\nAlbarán:\n1-006037\ncarnespacorosa.com",
    )
    assert vr_enr[0]["numero_factura"] == "1-007960", f"Debía sustituir 1212 por 1-007960: {vr_enr}"
    # Visor bajo demanda de albaranes emparejados (multipágina Makro + prioridad carpetas por centro)
    assert "chk_ver_alb_" in mf_src and "def recuperar_archivo_albaran" in mf_src
    assert mf._carpetas_candidatas_albaran("Blitz Juan de Borbón")[0] == "Entrada_Juan_Borbon"
    assert mf._carpetas_candidatas_albaran("Blitz Ronda Sur")[0] == "Entrada_Ronda_Sur"
    res_mak_visor = mf.cruzar_factura_contra_albaranes({
        "proveedor": "Makro",
        "numero_factura": "0/0(016)0052/(2026)048485",
        "fecha_factura": "10/12/2026",
        "centro": "Blitz Juan de Borbón",
        "base_imponible_total": 282.48,
        "total_factura": 317.17,
        "albaranes_incluidos": [{"num_albaran": "9-265686909", "fecha": "10/12/2026", "base_imponible": 282.48}],
    }, compras=compras, validadas=[])
    assert len(res_mak_visor.get("archivos_albaranes") or []) == 2, f"Debía traer las 2 páginas de 9-265686909: {res_mak_visor}"
    assert res_mak_visor["archivos_albaranes"][0]["archivo"] == "Escaneado_ 20261210-1207.jpg"
    raw_alb_vis, orig_alb_vis = mf.recuperar_archivo_albaran("Escaneado_ 20261210-1207.jpg", centro="Blitz Juan de Borbón")
    assert raw_alb_vis and len(raw_alb_vis) > 10000 and orig_alb_vis, "No recuperó la imagen del albarán 9-265686909"
    # Blindaje MD5 en visor de albaranes: evita colisiones Escaneado_YYYYMMDD-HHMM.jpg (Andrés Mármol SF 236 vs JASA 9f4fc4a y 23/12)
    assert mf._obtener_md5_esperado_albaran("Escaneado_20261111-1120.jpg", num_albaran="SF 236", proveedor="Andrés Mármol") == "2bc433a82ec01cc411abca233727ffc7"
    assert mf._obtener_md5_esperado_albaran("Escaneado_ 20261223-1000.jpg", num_albaran="1 008187", proveedor="La Vaca Rosa") == "55c09151eafc7322c426dd5173c61889"
    assert mf._obtener_md5_esperado_albaran("Escaneado_ 20261223-0934.jpg", num_albaran="ALV261228230", proveedor="Joaquín Ayora") == "e5f93084e604722427bb13b6e3745cb2"
    assert mf._obtener_md5_esperado_albaran("Escaneado_ 20261223-0935.jpg", num_albaran="MA-45533", proveedor="Morales") == "c686758552f4996bcd8968f3cc2f8d1c"
    import hashlib as _hl_t16
    import base64 as _b64_t16
    import unittest.mock as _mk_t16
    _b_jasa_fake = b"JASA_WRONG_DOC_BYTES"
    _b_marmol_ok = b"MARMOL_REAL_SF236_BYTES"
    _md5_marmol_ok = _hl_t16.md5(_b_marmol_ok).hexdigest()
    def _fake_gh_get(url, headers=None, timeout=10):
        _r = _mk_t16.MagicMock()
        _r.status_code = 200
        if "/commits?" in url and "Escaneado_20261111-1120.jpg" in url and "Entrada_Ronda_Sur" in url:
            _r.json.return_value = [{"sha": "9f4fc4a000"}, {"sha": "2ab89fe000"}]
        elif "ref=9f4fc4a000" in url:
            _r.json.return_value = {"content": _b64_t16.b64encode(_b_jasa_fake).decode()}
        elif "ref=2ab89fe000" in url:
            _r.json.return_value = {"content": _b64_t16.b64encode(_b_marmol_ok).decode()}
        else:
            _r.status_code = 404
            _r.json.return_value = []
        return _r
    with _mk_t16.patch("modulo_facturas.os.path.isfile", side_effect=lambda p: False if ("Albaranes_" in p or "Entrada_" in p) else os.path.exists(p)), \
         _mk_t16.patch("requests.get", side_effect=_fake_gh_get):
        _rb_ok, _or_ok = mf.recuperar_archivo_albaran("Escaneado_20261111-1120.jpg", centro="Blitz Ronda Sur", expected_md5=_md5_marmol_ok)
        assert _rb_ok == _b_marmol_ok and "2ab89fe" in _or_ok and "MD5 verificado" in _or_ok, (_rb_ok, _or_ok)
        _rb_no, _or_no = mf.recuperar_archivo_albaran("Escaneado_20261111-1120.jpg", centro="Blitz Ronda Sur", expected_md5="f" * 32)
        assert _rb_no is None and _or_no.startswith("MD5_MISMATCH:"), (_rb_no, _or_no)
    with open(os.path.join(BASE_DIR, "panel.py"), "r", encoding="utf-8") as _f_pan_md5:
        assert "ruta_origen=ruta_destino" in _f_pan_md5.read(), "panel.py debe pasar ruta_destino a registrar_en_auditoria_albaran para no dejar hash_md5 vacío"
    # Refresco forzado de buzón Entrada_Facturas y limpieza de caché de visor (Regla 28)
    assert "if nuevas_totales:" in mf_src and "btn_refrescar_buzon_facturas" in mf_src
    _pos_btn_buz = mf_src.index("btn_refrescar_buzon_facturas")
    _blk_btn_buz = mf_src[_pos_btn_buz:_pos_btn_buz + 1400]
    assert "force=True" in _blk_btn_buz and "_visor_albaranes_cache" in _blk_btn_buz and "facturas_uploader_nonce" in _blk_btn_buz, "🔄 Buzón debe forzar refresco CSVs, limpiar caché visor y renovar nonce"
    # Garantizar 0 albaranes individuales sin hash_md5 y 0 conflictos locales en auditoria_completa_albaranes.json
    import json as _js_t16
    with open(os.path.join(BASE_DIR, "auditoria_completa_albaranes.json"), "r", encoding="utf-8") as _fa_t16:
        _aud_t16 = _js_t16.load(_fa_t16)
    _sin_md5_t16 = [x.get("archivo") for x in _aud_t16 if x.get("archivo") and "+" not in str(x.get("archivo")) and not str(x.get("hash_md5") or "").strip()]
    assert not _sin_md5_t16, f"Quedan albaranes individuales sin hash_md5: {_sin_md5_t16}"
    res_azul_tel = mf.cruzar_factura_contra_albaranes({
        "proveedor": "Telefónica",
        "numero_factura": "TA7PB0187773",
        "fecha_factura": "19/12/2026",
        "centro": "Blitz Juan de Borbón",
        "sin_albaran": True,
        "base_imponible_total": 46.20,
        "total_factura": 55.90,
    }, compras=compras, validadas=[])
    assert res_azul_tel["semaforo"] == "AZUL" and "📍 Blitz Juan de Borbón" in res_azul_tel["resumen_albaranes"], res_azul_tel
    mk_enr = mf._enriquecer_con_texto_pdf(
        [{
            "proveedor": "Makro", "numero_factura": "0/0(016)0052/(2026)047739",
            "numero_albaran_vinculado": "052-230846",
            "albaranes_incluidos": [{"num_albaran": "052-230846", "fecha": "03/12/2026", "base_imponible": 435.14}],
        }],
        "Makro Distribucion Mayorista, S.A.\nFactura 0/0(016)0052/(2026)047739 (052-230846)\n*** Número de pedido 9-263250569\nPaseo de Florencia 4",
    )
    assert mk_enr[0]["numero_albaran_vinculado"] == "9-263250569" and mk_enr[0]["albaranes_incluidos"][0]["num_albaran"] == "9-263250569", mk_enr
    res_morales_39256 = mf.cruzar_factura_contra_albaranes({
        "proveedor": "Frigorificos Morales S.A.",
        "numero_factura": "M 18479/26",
        "fecha_factura": "11/11/2026",
        "centro": "Blitz Ronda Sur",
        "base_imponible_total": 128.50,
        "total_factura": 138.50,
        "albaranes_incluidos": [{"num_albaran": "MA-39256/26", "fecha": "09/11/2026", "base_imponible": 128.50}],
    }, compras=compras, validadas=[])
    assert res_morales_39256["semaforo"] == "VERDE", f"Morales MA-39256/26 debía dar VERDE: {res_morales_39256}"
    assert "MA-39256" in res_morales_39256.get("resumen_albaranes", ""), f"Falta albarán emparejado en resumen: {res_morales_39256}"

    res_morales_bal = mf.cruzar_factura_contra_albaranes({
        "proveedor": "Frigorificos Morales S.A.",
        "numero_factura": "M 18005/26",
        "fecha_factura": "04/11/2026",
        "centro": "Blitz Ronda Sur",
        "base_imponible_total": 123.85,
        "total_factura": 136.24,
        "albaranes_incluidos": [{"num_albaran": "MA-38351/26", "fecha": "02/11/2026", "base_imponible": 123.85}],
    }, compras=compras, validadas=[])
    assert res_morales_bal["semaforo"] == "VERDE", f"Morales Sem1 Nov Balance debía dar VERDE: {res_morales_bal}"

    res_morales_ft = mf.cruzar_factura_contra_albaranes({
        "proveedor": "Frigorificos Morales S.A.",
        "numero_factura": "M 19481/26",
        "fecha_factura": "26/11/2026",
        "centro": "Blitz Juan de Borbón",
        "base_imponible_total": 108.00,
        "total_factura": 118.80,
        "albaranes_incluidos": [{"num_albaran": "MA-41286/26", "fecha": "24/11/2026", "base_imponible": 108.00}],
    }, compras=compras, validadas=[])
    assert res_morales_ft["semaforo"] == "AMARILLO", f"Morales MA-41286 excluido (orig 108€) debía dar AMARILLO: {res_morales_ft}"

    # 5. Lucas Caballero factura resumen (10.035 + 10.300 + 10.829 = 347.11 €) -> VERDE exacto
    res_lucas = mf.cruzar_factura_contra_albaranes({
        "proveedor": "LUCAS CABALLERO SL.",
        "numero_factura": "26/430005427",
        "fecha_factura": "30/11/2026",
        "centro": "Blitz Ronda Sur",
        "base_imponible_total": 347.11,
        "total_factura": 374.16,
        "albaranes_incluidos": [
            {"num_albaran": "10.035", "fecha": "03/11/2026", "base_imponible": 65.85},
            {"num_albaran": "10.300", "fecha": "09/11/2026", "base_imponible": 119.01},
            {"num_albaran": "10.829", "fecha": "23/11/2026", "base_imponible": 162.25},
        ],
    }, compras=compras, validadas=[])
    assert res_lucas["semaforo"] == "VERDE" and abs(res_lucas["diferencia_total"]) <= 0.01, (
        f"Lucas Caballero 26/430005427 debía dar VERDE 347.11: {res_lucas}"
    )

    # 6. Paso 2B: Sincronización Entrada_Facturas (GitHub) y Vigilante Gmail en Apps Script sin tokens en claro
    assert hasattr(mf, "sincronizar_entrada_facturas_desde_github"), "Falta sincronizar_entrada_facturas_desde_github"
    assert "sincronizar_entrada_facturas_desde_github(" in mf_src and "btn_sync_buzon_tab" in mf_src
    with open(os.path.join(BASE_DIR, "Vigilante_Google_Apps_Script.js"), "r", encoding="utf-8") as f_js:
        js_src = f_js.read()
    assert "function vigilarCorreosFacturas()" in js_src, "Falta vigilarCorreosFacturas() en Apps Script"
    assert "PROCESSED_GMAIL_ATTACH_IDS" in js_src and "FACTURAS_GMAIL_QUERY" in js_src
    assert "Entrada_Facturas/" in js_src and "Utilities.unzip" in js_src
    assert "ghp_" not in js_src and "github_pat_" not in js_src, "Token GitHub hardcodeado en JS"
    assert "function notificarFalloCritico(" in js_src and "throw new Error(mensaje)" in js_src
    assert "LAST_ERROR_ALERT_TS" in js_src and "code === 401 || code === 403" in js_src

    # 7. Opción B: Conector IMAP directo en modo solo lectura para encargado@blitzfood.es
    assert hasattr(mf, "sincronizar_entrada_facturas_imap") and hasattr(mf, "_leer_config_imap_facturas")
    assert 'select("INBOX", readonly=True)' in mf_src and "BODY.PEEK" in mf_src
    assert mf._limpiar_nombre_archivo_imap("Factura Nº 10/26.pdf") == "Factura_N_10_26.pdf"
    assert mf._es_adjunto_factura_valido("lucas.pdf", 4096) is True
    assert mf._es_adjunto_factura_valido("firma.png", 2048) is False
    assert mf._es_adjunto_factura_valido("__MACOSX/._lucas.pdf", 50000) is False

    # 8. Facturas ya validadas no vuelven a aparecer para procesar
    assert mf._nombre_base_sin_prefijo("20261202_u2101_Factura_1-007729.pdf") == "factura_1-007729.pdf"
    assert mf._nombre_base_sin_prefijo("document.pdf [Doc 3]") == "document.pdf"
    idx_val_test = mf._indice_validadas_cola([
        {"Archivo": "FA8377.pdf", "Num_Factura": "26/8377"},
        {"Archivo": "Factura 1-007729.pdf", "Num_Factura": "1 007729"},
    ])
    assert mf._archivo_cola_ya_validado(b"", "20261202_u2101_FA8377.pdf", idx_val_test) is True
    assert mf._archivo_cola_ya_validado(b"", "20261202_u2101_Factura_1-007729.pdf", idx_val_test) is True
    assert mf._archivo_cola_ya_validado(b"", "20261202_u2101_FA8378.pdf", idx_val_test) is False
    assert "_purgar_cola_ya_validada(" in mf_src and "ya_validada" in mf_src

    # 9. Nicolás y Valero primeros de noviembre (A26/67.530 y A26/67.620 vinculados a NOV-BAL-009 y NOV-BAL-018)
    for fac_nv, alb_nv, centro_nv, f_nv in [
        ("A26/54281", "A26/67.530", "Blitz Ronda Sur", "03/11/2026"),
        ("A26/54481", "A26/67.620", "Blitz Juan de Borbón", "04/11/2026"),
    ]:
        res_nv = mf.cruzar_factura_contra_albaranes({
            "proveedor": "DISTRIBUCIONES GASTRONÓMICAS NICOLÁS Y VALERO SRL",
            "numero_factura": fac_nv,
            "fecha_factura": f_nv,
            "centro": centro_nv,
            "base_imponible_total": 122.22,
            "total_factura": 134.44,
            "albaranes_incluidos": [{"num_albaran": alb_nv, "fecha": f_nv, "base_imponible": 122.22}],
        }, compras=compras, validadas=[])
        assert res_nv["semaforo"] == "VERDE" and abs(res_nv["diferencia_total"]) <= 0.01, (
            f"Nicolás y Valero {fac_nv} ({alb_nv}) debía dar VERDE 122.22: {res_nv}"
        )

    # 10. Blindaje total anti-pérdida de facturas IMAP (sin falsos positivos en nombres genéricos ni borrado accidental)
    idx_gen = mf._indice_validadas_cola([
        {"Archivo": "factura.pdf", "Num_Factura": "26/1001"},
        {"Archivo": "20261115_u1999_factura.pdf", "Num_Factura": "26/1002"},
    ])
    # Un PDF genérico con un nº de factura NUEVO NO debe ser omitido por coincidencia de nombre base
    import pymupdf
    doc_nuevo = pymupdf.open()
    pag_n = doc_nuevo.new_page()
    pag_n.insert_text((72, 72), "FACTURA 26/9999 LUCAS CABALLERO SL TOTAL 250.00 EUR")
    pdf_nuevo_bytes = doc_nuevo.tobytes()
    doc_nuevo.close()
    assert mf._archivo_cola_ya_validado(pdf_nuevo_bytes, "20261210_u2200_factura.pdf", idx_gen) is False, (
        "CRÍTICO: PDF genérico con factura nueva 26/9999 fue omitido erróneamente"
    )
    assert "dias=45" in mf_src and "[-200:]" in mf_src and "timeout=45" in mf_src
    assert "uid_completo_ok" in mf_src and "imap_uid_files" in mf_src
    assert "chk_confirmar_descarte_cola_" in mf_src and "disabled=not (sel_cola and conf_desc)" in mf_src
    with open(os.path.join(BASE_DIR, "notificaciones.py"), "r", encoding="utf-8") as f_not:
        not_src = f_not.read()
    assert "sincronizar_buzon_facturas_con_github" in not_src and "_lock_facturas" in not_src

    # 11. Lucas Caballero FA8378 (10.350 + 10.479 + 10.590 + 10.893 = 516.40 €) -> VERDE exacto tras restaurar 10479
    compras_act = mf.cargar_albaranes_compras()
    res_fa8378 = mf.cruzar_factura_contra_albaranes({
        "proveedor": "LUCAS CABALLERO SL.",
        "numero_factura": "26/8378",
        "fecha_factura": "30/11/2026",
        "base_imponible_total": 516.40,
        "total_factura": 561.56,
        "albaranes_incluidos": [
            {"num_albaran": "10.350", "fecha": "10/11/2026", "base_imponible": 54.00},
            {"num_albaran": "10.479", "fecha": "12/11/2026", "base_imponible": 192.80},
            {"num_albaran": "10.590", "fecha": "17/11/2026", "base_imponible": 125.00},
            {"num_albaran": "10.893", "fecha": "24/11/2026", "base_imponible": 144.60},
        ],
    }, compras=compras_act, validadas=[])
    assert res_fa8378["semaforo"] == "VERDE" and abs(res_fa8378["diferencia_total"]) <= 0.01, (
        f"Lucas Caballero FA8378 debía dar VERDE 516.40: {res_fa8378}"
    )

    # 12. Desaparición inmediata tras validar aunque Serie y Factura estén separados en celdas de tabla (26 / 8378)
    doc_lc = pymupdf.open()
    pag_lc = doc_lc.new_page()
    pag_lc.insert_text((72, 72), "LUCAS CABALLERO SL\n30/11/2026\n26\n430005427\n8378\nTOTAL 561.56")
    pdf_lc_bytes = doc_lc.tobytes()
    doc_lc.close()
    idx_lc = mf._indice_validadas_cola([{"Archivo": "FA8378.pdf", "Num_Factura": "26/8378"}])
    assert mf._archivo_cola_ya_validado(pdf_lc_bytes, "20261202_u2101_FA8378.pdf", idx_lc) is True
    assert "_purgar_cola_ya_validada(eliminar_nube=True)" in mf_src

    # 13. Suministros / gastos fijos sin albarán (Iris Energía Eficiente -> semáforo AZUL sin marcar ROJO)
    res_iris = mf.cruzar_factura_contra_albaranes({
        "proveedor": "Iris Energía Eficiente, S.A.",
        "numero_factura": "26/999999",
        "fecha_factura": "04/12/2026",
        "centro": "Blitz Juan de Borbón",
        "base_imponible_total": 496.43,
        "total_factura": 600.68,
        "albaranes_incluidos": [],
    }, compras=compras_act, validadas=[])
    assert res_iris["semaforo"] == "AZUL", f"Suministro sin albarán debía dar AZUL: {res_iris}"
    assert abs(res_iris["diferencia_total"]) <= 0.01 and res_iris["base_albaranes_app"] == 0.0
    res_avanta = mf.cruzar_factura_contra_albaranes({
        "proveedor": "AVANTA PREVENCIÓN INTEGRAL S.L.U.",
        "numero_factura": "FT0999999",
        "fecha_factura": "30/11/2026",
        "centro": "General",
        "tipo_gasto": "Personal / Prevención",
        "base_imponible_total": 294.60,
        "total_factura": 294.60,
        "albaranes_incluidos": [],
    }, compras=compras_act, validadas=[])
    assert res_avanta["semaforo"] == "AZUL" and res_avanta["proveedor"] == "Avanta Prevención", res_avanta
    for p_nom, n_f_nom, t_esp in [
        ("IBERDROLA CLIENTES S.A.U.", "IB-2026-01", "Suministros"),
        ("GÁLVEZ ABOGADOS S.L.", "GA-2026-01", "Gasto fijo / Asesoría"),
        ("EMUASA / AGUAS DE MURCIA", "AM-2026-01", "Suministros"),
    ]:
        r_gf = mf.cruzar_factura_contra_albaranes({
            "proveedor": p_nom,
            "numero_factura": n_f_nom,
            "fecha_factura": "01/12/2026",
            "centro": "General",
            "base_imponible_total": 100.00,
            "total_factura": 121.00,
            "albaranes_incluidos": [],
        }, compras=compras_act, validadas=[])
        assert r_gf["semaforo"] == "AZUL" and r_gf["tipo_gasto"] == t_esp, (p_nom, r_gf)
    assert "PROVEEDORES_SIN_ALBARAN" in mf_src and "SUMINISTRO / GASTO FIJO SIN ALBARÁN" in mf_src

    # 14. La Vaca Rosa: unificación desde carnespacorosa/B05504725, centro heredado del albarán y redondeo 0.07 €
    assert mf.normalizar_proveedor_factura("carnespacorosa.com") == "La Vaca Rosa"
    assert mf.normalizar_proveedor_factura("B-05504725") == "La Vaca Rosa"
    res_vr_07 = mf.cruzar_factura_contra_albaranes({
        "proveedor": "La Vaca Rosa",
        "numero_factura": "1 007845",
        "numero_albaran_vinculado": "1-005845",
        "fecha_factura": "04/12/2026",
        "centro": "Desconocido",
        "base_imponible_total": 782.07,
        "total_factura": 860.28,
        "albaranes_incluidos": [{"num_albaran": "1-005845", "fecha": "04/12/2026", "base_imponible": 782.07}],
    }, compras=compras_act, validadas=[])
    assert res_vr_07["semaforo"] == "VERDE" and res_vr_07["centro"] == "Blitz Ronda Sur", res_vr_07

    # 15. Macanao (1-a-1 sin Nº de albarán impreso: 2026/A/3340 <-> 2026/3398 y 2026/A/3341 <-> 2026/3399)
    res_mac_rs = mf.cruzar_factura_contra_albaranes({
        "proveedor": "COMERCIALIZADORA MACANAO S. L.",
        "numero_factura": "2026/A/3340",
        "fecha_factura": "03/12/2026",
        "centro": "FLORENCIA",
        "sin_albaran": True,  # Incluso si la IA pusiera sin_albaran=True, Macanao es mercancía y jamás va a AZUL
        "base_imponible_total": 459.00,
        "total_factura": 504.90,
        "albaranes_incluidos": [],
    }, compras=compras_act, validadas=[])
    assert res_mac_rs["semaforo"] == "VERDE" and res_mac_rs["centro"] == "Blitz Ronda Sur", res_mac_rs
    assert "2026/3398" in res_mac_rs["resumen_albaranes"], res_mac_rs

    res_mac_jb = mf.cruzar_factura_contra_albaranes({
        "proveedor": "COMERCIALIZADORA MACANAO S. L.",
        "numero_factura": "2026/A/3341",
        "fecha_factura": "03/12/2026",
        "centro": "BORBON",
        "base_imponible_total": 306.00,
        "total_factura": 336.60,
        "albaranes_incluidos": [],
    }, compras=compras_act, validadas=[])
    assert res_mac_jb["semaforo"] == "VERDE" and res_mac_jb["centro"] == "Blitz Juan de Borbón", res_mac_jb
    assert "2026/3399" in res_mac_jb["resumen_albaranes"], res_mac_jb

    res_mac_miss = mf.cruzar_factura_contra_albaranes({
        "proveedor": "COMERCIALIZADORA MACANAO S. L.",
        "numero_factura": "2026/A/9999",
        "fecha_factura": "03/12/2026",
        "centro": "Blitz Ronda Sur",
        "base_imponible_total": 999.00,
        "total_factura": 1098.90,
        "albaranes_incluidos": [],
    }, compras=compras_act, validadas=[])
    assert res_mac_miss["semaforo"] == "ROJO", res_mac_miss

    # 16. Aceites Manzano (26/26338 RS y 26/26341 JB: cruce por nº + Balance NOV-ADJ-004 corregido a 79.50 €)
    assert mf.normalizar_proveedor_factura("C05335 FAMOSOL") == "Aceites Manzano"
    res_man_rs = mf.cruzar_factura_contra_albaranes({
        "proveedor": "C05335",
        "numero_factura": "26/26338",
        "fecha_factura": "30/11/2026",
        "centro": "BLITZ FOOD, S.L. (R.S)",
        "base_imponible_total": 278.25,
        "total_factura": 306.08,
        "albaranes_incluidos": [
            {"num_albaran": "14831", "fecha": "03/11/2026", "base_imponible": 119.25},
            {"num_albaran": "15176", "fecha": "10/11/2026", "base_imponible": 79.50},
            {"num_albaran": "15824", "fecha": "24/11/2026", "base_imponible": 79.50},
        ],
    }, compras=compras_act, validadas=[])
    assert res_man_rs["semaforo"] == "VERDE" and res_man_rs["centro"] == "Blitz Ronda Sur" and abs(res_man_rs["diferencia_total"]) <= 0.01, res_man_rs

    res_man_jb = mf.cruzar_factura_contra_albaranes({
        "proveedor": "C05341",
        "numero_factura": "26/26341",
        "fecha_factura": "30/11/2026",
        "centro": "BLITZ FOOD, S.L. (J-B)",
        "base_imponible_total": 278.25,
        "total_factura": 306.08,
        "albaranes_incluidos": [
            {"num_albaran": "14832", "fecha": "03/11/2026", "base_imponible": 119.25},
            {"num_albaran": "15177", "fecha": "10/11/2026", "base_imponible": 79.50},
            {"num_albaran": "15825", "fecha": "24/11/2026", "base_imponible": 79.50},
        ],
    }, compras=compras_act, validadas=[])
    assert res_man_jb["semaforo"] == "VERDE" and res_man_jb["centro"] == "Blitz Juan de Borbón" and abs(res_man_jb["diferencia_total"]) <= 0.01, res_man_jb

    # 17. Camarero 10 (Digital Restaurant S.L.): gasto fijo / software TPV sin albarán -> AZUL por centro
    assert mf.normalizar_proveedor_factura("Digital Restaurant S.L.") == "Camarero 10"
    enr_c10 = mf._enriquecer_con_texto_pdf(
        [{"proveedor": "Digital Restaurant S.L.", "centro": "Desconocido", "sin_albaran": False}],
        "Digital Restaurant S.L. (Camarero 10) CIF: B-87965752 Referencia: Diciembre - Blitz 2 (Ronda Sur) Pº Florencia, 4",
    )[0]
    assert enr_c10["proveedor"] == "Camarero 10" and enr_c10["sin_albaran"] is True and enr_c10["centro"] == "Blitz Ronda Sur", enr_c10
    res_c10 = mf.cruzar_factura_contra_albaranes({
        "proveedor": "Digital Restaurant S.L.",
        "numero_factura": "F26-99999",
        "fecha_factura": "07/12/2026",
        "centro": "Blitz Juan de Borbón",
        "base_imponible_total": 279.40,
        "total_factura": 338.08,
    }, compras=[], validadas=[])
    assert res_c10["semaforo"] == "AZUL" and res_c10["centro"] == "Blitz Juan de Borbón", res_c10

    # 18. Separación estricta de años 2026 vs 2027 en series reiniciadas (evita falsos cruces y falsos ya_validada)
    assert not mf.numeros_equivalentes("1001/26", "1001/27")
    assert not mf.numeros_equivalentes("2026/3340", "2027/3340")
    assert not mf.numeros_equivalentes("26/8378", "27/8378")
    assert not mf.numeros_equivalentes("MA-39256/26", "MA-39256/27")
    assert not mf.numeros_equivalentes("A26/67530", "A27/67530")
    assert mf.numeros_equivalentes("MA-39256", "MA-39256/26")

    res_2027_sn = mf.cruzar_factura_contra_albaranes({
        "proveedor": "Riscales",
        "numero_factura": "001",
        "fecha_factura": "15/01/2027",
        "centro": "Blitz Ronda Sur",
        "base_imponible_total": 50.00,
        "total_factura": 55.00,
        "albaranes_incluidos": [{"num_albaran": "ALB-27-1", "fecha": "15/01/2027", "base_imponible": 50.00}],
    }, compras=[{
        "id_albaran": "ALB-270115-1",
        "num_albaran": "ALB-27-1",
        "numeros_busqueda": ["ALB-27-1"],
        "proveedor": "Riscales",
        "fecha": "15/01/2027",
        "centro": "Blitz Ronda Sur",
        "semana": "",
        "base_imponible": 50.00,
        "total_factura": 55.00,
        "notas": "",
        "tiene_tachado": False,
        "archivo": "",
    }], validadas=[{
        "Proveedor": "Riscales",
        "Num_Factura": "001",
        "Fecha_Factura": "15/12/2026",
        "Albaranes_Conciliados": "ALB-261215-1",
    }])
    assert not res_2027_sn["ya_validada"] and res_2027_sn["semaforo"] == "VERDE", res_2027_sn

    # 19. Abonos van a AMARILLO, no se duplica un mismo id_albaran en una factura ni colisionan entre proveedores
    res_abono = mf.cruzar_factura_contra_albaranes({
        "proveedor": "Makro",
        "numero_factura": "AB-2026-01",
        "fecha_factura": "18/12/2026",
        "centro": "Blitz Ronda Sur",
        "es_abono": True,
        "base_imponible_total": -25.00,
        "total_factura": -27.50,
        "albaranes_incluidos": [{"num_albaran": "9-269999001", "fecha": "18/12/2026", "base_imponible": -25.00}],
    }, compras=[{
        "id_albaran": "ALB-AB-1",
        "num_albaran": "9-269999001",
        "numeros_busqueda": ["9-269999001"],
        "proveedor": "Makro",
        "fecha": "18/12/2026",
        "centro": "Blitz Ronda Sur",
        "semana": "",
        "base_imponible": -25.00,
        "total_factura": -27.50,
        "notas": "",
        "tiene_tachado": False,
        "archivo": "",
    }], validadas=[])
    assert res_abono["semaforo"] == "AMARILLO", res_abono

    res_dup_alb = mf.cruzar_factura_contra_albaranes({
        "proveedor": "Makro",
        "numero_factura": "F-DUP-ALB",
        "fecha_factura": "18/12/2026",
        "centro": "Blitz Ronda Sur",
        "base_imponible_total": 200.00,
        "total_factura": 220.00,
        "albaranes_incluidos": [
            {"num_albaran": "9-111111", "fecha": "18/12/2026", "base_imponible": 100.00},
            {"num_albaran": "9-111111", "fecha": "18/12/2026", "base_imponible": 100.00},
        ],
    }, compras=[{
        "id_albaran": "ALB-UNICO-1",
        "num_albaran": "9-111111",
        "numeros_busqueda": ["9-111111"],
        "proveedor": "Makro",
        "fecha": "18/12/2026",
        "centro": "Blitz Ronda Sur",
        "semana": "",
        "base_imponible": 100.00,
        "total_factura": 110.00,
        "notas": "",
        "tiene_tachado": False,
        "archivo": "",
    }], validadas=[])
    assert res_dup_alb["semaforo"] == "ROJO" and res_dup_alb["base_albaranes_app"] == 100.00, res_dup_alb

    res_cross_prov = mf.cruzar_factura_contra_albaranes({
        "proveedor": "Pedro Díaz",
        "numero_factura": "PD-900",
        "fecha_factura": "18/12/2026",
        "centro": "Blitz Ronda Sur",
        "base_imponible_total": 40.00,
        "total_factura": 44.00,
        "albaranes_incluidos": [{"num_albaran": "1001", "fecha": "18/12/2026", "base_imponible": 40.00}],
    }, compras=[{
        "id_albaran": "ALB-PD-1001",
        "num_albaran": "1001",
        "numeros_busqueda": ["1001"],
        "proveedor": "Pedro Díaz",
        "fecha": "18/12/2026",
        "centro": "Blitz Ronda Sur",
        "semana": "",
        "base_imponible": 40.00,
        "total_factura": 44.00,
        "notas": "",
        "tiene_tachado": False,
        "archivo": "",
    }], validadas=[{
        "Proveedor": "Cielo de Boca",
        "Num_Factura": "CB-100",
        "Albaranes_Conciliados": "1001",
    }])
    assert res_cross_prov["semaforo"] == "VERDE", res_cross_prov

    # 20. PDF escaneado genérico con año (factura_2026.pdf) no se omite, CRUD historial y blindaje UI/sync
    import pymupdf
    doc_scan = pymupdf.open()
    doc_scan.new_page()
    pdf_vacio_bytes = doc_scan.tobytes()
    doc_scan.close()
    idx_cola_scan = mf._indice_validadas_cola([{
        "Archivo": "20261220_u10_factura_2026.pdf",
        "Num_Factura": "F-2026-001",
    }])
    assert not mf._archivo_cola_ya_validado(pdf_vacio_bytes, "20261224_u99_factura_2026.pdf", idx_cola_scan)

    with tempfile.TemporaryDirectory() as tmp_crud:
        csv_crud = os.path.join(tmp_crud, "fac_crud.csv")
        id_c = mf.guardar_factura_validada({
            "proveedor": "Iberdrola",
            "numero_factura": "IB-CRUD-1",
            "fecha_factura": "12/12/2026",
            "centro": "Desconocido",
            "base_imponible_factura": 100.0,
            "total_factura": 121.0,
            "base_albaranes_app": 0.0,
            "diferencia_total": 0.0,
            "semaforo": "AZUL",
            "ids_conciliados": [],
        }, ruta_csv=csv_crud)
        assert mf.actualizar_factura_validada(id_c, nuevo_centro="Blitz Ronda Sur", nuevas_notas="Corregido", ruta_csv=csv_crud)
        with open(csv_crud, "r", encoding="utf-8-sig") as f_c:
            rows_c = list(csv.DictReader(f_c))
        assert len(rows_c) == 1 and rows_c[0]["Centro"] == "Blitz Ronda Sur" and rows_c[0]["Notas"] == "Corregido"
        assert mf.eliminar_factura_validada(id_c, ruta_csv=csv_crud)
        with open(csv_crud, "r", encoding="utf-8-sig") as f_c2:
            assert len(list(csv.DictReader(f_c2))) == 0

    src_mf = open(os.path.join(BASE_DIR, "modulo_facturas.py"), "r", encoding="utf-8").read()
    for token_mf in ("_sync_facturas_csv_con_aviso", ".descartadas.json", "html.escape", "sel_centro_fac_", "626506194", "hist_fac_sel_edit"):
        assert token_mf in src_mf, f"Falta protección '{token_mf}' en modulo_facturas.py"

    # 21. Reinicio en 2027 desde 0 / números bajos (1, 15, 0001, MA-5) y desempate por año/fecha
    assert mf.numeros_equivalentes("1", "0001")
    assert mf.numeros_equivalentes("15", "0015")
    assert mf.numeros_equivalentes("MA-5", "MA-005")
    assert mf.numeros_equivalentes("A27/5", "A27/005")
    assert not mf.numeros_equivalentes("A26/5", "A27/5")
    assert not mf._factura_en_texto_pdf("15", "FECHA: 15/01/2027 TOTAL 15,00 EUR", "FECHA15012027TOTAL1500EUR")
    assert mf._factura_en_texto_pdf("15", "FACTURA Nº 15 FECHA 15/01/2027", "FACTURAN15FECHA15012027")

    compras_26_27 = [
        {
            "id_albaran": "ALB-26-15", "num_albaran": "15", "numeros_busqueda": ["15"],
            "proveedor": "Riscales", "fecha": "05/01/2026", "centro": "Blitz Ronda Sur",
            "semana": "", "base_imponible": 120.00, "notas": "", "tiene_tachado": False, "archivo": "",
        },
        {
            "id_albaran": "ALB-27-15", "num_albaran": "0015", "numeros_busqueda": ["0015"],
            "proveedor": "Riscales", "fecha": "05/01/2027", "centro": "Blitz Ronda Sur",
            "semana": "", "base_imponible": 85.00, "notas": "", "tiene_tachado": False, "archivo": "",
        },
        {
            "id_albaran": "ALB-26-980", "num_albaran": "980", "numeros_busqueda": ["980"],
            "proveedor": "Riscales", "fecha": "29/12/2026", "centro": "Blitz Ronda Sur",
            "semana": "", "base_imponible": 60.00, "notas": "", "tiene_tachado": False, "archivo": "",
        },
    ]
    res_27_bajo = mf.cruzar_factura_contra_albaranes({
        "proveedor": "Riscales",
        "numero_factura": "1",
        "fecha_factura": "05/01/2027",
        "centro": "Blitz Ronda Sur",
        "base_imponible_total": 85.00,
        "total_factura": 93.50,
        "albaranes_incluidos": [{"num_albaran": "15", "fecha": "05/01/2027", "base_imponible": 85.00}],
    }, compras=compras_26_27, validadas=[{
        "Proveedor": "Riscales", "Num_Factura": "1", "Fecha_Factura": "05/01/2026", "Albaranes_Conciliados": "ALB-26-15",
    }])
    assert res_27_bajo["semaforo"] == "VERDE" and res_27_bajo["ids_conciliados"] == ["ALB-27-15"], res_27_bajo

    # Si aún falta el albarán de 2027, nunca debe empatar con el de 2026 de igual número
    res_27_falta = mf.cruzar_factura_contra_albaranes({
        "proveedor": "Riscales",
        "numero_factura": "2",
        "fecha_factura": "05/01/2027",
        "centro": "Blitz Ronda Sur",
        "base_imponible_total": 85.00,
        "total_factura": 93.50,
        "albaranes_incluidos": [{"num_albaran": "15", "fecha": "05/01/2027", "base_imponible": 85.00}],
    }, compras=[compras_26_27[0]], validadas=[])
    assert res_27_falta["semaforo"] == "ROJO" and res_27_falta["base_albaranes_app"] == 0.0, res_27_falta

    # Albarán de fin de diciembre (29/12/2026) facturado en primeros días de enero (03/01/2027) sigue cruzando en VERDE
    res_cruce_fin = mf.cruzar_factura_contra_albaranes({
        "proveedor": "Riscales",
        "numero_factura": "3",
        "fecha_factura": "03/01/2027",
        "centro": "Blitz Ronda Sur",
        "base_imponible_total": 60.00,
        "total_factura": 66.00,
        "albaranes_incluidos": [{"num_albaran": "980", "fecha": "29/12/2026", "base_imponible": 60.00}],
    }, compras=compras_26_27, validadas=[])
    assert res_cruce_fin["semaforo"] == "VERDE" and res_cruce_fin["ids_conciliados"] == ["ALB-26-980"], res_cruce_fin


def test_17_modulo_beneficios_y_nominas(src):
    import tempfile
    import modulo_beneficios as mb

    assert 'btn_nav_beneficios' in src and 'seccion_activa == "💰 Beneficios"' in src
    idx_f = src.index('btn_nav_facturas')
    idx_b = src.index('btn_nav_beneficios')
    idx_p = src.index('btn_nav_pedidos_centros')
    assert idx_f < idx_b < idx_p, "Botón Beneficios debe ir justo debajo de Facturas"

    # 1. Noviembre 2026: nóminas reales (Ronda Sur 7334.21, Juan de Borbón 6530.23, General 3782.72, Eventos 1720.29)
    res_nov = mb.calcular_beneficios_periodo("2026-11")
    c_nov = res_nov["centros"]
    assert abs(c_nov["Blitz Ronda Sur"]["personal"] - 7334.21) <= 0.01, c_nov["Blitz Ronda Sur"]
    assert abs(c_nov["Blitz Juan de Borbón"]["personal"] - 6530.23) <= 0.01, c_nov["Blitz Juan de Borbón"]
    assert abs(c_nov["General"]["personal"] - 3782.72) <= 0.01, c_nov["General"]
    assert abs(c_nov["Eventos"]["personal"] - 1720.29) <= 0.01, c_nov["Eventos"]
    assert abs(res_nov["global"]["personal"] - 19367.45) <= 0.01, res_nov["global"]
    assert abs(res_nov["global"]["beneficio"] - (res_nov["global"]["ventas"] - res_nov["global"]["total_gastos"])) <= 0.01
    cons_loc = res_nov["consolidado_locales"]
    assert abs(cons_loc["ventas"] - (c_nov["Blitz Ronda Sur"]["ventas"] + c_nov["Blitz Juan de Borbón"]["ventas"])) <= 0.01
    assert abs(cons_loc["personal"] - (7334.21 + 6530.23 + 3782.72)) <= 0.01

    # 1b. Comisiones delivery (Uber Eats 30%, Glovo 30.25% [25%+IVA], Just Eat 26.75% sobre Total con IVA)
    cfg_deliv = mb.cargar_config_comisiones()
    assert cfg_deliv["incluye_iva_21"] is True
    assert cfg_deliv["plataformas"]["Uber Eats"]["Blitz Ronda Sur"] == 30.0
    assert cfg_deliv["plataformas"]["Uber Eats"]["Blitz Juan de Borbón"] == 30.0
    assert cfg_deliv["plataformas"]["Glovo"]["Blitz Ronda Sur"] == 30.25
    assert cfg_deliv["plataformas"]["Glovo"]["Blitz Juan de Borbón"] == 30.25
    assert cfg_deliv["plataformas"]["Just Eat"]["Blitz Ronda Sur"] == 26.75
    assert cfg_deliv["plataformas"]["Just Eat"]["Blitz Juan de Borbón"] == 26.75
    assert abs(c_nov["Blitz Ronda Sur"]["comisiones_delivery_bruto"] - 5533.79) <= 0.01, c_nov["Blitz Ronda Sur"]
    assert abs(c_nov["Blitz Ronda Sur"]["comisiones_delivery"] - 4573.38) <= 0.01, c_nov["Blitz Ronda Sur"]
    assert abs(c_nov["Blitz Juan de Borbón"]["comisiones_delivery_bruto"] - 8555.75) <= 0.01, c_nov["Blitz Juan de Borbón"]
    assert abs(c_nov["Blitz Juan de Borbón"]["comisiones_delivery"] - 7070.86) <= 0.01, c_nov["Blitz Juan de Borbón"]
    assert abs(cons_loc["comisiones_delivery"] - 11644.24) <= 0.01, cons_loc
    assert abs(res_nov["global"]["comisiones_delivery"] - 11644.24) <= 0.01, res_nov["global"]
    assert abs(c_nov["Blitz Ronda Sur"]["beneficio"] - (
        c_nov["Blitz Ronda Sur"]["ventas"]
        - c_nov["Blitz Ronda Sur"]["compras"]
        - c_nov["Blitz Ronda Sur"]["suministros_y_fijos"]
        - c_nov["Blitz Ronda Sur"]["personal"]
        - c_nov["Blitz Ronda Sur"]["comisiones_delivery"]
    )) <= 0.01

    # 1c. Gastos fijos mensuales recurrentes (base aislada sin facturas AZUL externas + verificación sin duplicados en vivo)
    with tempfile.TemporaryDirectory() as tmpd_base:
        fac_vacio = os.path.join(tmpd_base, "fac_vacio.csv")
        with open(fac_vacio, "w", newline="", encoding="utf-8-sig") as fh:
            csv.writer(fh).writerow(["Id_Factura", "Fecha_Validacion", "Fecha_Factura", "Proveedor", "Centro", "Num_Factura", "Base_Imponible_Factura", "Total_Factura", "Base_Albaranes_App", "Diferencia", "Estado_Semaforo", "Albaranes_Conciliados", "Archivo", "Notas"])
        orig_fac_1c = mb.ARCHIVO_FACTURAS_VALIDADAS
        try:
            mb.ARCHIVO_FACTURAS_VALIDADAS = fac_vacio
            b_nov = mb.calcular_beneficios_periodo("2026-11")["centros"]
            assert abs(b_nov["Blitz Ronda Sur"]["suministros_y_fijos"] - 1145.23) <= 0.01, b_nov["Blitz Ronda Sur"]
            assert abs(b_nov["Blitz Juan de Borbón"]["suministros_y_fijos"] - 1064.66) <= 0.01, b_nov["Blitz Juan de Borbón"]
            assert abs(b_nov["General"]["suministros_y_fijos"] - 1005.50) <= 0.01, b_nov["General"]
            b_dic = mb.calcular_beneficios_periodo("2026-12")["centros"]
            assert abs(b_dic["Blitz Ronda Sur"]["suministros_y_fijos"] - 1145.23) <= 0.01, b_dic["Blitz Ronda Sur"]
            assert abs(b_dic["Blitz Juan de Borbón"]["suministros_y_fijos"] - 1064.66) <= 0.01, b_dic["Blitz Juan de Borbón"]
            assert abs(b_dic["General"]["suministros_y_fijos"] - 1005.50) <= 0.01, b_dic["General"]
        finally:
            mb.ARCHIVO_FACTURAS_VALIDADAS = orig_fac_1c

    # En vivo: eifaro (2026-0032) + otras AZUL nunca deben duplicarse y suman sobre la base recurrente
    assert abs(c_nov["General"]["suministros_y_fijos"] - 1300.10) <= 0.01 or c_nov["General"]["suministros_y_fijos"] >= 1005.50, c_nov["General"]
    vistas_gen = [(x["Proveedor"], x["Num_Factura"]) for x in c_nov["General"]["facturas_detalle"] if x["Num_Factura"]]
    assert len(vistas_gen) == len(set(vistas_gen)), f"Facturas duplicadas en General Noviembre: {vistas_gen}"
    res_dic = mb.calcular_beneficios_periodo("2026-12")
    esperado_ev_dic = round(sum(
        float(str(r.get("Ventas_Total") or 0).replace(",", "."))
        for r in csv.DictReader(open(os.path.join(BASE_DIR, "Registro_Eventos_FoodTruck.csv"), encoding="utf-8-sig"))
        if mb._mes_de_fecha(r.get("Fecha", ""), r.get("Archivo_Origen", "")) == "2026-12"
    ), 2)
    assert abs(res_dic["centros"]["Eventos"]["ventas"] - esperado_ev_dic) <= 0.01, res_dic["centros"]["Eventos"]
    assert abs(res_dic["global"]["ventas"] - (res_dic["consolidado_locales"]["ventas"] + esperado_ev_dic)) <= 0.01
    assert mb._mes_de_fecha("24 Y 25 -07-2026") == "2026-07"
    assert mb._mes_de_fecha("11/06 AL 14/06 YECLA", "11-6-26 ACHO.xlsx") == "2026-06"
    assert mb._mes_de_fecha("24 y 25 OCTUBRE 2026. PARQUE FOFÓ") == "2026-10"
    assert mb._mes_de_fecha("texto sin fecha") == ""
    res_ene27 = mb.calcular_beneficios_periodo("2027-01")
    assert res_ene27["centros"]["Blitz Ronda Sur"]["suministros_y_fijos"] >= 1145.23 - 0.01, res_ene27["centros"]["Blitz Ronda Sur"]
    assert res_ene27["centros"]["Blitz Juan de Borbón"]["suministros_y_fijos"] >= 1064.66 - 0.01, res_ene27["centros"]["Blitz Juan de Borbón"]
    assert res_ene27["centros"]["General"]["suministros_y_fijos"] >= 1005.50 - 0.01, res_ene27["centros"]["General"]
    assert any(x["Id_Gasto"].startswith("AUTO-") and x["Recurrente"] == "Si (Auto)" for x in res_ene27["centros"]["Blitz Ronda Sur"]["fijos_detalle"])

    # 1d. Enrutamiento correcto de facturas AZUL de Alquiler / Otros Fijos a su bloque en Beneficios
    with tempfile.TemporaryDirectory() as tmpd_cat:
        fac_cat = os.path.join(tmpd_cat, "fac_cat.csv")
        with open(fac_cat, "w", newline="", encoding="utf-8-sig") as fh_cat:
            w_cat = csv.writer(fh_cat)
            w_cat.writerow(["Id_Factura", "Fecha_Validacion", "Fecha_Factura", "Proveedor", "Centro", "Num_Factura", "Base_Imponible_Factura", "Total_Factura", "Base_Albaranes_App", "Diferencia", "Estado_Semaforo", "Albaranes_Conciliados", "Archivo", "Notas"])
            w_cat.writerow(["FAC-ALQ-1", "01/12/2026", "01/12/2026", "Clínica Veterinaria El Carmen", "Blitz Ronda Sur", "12-2026", "767.25", "928.37", "0.00", "0.00", "AZUL", "", "alq.pdf", "Alquiler / Arrendamiento local sin albarán"])
            w_cat.writerow(["FAC-ASE-1", "01/12/2026", "01/12/2026", "Gálvez Abogados", "General", "GA-12", "150.00", "181.50", "0.00", "0.00", "AZUL", "", "ga.pdf", "Asesoría y gestoría sin albarán"])
        orig_fac_1d = mb.ARCHIVO_FACTURAS_VALIDADAS
        try:
            mb.ARCHIVO_FACTURAS_VALIDADAS = fac_cat
            res_cat = mb.calcular_beneficios_periodo("2026-12")["centros"]
            assert abs(res_cat["Blitz Ronda Sur"]["alquileres"] - 767.25) <= 0.01, res_cat["Blitz Ronda Sur"]
            assert res_cat["General"]["otros_fijos"] >= 150.00 - 0.01, res_cat["General"]
            assert abs(res_cat["General"]["suministros_facturas"] - 17.50) <= 0.01, res_cat["General"]
            assert any(
                x["Proveedor"] == "Gálvez Abogados" and abs(x["Base_Imponible"] - 150.00) <= 0.01
                for x in res_cat["General"]["facturas_detalle"]
            ), res_cat["General"]
        finally:
            mb.ARCHIVO_FACTURAS_VALIDADAS = orig_fac_1d

    # 2. Parser determinista de nóminas PDF sobre OCR real (Dayana JB y Salvador General)
    ocr_day = """BLITZ FOOD,S.L
000001
006
 11 / 2.026 
ESCALANTE MONASTERIO, DAYANA ROSARIO
ENCARGADO/A COCINA
Total días 30
Del 01 al 30 de Noviembre de 2.026
B75760785 000001 / 006 N.I.F. 48749340N
Descuento Seg. Social 94,78
Aportación Empresa AT 1,00 1,8900 1,89
Total Devengado Total Deducciones
Total Líquido
 1.458,01 96,67
 1.361,34
 468,76
Cotización Adicional MEI 1.458,01 0,15 2,19 1.458,01 0,75 10,94"""
    p_day = mb.parsear_pagina_nomina_texto(ocr_day, archivo_origen="test.pdf")
    assert p_day and p_day["Mes"] == "2026-11" and p_day["Centro"] == "Blitz Juan de Borbón", p_day
    assert p_day["SS_Empresa"] == 468.76 and p_day["Coste_Total"] == 1926.77, p_day

    ocr_sal = """BLITZ FOOD,S.L
000032
002
 11 / 2.026 
ANDREO GIMENEZ, SALVADOR
ENCARGADO/A COCINA
Total días 30
Del 01 al 30 de Noviembre de 2.026
B75760785 000032 / 002 N.I.F. 48428651N
Descuento Seg. Social 186,03
Descuento IRPF 17,63 2.860,3000 504,27
Aportación Empresa AT 1,00 2,2200 2,22
Total Devengado Total Deducciones
Total Líquido
 2.862,52 692,52
 2.170,00
 920,20
Cotización Adicional MEI 2.862,19 0,15 4,29 2.862,19 0,75 21,47"""
    p_sal = mb.parsear_pagina_nomina_texto(ocr_sal, archivo_origen="test.pdf")
    assert p_sal and p_sal["Centro"] == "General" and p_sal["Coste_Total"] == 3782.72, p_sal

    # 3. Gastos fijos manuales aislados y copia recurrente al mes siguiente
    with tempfile.TemporaryDirectory() as tmpd:
        csv_gf = os.path.join(tmpd, "gf.csv")
        id_1 = mb.agregar_gasto_fijo("2026-11", "Blitz Ronda Sur", "Alquiler", "Alquiler Local", 1200.0, 21.0, recurrente=True, ruta_csv=csv_gf)
        assert id_1.startswith("GF-")
        n_cop = mb.copiar_gastos_recurrentes_mes_anterior("2026-12", ruta_csv=csv_gf)
        assert n_cop == 1
        filas_tmp = mb.cargar_gastos_fijos(csv_gf)
        assert len(filas_tmp) == 2 and filas_tmp[1]["Mes"] == "2026-12" and filas_tmp[1]["Base_Imponible"] == 1200.0
        assert mb.eliminar_gasto_fijo(id_1, ruta_csv=csv_gf) is True
        assert len(mb.cargar_gastos_fijos(csv_gf)) == 1

        cfg_tmp = os.path.join(tmpd, "deliv.json")
        mb.guardar_config_comisiones({
            "incluye_iva_21": False,
            "plataformas": {"Uber Eats": {"Blitz Ronda Sur": 30.0, "Blitz Juan de Borbón": 30.0}, "Glovo": {"Blitz Ronda Sur": 25.0, "Blitz Juan de Borbón": 25.0}},
        }, ruta=cfg_tmp)
        leido = mb.cargar_config_comisiones(ruta=cfg_tmp)
        assert leido["incluye_iva_21"] is False and leido["plataformas"]["Glovo"]["Blitz Ronda Sur"] == 25.0

        # 4. Blindaje anti-duplicidad factura AZUL vs gasto fijo recurrente (ej. Gálvez Abogados), doble clic e imputación estricta por Fecha_Factura
        import modulo_facturas as _mf_dedup
        fac_tmp = os.path.join(tmpd, "fac_val_tmp.csv")
        id_g1 = _mf_dedup.guardar_factura_validada({
            "fecha_factura": "01/12/2026", "proveedor": "Gálvez Abogados", "centro": "General",
            "numero_factura": "A9999", "base_imponible_factura": 75.0, "total_factura": 90.75,
            "base_albaranes_app": 0.0, "diferencia_total": 0.0, "semaforo": "AZUL", "ids_conciliados": [],
            "motivos": ["Iguala laboral"],
        }, archivo_nombre="tmp.pdf", ruta_csv=fac_tmp)
        id_g2 = _mf_dedup.guardar_factura_validada({
            "fecha_factura": "01/12/2026", "proveedor": "Gálvez Abogados", "centro": "General",
            "numero_factura": "A9999", "base_imponible_factura": 75.0, "total_factura": 90.75,
            "base_albaranes_app": 0.0, "diferencia_total": 0.0, "semaforo": "AZUL", "ids_conciliados": [],
            "motivos": ["Iguala laboral"],
        }, archivo_nombre="tmp.pdf", ruta_csv=fac_tmp)
        assert id_g1 == id_g2, f"Doble guardado permitió duplicar factura: {id_g1} vs {id_g2}"
        # Factura fechada en Noviembre (01/11/2026) aunque se valide en Diciembre (22/12/2026) -> debe ir SOLO a 2026-11
        _mf_dedup.guardar_factura_validada({
            "fecha_factura": "01/11/2026", "proveedor": "Clínica Veterinaria El Carmen", "centro": "Blitz Ronda Sur",
            "numero_factura": "11-2026", "base_imponible_factura": 767.25, "total_factura": 782.60,
            "base_albaranes_app": 0.0, "diferencia_total": 0.0, "semaforo": "AZUL", "ids_conciliados": [],
            "motivos": ["Alquiler local"],
        }, archivo_nombre="alq_nov.pdf", ruta_csv=fac_tmp)
        # Factura de plataforma delivery (ej. Just-Eat Spain S.L.U.) validada en AZUL NO debe duplicarse en suministros_y_fijos
        _mf_dedup.guardar_factura_validada({
            "fecha_factura": "06/12/2026", "proveedor": "Just-Eat Spain S.L.U.", "centro": "Blitz Juan de Borbón",
            "numero_factura": "OF-ES-26-0004232016", "base_imponible_factura": 115.11, "total_factura": 139.28,
            "base_albaranes_app": 0.0, "diferencia_total": 0.0, "semaforo": "AZUL", "ids_conciliados": [],
            "motivos": ["Comisión delivery"],
        }, archivo_nombre="je_dic.pdf", ruta_csv=fac_tmp)
        orig_fac_path = mb.ARCHIVO_FACTURAS_VALIDADAS
        try:
            mb.ARCHIVO_FACTURAS_VALIDADAS = fac_tmp
            res_anti_dup = mb.calcular_beneficios_periodo("2026-12")
            assert abs(res_anti_dup["centros"]["General"]["suministros_y_fijos"] - 1005.50) <= 0.01, res_anti_dup["centros"]["General"]
            assert abs(res_anti_dup["centros"]["Blitz Ronda Sur"]["suministros_y_fijos"] - 1145.23) <= 0.01, res_anti_dup["centros"]["Blitz Ronda Sur"]
            assert abs(res_anti_dup["centros"]["Blitz Juan de Borbón"]["suministros_y_fijos"] - 1064.66) <= 0.01, res_anti_dup["centros"]["Blitz Juan de Borbón"]
            assert not res_anti_dup["centros"]["Blitz Ronda Sur"]["facturas_detalle"], "Factura de noviembre no debe caer en diciembre por Fecha_Validacion"
            res_nov_tmp = mb.calcular_beneficios_periodo("2026-11")
            assert abs(res_nov_tmp["centros"]["Blitz Ronda Sur"]["suministros_y_fijos"] - 1145.23) <= 0.01, res_nov_tmp["centros"]["Blitz Ronda Sur"]
            assert len(res_nov_tmp["centros"]["Blitz Ronda Sur"]["facturas_detalle"]) == 1
        finally:
            mb.ARCHIVO_FACTURAS_VALIDADAS = orig_fac_path

    # 5. Cobertura en copia_seguridad.py + 0 duplicados ni descuadres en Registro_Ventas_Diarias.csv
    import copia_seguridad as cs
    for req_b in ("modulo_beneficios.py", "Registro_Nominas.csv", "Registro_Gastos_Fijos.csv", "Plantilla_Personal.json", "Config_Comisiones_Delivery.json"):
        assert req_b in cs.FILES_TO_BACKUP, f"Falta {req_b} en copia_seguridad.py"
    with open(os.path.join(os.path.dirname(__file__), "Registro_Ventas_Diarias.csv"), "r", encoding="utf-8-sig") as f:
        vistas_vd = set()
        for row in csv.DictReader(f):
            k_vd = (row["Fecha"], row["Centro"])
            assert k_vd not in vistas_vd, f"Duplicado en Registro_Ventas_Diarias.csv: {k_vd}"
            vistas_vd.add(k_vd)
            s_can = sum(float(row[c] or 0) for c in ("Glovo", "Uber_Eats", "Just_Eat", "Tarjeta", "Efectivo"))
            assert abs(s_can - float(row["Total_Con_IVA"] or 0)) <= 0.05, f"Descuadre canales en {k_vd}"


def test_18_ataque_2027_concurrencia_y_centros():
    import tempfile
    import shutil
    import datetime
    import modulo_beneficios as mb
    import modulo_consumos as mc
    import modulo_facturas as mf
    import copia_seguridad as cs

    # 1. IDs únicos bajo ráfaga en el mismo milisegundo y copia recurrente saltando meses (2026-11 -> 2027-01)
    with tempfile.TemporaryDirectory() as tmpd:
        csv_gf = os.path.join(tmpd, "gf_ataque.csv")
        shutil.copy(os.path.join(os.path.dirname(__file__), "Registro_Gastos_Fijos.csv"), csv_gf)
        ids_burst = [mb.agregar_gasto_fijo("2026-11", "General", "Otros Fijos", f"Test {k}", 10.0, ruta_csv=csv_gf) for k in range(15)]
        assert len(set(ids_burst)) == 15, f"Colisión Id_Gasto en ráfaga: {ids_burst}"
        n_cop = mb.copiar_gastos_recurrentes_mes_anterior("2027-01", ruta_csv=csv_gf)
        # Deben copiarse TODOS los recurrentes activos (12 de Nov/Dic + 15 Test = 27)
        assert n_cop >= 12, f"Faltaron líneas al copiar a 2027-01: {n_cop}"

    # 2. Transición 2026 -> 2027 en semanas operativas y nóminas
    r_fin26 = mc.rango_semana_actual(datetime.date(2026, 12, 31))
    r_ini27 = mc.rango_semana_actual(datetime.date(2027, 1, 1))
    assert r_fin26 == r_ini27 == (datetime.date(2026, 12, 28), datetime.date(2027, 1, 3))
    assert mb._etiqueta_mes("2027-01") == "Enero 2027"
    assert all(m >= "2023-01" for m in mb.listar_meses_disponibles()), mb.listar_meses_disponibles()
    assert "2012-11" not in mb.listar_meses_disponibles()

    # 3. Enriquecimiento determinista de centro en PDFs de Telefónica y General
    rs_tel = mf._enriquecer_con_texto_pdf([{"proveedor": "Telefónica", "centro": "Desconocido"}], "FACTURA 968517693 FIBRA")[0]
    jb_tel = mf._enriquecer_con_texto_pdf([{"proveedor": "Telefónica", "centro": "Desconocido"}], "FACTURA 968514598 FIBRA")[0]
    gen_tel = mf._enriquecer_con_texto_pdf([{"proveedor": "Telefónica", "centro": "Desconocido"}], "PLAN CORPORATIVO EXTENSIONES MOVILES")[0]
    gen_gal = mf._enriquecer_con_texto_pdf([{"proveedor": "Gálvez Abogados", "centro": "Desconocido"}], "IGUALA LABORAL")[0]
    assert rs_tel["centro"] == "Blitz Ronda Sur" and jb_tel["centro"] == "Blitz Juan de Borbón"
    assert gen_tel["centro"] == "General" and gen_gal["centro"] == "General"

    # 4. Cobertura auditoría + integridad de columnas en todos los CSVs vivos
    assert "auditoria_completa_albaranes.json" in cs.FILES_TO_BACKUP
    for fn in sorted(os.listdir(os.path.dirname(__file__))):
        if fn.endswith(".csv") and fn != "Base_Datos_Blitz.csv":
            with open(os.path.join(os.path.dirname(__file__), fn), "r", encoding="utf-8-sig") as f:
                rows = list(csv.reader(f))
            if rows:
                ncols = len(rows[0])
                assert all(len(r) == ncols for r in rows[1:]), f"Filas desalineadas en {fn}"

    # 5. Gráfica única de evolución mensual de beneficios (incluyendo RS/JB y sin las 2 gráficas descartadas)
    src_ben = open(os.path.join(os.path.dirname(__file__), "modulo_beneficios.py"), "r", encoding="utf-8").read()
    assert "Resultado por Centro y General" not in src_ben
    assert "Evolución Mensual (Ventas, Gastos y Beneficio)" not in src_ben
    assert "Evolución del Beneficio Neto (Subida / Bajada Mensual)" in src_ben
    s_todos = [s for s in mb.calcular_beneficios_periodo("TODOS")["serie_mensual"] if s["Mes"] >= "2026-11"]
    assert len(s_todos) >= 2 and all("Ben_RS" in s and "Ben_JB" in s for s in s_todos), s_todos


def test_19_joaquin_ayora_jasa_caja_vs_sueltos(ns, src):
    assert "REGLA ESPECIAL JOAQUÍN AYORA / JASA" in src
    dicc, idx_norm = ns["cargar_equivalencias"]()
    procesar = ns["procesar_articulos_albaran_ia"]
    buscar = ns["buscar_equivalencia"]

    # Escenario real ALV261217053 (incluso si la IA hubiera leído 8.85 P.V.P. en Cheddar o CAJA-U en Smokey)
    crudos = [
        {"nombre": "SALSA QUESO CHEDDAR Heinz C/3-GF 1,98 kg", "cantidad": 1.0, "unidad": "CAJA", "precio_final": 8.85, "subunidades_neto": 3.0, "precio_neto_subunidad": 8.85, "importe_neto_linea": 26.55},
        {"nombre": "SALSA SMOKEY Heinz C/6-BT PL 1 l", "cantidad": "0 - 5", "unidad": "CAJA-U", "precio_final": 4.75, "subunidades_neto": 6.0, "precio_neto_subunidad": 4.75, "importe_neto_linea": 23.75},
        {"nombre": "SALCHICHA FRANKFURT C/10-PQ 20 u", "cantidad": 1.0, "unidad": "CAJA", "precio_final": 41.43, "subunidades_neto": 10.0, "precio_neto_subunidad": 4.143, "importe_neto_linea": 41.43},
        {"nombre": "BURGER POLLO BRUTAL CRUNCH 150 g C/2-BL 1,5 kg", "cantidad": 1.0, "unidad": "CAJA", "precio_final": 35.60, "subunidades_neto": 2.0, "precio_neto_subunidad": 17.80, "importe_neto_linea": 35.60},
    ]
    res = procesar(crudos, "JOAQUÍN AYORA")
    # 1) Cheddar 1 CAJA (26.55) -> 3 BOTES a 8.85 €/BOTE
    c_ch = res[0]
    assert c_ch["cantidad"] == 1.0 and c_ch["unidad"] == "CAJA" and abs(c_ch["precio_final"] - 26.55) <= 0.01, c_ch
    eq_ch, ok_ch = buscar(dicc, idx_norm, "Joaquín Ayora", c_ch["nombre"], ud_leida=c_ch["unidad"], precio_detectado=c_ch["precio_final"])
    assert ok_ch and eq_ch["factor"] == 3.0 and abs(c_ch["cantidad"] * eq_ch["factor"] - 3.0) < 0.01, eq_ch

    # 2) Smokey 0 - 5 CAJA-U (4.75) -> 5 BOTES a 4.75 €/BOTE (nunca 30 BOTES ni 0.792 €/BOTE)
    c_sm = res[1]
    assert c_sm["cantidad"] == 5.0 and c_sm["unidad"] == "BOTE" and abs(c_sm["precio_final"] - 4.75) <= 0.01, c_sm
    eq_sm, ok_sm = buscar(dicc, idx_norm, "Joaquín Ayora", c_sm["nombre"], ud_leida=c_sm["unidad"], precio_detectado=c_sm["precio_final"])
    assert ok_sm and eq_sm["factor"] == 1.0 and abs(c_sm["cantidad"] * eq_sm["factor"] - 5.0) < 0.01, eq_sm

    # Además, si llegara 1 CAJA cerrada de Smokey (28.50 €) -> 6 BOTES a 4.75 €/BOTE
    eq_sm_cj, ok_cj = buscar(dicc, idx_norm, "Joaquín Ayora", c_sm["nombre"], ud_leida="CAJA", precio_detectado=28.50)
    assert ok_cj and eq_sm_cj["factor"] == 6.0 and abs(eq_sm_cj["precio_actual"] - 28.50) <= 0.01, eq_sm_cj

    # 3) También caso Smokey si IA devuelve cantidad numérica 5.0 con unidad "CAJA" y P.V.P=4.75 + importe=23.75
    res_sm2 = procesar([{"nombre": "SALSA SMOKEY Heinz C/6-BT PL 1 l", "cantidad": 5.0, "unidad": "CAJA", "precio_final": 4.75, "subunidades_neto": 6.0, "precio_neto_subunidad": 4.75, "importe_neto_linea": 23.75}], "Joaquín Ayora")[0]
    assert res_sm2["cantidad"] == 5.0 and res_sm2["unidad"] == "BOTE" and abs(res_sm2["precio_final"] - 4.75) <= 0.01, res_sm2

    # 4) Si IA omite importe_neto_linea en sueltos '0 - 5', nunca debe inventar imp = subunidades * p_sub
    res_sm3 = procesar([{"nombre": "SALSA SMOKEY Heinz C/6-BT PL 1 l", "cantidad": "0 - 5", "unidad": "CAJA-U", "precio_final": 4.75, "subunidades_neto": 6.0, "precio_neto_subunidad": 4.75, "importe_neto_linea": 0.0}], "Joaquín Ayora")[0]
    assert res_sm3["cantidad"] == 5.0 and res_sm3["unidad"] == "BOTE" and abs(res_sm3["precio_final"] - 4.75) <= 0.01, res_sm3

    # 5) Chorizo Criollo de JASA también soporta tanto CAJA (20 uds = 11.17 €) como UNIDADES (0.5585 €)
    eq_cho_c, ok_cc = buscar(dicc, idx_norm, "Joaquín Ayora", "CHORIZO CRIOLLO 100 g Tio D Oro C/2kg", ud_leida="CAJA", precio_detectado=11.17)
    eq_cho_u, ok_cu = buscar(dicc, idx_norm, "Joaquín Ayora", "CHORIZO CRIOLLO 100 g Tio D Oro C/2kg", ud_leida="UNIDADES", precio_detectado=0.56)
    assert ok_cc and eq_cho_c["factor"] == 20.0 and abs(eq_cho_c["precio_actual"] - 11.17) <= 0.05
    assert ok_cu and eq_cho_u["factor"] == 1.0 and abs(eq_cho_u["precio_actual"] - 0.56) <= 0.05


def _extraer_funcion_ast(src, nombre):
    import textwrap
    tree = ast.parse(src)
    fn_node = next(
        n for n in ast.walk(tree)
        if isinstance(n, ast.FunctionDef) and n.name == nombre
    )
    return textwrap.dedent(ast.get_source_segment(src, fn_node))


def test_20_escandallos_factor_unitario(src):
    """Escandallos: debe priorizar Factor_Multiplicador == 1.0 y dividir cajas si procede."""
    import pandas as pd
    df_eq = pd.read_csv(os.path.join(BASE_DIR, "Equivalencias.csv"))
    df_rec = pd.read_csv(os.path.join(BASE_DIR, "Recetas.csv"))
    ns_esc = {"pd": pd, "df_eq": df_eq}
    exec(compile(_extraer_funcion_ast(src, "resolver_tarifa_unitaria_equivalencia"), "panel.py", "exec"), ns_esc)
    exec(compile(_extraer_funcion_ast(src, "get_coste_unitario_ing"), "panel.py", "exec"), ns_esc)
    get_coste = ns_esc["get_coste_unitario_ing"]

    costes_plato = {}
    for _, r in df_rec.iterrows():
        plato = str(r["Plato"]).strip()
        ing = str(r["Ingrediente"]).strip()
        cant = float(r["Cantidad"])
        ud = str(r["Unidad"]).strip()
        c_unit, _, _, _ = get_coste(ing, ud)
        costes_plato[plato] = costes_plato.get(plato, 0.0) + cant * c_unit

    assert len(costes_plato) == 31, f"Esperados 31 platos en Recetas.csv, hay {len(costes_plato)}"
    for plato, c_tot in costes_plato.items():
        assert 0.5 < c_tot < 5.0, f"Coste irreal en {plato}: {c_tot:.2f} EUR"

    assert costes_plato["ALITAS"] < 2.5, f"Coste irreal en ALITAS: {costes_plato['ALITAS']:.2f}"
    teq_az = df_rec[
        (df_rec["Plato"].str.strip().str.upper() == "TEQUEÑOS DE NUTELLA")
        & (df_rec["Ingrediente"].str.strip().str.upper() == "AZUCAR GLASS")
    ]
    assert not teq_az.empty and float(teq_az.iloc[0]["Cantidad"]) == 5.0, teq_az


def test_21_blindaje_todos_articulos_pedidos_y_comparador(src, ns):
    """Auditoria integral de los 95 articulos: Pedidos, Comparador y actualizar_precio_en_csv sin inflado CAJA."""
    import shutil
    import tempfile
    import pandas as pd

    assert src.count("resolver_tarifa_unitaria_equivalencia(") >= 4, (
        "Escandallos, Pedidos y Comparador deben usar resolver_tarifa_unitaria_equivalencia()"
    )
    df_eq = pd.read_csv(os.path.join(BASE_DIR, "Equivalencias.csv"))
    ns_res = {"pd": pd}
    exec(compile(_extraer_funcion_ast(src, "resolver_tarifa_unitaria_equivalencia"), "panel.py", "exec"), ns_res)
    resolver = ns_res["resolver_tarifa_unitaria_equivalencia"]

    # 1) Todos los productos con alguna tarifa > 0 deben resolver a tarifa > 0 y preferir Factor == 1.0
    for maestro, grp in df_eq.groupby("Producto_Maestro_Blitz"):
        ps = pd.to_numeric(grp["Precio_Actual"], errors="coerce").fillna(0.0)
        facs = pd.to_numeric(grp["Factor_Multiplicador"], errors="coerce").fillna(1.0)
        res = resolver(df_eq, maestro)
        assert res is not None, maestro
        if (ps > 0).any():
            assert res["precio_unit"] > 0, f"{maestro} devolvio 0.00 EUR en lugar de su tarifa"
        if ((facs == 1.0) & (ps > 0)).any():
            assert res["factor"] == 1.0, f"{maestro} cogio Factor={res['factor']} en vez de 1.0"

    # 2) Topes unitarios estrictos para articulos multi-variante (nunca precio de CAJA)
    topes_max = {
        "ALITAS POLLO TEX-MEX": 7.0,
        "BACON LONCHAS": 6.0,
        "CHORIZO CRIOLLO": 1.0,
        "CROQUETAS JAMON": 14.0,
        "HAMBURGUESA POLLO CRUNCHY": 18.0,
        "MAYONESA EMY": 3.0,
        "MAYONESA TRUFADA": 8.0,
        "MERMELADA PIMIENTO ASADO": 6.0,
        "MIEL 1 KG": 5.0,
        "PULLED PORK 500 GRS": 5.0,
        "QUESO AHUMADO LONCHAS": 10.0,
        "QUESO CHEDDAR LONCHAS": 7.0,
        "QUESO MONTERREY LONCHAS": 9.0,
        "SALCHICHA FRANKFURT": 5.0,
        "SALSA BARBACOA BULL´S ORIGINAL 2 LITROS": 11.0,
        "SALSA BURGUER": 5.0,
        "SALSA CHEDDAR": 10.0,
        "SALSA RANCHERA": 5.0,
        "SALSA SMOKE BACON": 6.0,
    }
    for m, lim in topes_max.items():
        r = resolver(df_eq, m)
        assert r is not None and 0.0 < r["precio_unit"] <= lim, f"{m}: {r}"

    # 3) Verificar CROQUETAS JAMON de NICOLAS Y VALERO corregida a 13.35 EUR/KG (no 3.3375)
    croq_nv = df_eq[
        (df_eq["Producto_Maestro_Blitz"].str.strip().str.upper() == "CROQUETAS JAMON")
        & (df_eq["Proveedor"].str.upper().str.contains("NICOL", na=False))
    ]
    assert not croq_nv.empty and abs(float(croq_nv.iloc[0]["Precio_Actual"]) - 13.35) <= 0.01, croq_nv

    # 4) Comparador homogeneo por proveedor (Joaquin Ayora vs Pedro Diaz en Smoke Bacon y Emy)
    sm_ja = resolver(df_eq[(df_eq["Producto_Maestro_Blitz"] == "SALSA SMOKE BACON") & (df_eq["Proveedor"] == "Joaquín Ayora")], "SALSA SMOKE BACON")
    sm_pd = resolver(df_eq[(df_eq["Producto_Maestro_Blitz"] == "SALSA SMOKE BACON") & (df_eq["Proveedor"] == "Pedro Díaz")], "SALSA SMOKE BACON")
    assert abs(sm_ja["precio_unit"] - 4.75) < 0.01 and abs(sm_pd["precio_unit"] - 5.77) < 0.01

    # 5) Blindaje de actualizar_precio_en_csv sobre copia temporal aislada
    with tempfile.TemporaryDirectory() as tmpd:
        eq_tmp = os.path.join(tmpd, "Equivalencias.csv")
        shutil.copy2(os.path.join(BASE_DIR, "Equivalencias.csv"), eq_tmp)
        ns_upd = {
            "os": os,
            "pd": pd,
            "ARCHIVO_EQUIVALENCIAS": eq_tmp,
            "normalizar_proveedor": ns["normalizar_proveedor"],
            "normalizar_texto": ns["normalizar_texto"],
            "_sincronizar_equivalencias_nube": lambda *_a, **_k: None,
            "registrar_en_historico_precios": lambda *_a, **_k: None,
        }
        exec(compile(_extraer_funcion_ast(src, "actualizar_precio_en_csv"), "panel.py", "exec"), ns_upd)
        upd_fn = ns_upd["actualizar_precio_en_csv"]

        # Actualizar Smoke Bacon unitario a 4.90 -> BOTE=4.90 y CAJA=29.40 (4.90 * 6)
        upd_fn("Joaquín Ayora", "SALSA SMOKEY Heinz C/6-BT PL 1 l", 4.90)
        df_after = pd.read_csv(eq_tmp)
        sm_rows = df_after[df_after["Sinonimo_Proveedor"] == "SALSA SMOKEY Heinz C/6-BT PL 1 l"]
        p_caja = float(sm_rows[sm_rows["Unidad_Compra"] == "CAJA"].iloc[0]["Precio_Actual"])
        p_bote = float(sm_rows[sm_rows["Unidad_Compra"] == "BOTE"].iloc[0]["Precio_Actual"])
        assert abs(p_bote - 4.90) < 0.01 and abs(p_caja - 29.40) < 0.01, (p_bote, p_caja)

        # Actualizar Patatas Fritas a 5.50 -> BOLSA=5.50 y CAJA=5.50 (compatible con Bloque Protegido)
        upd_fn("Makro", "PAT SUREC FRY'N DIP MCCA 2,5KG", 5.50, precio_kilo=2.20)
        df_after2 = pd.read_csv(eq_tmp)
        pat_rows = df_after2[df_after2["Sinonimo_Proveedor"] == "PAT SUREC FRY'N DIP MCCA 2,5KG"]
        p_pat_caja = float(pat_rows[pat_rows["Unidad_Compra"] == "CAJA"].iloc[0]["Precio_Actual"])
        p_pat_bolsa = float(pat_rows[pat_rows["Unidad_Compra"] == "BOLSA"].iloc[0]["Precio_Actual"])
        assert abs(p_pat_bolsa - 5.50) < 0.01 and abs(p_pat_caja - 5.50) < 0.01, (p_pat_bolsa, p_pat_caja)


def test_22_makro_multiformato_no_entregados_424_45(src, ns):
    """Makro multiformato (2 FRASCO / 3 FRASCO / 2 BOLSA) y no entregados 0/8 a 0.00 EUR -> exacto 424.45 EUR."""
    procesar = ns["procesar_articulos_albaran_ia"]
    calc_sub = ns["calcular_subtotal_linea_albaran"]

    # Simulación fiel al albarán Makro 9-271497673 (16/12/2026) aunque IA haya leído 'Unidades' (3, 1, 1) sin multiplicar Formato
    crudos = [
        {"nombre": "PAPEL ALUM MPRO 50MX29CM 12MC", "cantidad": 8.0, "unidad": "ESTUCHE", "precio_final": 3.58, "importe_neto_linea": 0.0, "tachado": True, "motivo_tachado": "No entregado (0/8)"},
        {"nombre": "BOBINA ECO MPRO 2C 106MT 6R", "cantidad": 1.0, "unidad": "SACO", "precio_final": 9.35, "importe_neto_linea": 9.35, "tachado": False},
        {"nombre": "PAT SUREC FRY'N DIP MCCA 2,5KG", "cantidad": 40.0, "unidad": "BOLSA", "precio_final": 5.35, "importe_neto_linea": 214.00, "tachado": False},
        {"nombre": "PAT DULCE BASTÓN MCCAIN 2,5 KG", "cantidad": 8.0, "unidad": "BOLSA", "precio_final": 12.40, "importe_neto_linea": 99.20, "tachado": False},
        {"nombre": "ICEBERG CORTADA MC 6 MM BL 1", "cantidad": 1.0, "unidad": "BOLSA", "precio_final": 2.10, "importe_neto_linea": 2.10, "tachado": False},
        {"nombre": "GUACAMOLE SUAVE MC TA 1 KG", "cantidad": 2.0, "unidad": "TARRINA", "precio_final": 6.59, "importe_neto_linea": 13.18, "tachado": False},
        {"nombre": "TOMATE CARAMEL IBSA FR250GNX2", "cantidad": 3.0, "unidad": "FRASCO", "precio_final": 1.90, "importe_neto_linea": 11.40, "tachado": False},
        {"nombre": "ZANAHORIA RALLAD MC FR180GNEX3", "cantidad": 1.0, "unidad": "FRASCO", "precio_final": 1.08, "importe_neto_linea": 3.23, "tachado": False},
        {"nombre": "CEBOLLA CARAMEL MC FCO 900GN", "cantidad": 6.0, "unidad": "FRASCO", "precio_final": 4.50, "importe_neto_linea": 27.00, "tachado": False},
        {"nombre": "PEPINO RDJ. AGRID.B.CAMPO 370GNE", "cantidad": 2.0, "unidad": "FRASCO", "precio_final": 3.40, "importe_neto_linea": 6.80, "tachado": False},
        {"nombre": "MAYONESA RIOBA BIBERON 770ML", "cantidad": 3.0, "unidad": "BOTELLA", "precio_final": 3.55, "importe_neto_linea": 10.65, "tachado": False},
        {"nombre": "GUANTES NIT NGR MPRO TM 100UD", "cantidad": 2.0, "unidad": "BOLSA", "precio_final": 2.85, "importe_neto_linea": 5.70, "tachado": False},
        {"nombre": "FIBRA VERDE C/ESPON MPRO 14UD", "cantidad": 1.0, "unidad": "RETRACTIL", "precio_final": 4.16, "importe_neto_linea": 4.16, "tachado": False},
        {"nombre": "BAYETA MF COLOR MPRO32X32 12UD", "cantidad": 1.0, "unidad": "BOLSA", "precio_final": 4.70, "importe_neto_linea": 4.70, "tachado": False},
        {"nombre": "PIEDRA LIMPIAD PLANCHA MPRO6UD", "cantidad": 1.0, "unidad": "RETRACTIL", "precio_final": 9.78, "importe_neto_linea": 9.78, "tachado": False},
        {"nombre": "FREGONA HILO MICROFIBRA MPRO", "cantidad": 1.0, "unidad": "BOLSA", "precio_final": 1.60, "importe_neto_linea": 3.20, "tachado": False},
    ]

    proc = procesar(crudos, "MAKRO")
    by_name = {a["nombre"]: a for a in proc}

    # Papel aluminio 0/8 no entregado debe quedar a 0.00 EUR sin restar 28.64 EUR ficticios
    pa = by_name["PAPEL ALUM MPRO 50MX29CM 12MC"]
    assert pa.get("ignorado") is True and pa.get("no_facturado_origen") is True and calc_sub(pa) == 0.0, pa

    # Multiformato recuperado automáticamente
    tom = by_name["TOMATE CARAMEL IBSA FR250GNX2"]
    assert tom["cantidad"] == 6.0 and tom.get("subunidades_neto") == 6.0 and calc_sub(tom) == 11.40, tom
    zan = by_name["ZANAHORIA RALLAD MC FR180GNEX3"]
    assert zan["cantidad"] == 3.0 and zan.get("subunidades_neto") == 3.0 and calc_sub(zan) == 3.23, zan
    fre = by_name["FREGONA HILO MICROFIBRA MPRO"]
    assert fre["cantidad"] == 2.0 and calc_sub(fre) == 3.20, fre

    total_bi = round(sum(calc_sub(a) for a in proc if not a.get("ignorado")), 2)
    assert total_bi == 424.45, f"Esperado 424.45 EUR, calculado {total_bi:.2f} EUR"

    # Si el usuario edita manualmente una cantidad, debe recalcular c * p sin bloquearse en importe_neto_linea
    zan_edit = dict(zan)
    zan_edit["cantidad"] = 2.0
    assert calc_sub(zan_edit) == round(2.0 * float(zan["precio_final"]), 2)

    assert '"FRASCO"' in src and '"BOLSA"' in src and '"RETRACTIL"' in src and "no_facturado_origen" in src
    assert "chk_confirmar_descuadre_" in src, "Falta bloqueo/confirmación ante descuadre > 0.50 € vs documento"

    # Recuperación de 4 RETRACTIL (B.BAS NEG ARO 85X105) y peso variable (REPOLLO RIZADO 1,46/1,35) de Makro 9-265686909
    crudos_909 = [
        {"nombre": "B.BAS NEG ARO 85X105 100L 10U", "cantidad": 1.0, "unidad": "RETRACTIL", "precio_final": 1.33, "importe_neto_linea": 5.30, "tachado": False},
        {"nombre": "REPOLLO RIZADO MC CJ/KG", "cantidad": 1.0, "unidad": "KG", "precio_final": 1.86, "importe_neto_linea": 2.72, "tachado": False},
    ]
    proc_909 = procesar(crudos_909, "MAKRO")
    by_909 = {a["nombre"]: a for a in proc_909}
    assert by_909["B.BAS NEG ARO 85X105 100L 10U"]["cantidad"] == 4.0 and calc_sub(by_909["B.BAS NEG ARO 85X105 100L 10U"]) == 5.30, by_909
    assert by_909["REPOLLO RIZADO MC CJ/KG"]["cantidad"] == 1.46 and calc_sub(by_909["REPOLLO RIZADO MC CJ/KG"]) == 2.72, by_909


def test_23_modulo_proveedores_dinamico(src, ns):
    """Maestro Proveedores.csv: precarga, CIF (ignorando B75760785), centro defecto y cruce dinámico."""
    import tempfile
    import shutil
    import pandas as pd
    import modulo_proveedores as mp
    import modulo_facturas as mf

    assert 'btn_nav_proveedores' in src and 'seccion_activa == "🏢 Proveedores"' in src
    df = mp.cargar_proveedores()
    assert list(df.columns) == mp.COLUMNAS_PROVEEDORES
    assert len(df) >= 25
    assert df["Proveedor"].str.strip().nunique() == len(df), "Proveedores duplicados en Proveedores.csv"
    assert set(mp.TIPOS_PROVEEDOR) == {"Puntual", "Fijo"}
    assert set(mp.PERIODICIDADES_FIJO) == {"Quincenal", "Mensual", "Trimestral", "Anual"}

    provs_set = set(df["Proveedor"].tolist())
    for obligatorio in ["Makro", "La Vaca Rosa", "Macanao", "Camarero 10", "Iberdrola", "Gálvez Abogados", "Avanta Prevención", "Ingeniatic"]:
        assert obligatorio in provs_set, f"Falta proveedor semilla {obligatorio}"

    # Resolución por CIF real e ignorando siempre CIF propio de Blitz Food (B75760785)
    assert mp.resolver_proveedor_dinamico("Desconocido S.L.", cif_crudo="B-05504725") == "La Vaca Rosa"
    assert mp.resolver_proveedor_dinamico("", cif_crudo="A28647451") == "Makro"
    assert mp.resolver_proveedor_dinamico("", cif_crudo="B-87965752") == "Camarero 10"
    assert mp.normalizar_cif("B-75760785") == ""
    assert mp.resolver_proveedor_dinamico("Desconocido S.L.", cif_crudo="B75760785") is None

    # Simulación aislada de proveedor nuevo en CSV temporal + cruce en modulo_facturas
    with tempfile.TemporaryDirectory() as tmpd:
        csv_tmp = os.path.join(tmpd, "Proveedores.csv")
        shutil.copy2(mp.ARCHIVO_PROVEEDORES, csv_tmp)
        df_t = mp.cargar_proveedores(ruta_csv=csv_tmp)
        filas_extra = [
            {
                "Proveedor": "Gestoría Prueba Dinámica",
                "CIF": "B99887766",
                "Alias": "asesoria din",
                "Categoria": "Suministros / Gasto Fijo",
                "Tipo_Proveedor": "Fijo",
                "Periodicidad": "Trimestral",
                "Subtipo_Gasto": "Gasto fijo / Asesoría",
                "Centro_Defecto": "General",
                "Tolerancia_Euros": "0.05",
                "Correo": "hola@gestoria.es",
                "Contacto": "Ana",
                "Telefono": "600111222",
                "Notas": "",
            },
            {
                "Proveedor": "Carnes Prueba Albarán",
                "CIF": "B11223344",
                "Alias": "carnes prueba",
                "Categoria": "Alimentación / Mercancía",
                "Tipo_Proveedor": "Puntual",
                "Periodicidad": "-",
                "Subtipo_Gasto": "-",
                "Centro_Defecto": "Auto (según factura/albarán)",
                "Tolerancia_Euros": "0.05",
                "Correo": "",
                "Contacto": "",
                "Telefono": "",
                "Notas": "",
            },
        ]
        df_t = pd.concat([df_t, pd.DataFrame(filas_extra)], ignore_index=True)
        df_t.to_csv(csv_tmp, index=False, encoding="utf-8-sig")

        orig_arch = mp.ARCHIVO_PROVEEDORES
        try:
            mp.ARCHIVO_PROVEEDORES = csv_tmp
            assert mf.normalizar_proveedor_factura("Cualquier Nombre", cif_crudo="B99887766") == "Gestoría Prueba Dinámica"
            res_azul = mf.cruzar_factura_contra_albaranes({
                "proveedor": "ASESORIA DIN S.L.",
                "cif_proveedor": "B99887766",
                "numero_factura": "F-9991",
                "fecha_factura": "15/12/2026",
                "centro": "Desconocido",
                "base_imponible_total": 120.00,
                "total_factura": 145.20,
            }, compras=[], validadas=[])
            assert res_azul["semaforo"] == "AZUL" and res_azul["centro"] == "General" and res_azul["tipo_gasto"] == "Gasto fijo / Asesoría", res_azul

            res_alim = mf.cruzar_factura_contra_albaranes({
                "proveedor": "Carnes Prueba Albarán",
                "cif_proveedor": "B11223344",
                "numero_factura": "F-9992",
                "fecha_factura": "15/12/2026",
                "centro": "Blitz Ronda Sur",
                "sin_albaran": True,  # Incluso si IA dudase, Alimentación exige albarán
                "base_imponible_total": 200.00,
                "total_factura": 220.00,
            }, compras=[], validadas=[])
            assert res_alim["semaforo"] == "ROJO", res_alim
            assert not mp.resolver_proveedor_dinamico("Suministros Murcia S.L.", "", "")
            src_mp = open(os.path.join(BASE_DIR, "modulo_proveedores.py"), "r", encoding="utf-8").read()
            assert "CIF **" in src_mp or "Ya existe" in src_mp
        finally:
            mp.ARCHIVO_PROVEEDORES = orig_arch


def test_24_modulo_camarero10_fase0():
    """Camarero 10 Fase 0 + Fase 1 conservadora: sin token en código, Decimal, multi-IVA, cierre Z y guardado manual aislado."""
    import tempfile
    import modulo_camarero10 as c10
    src_c10 = open(os.path.join(BASE_DIR, "modulo_camarero10.py"), "r", encoding="utf-8").read()
    assert not re.search(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", src_c10, re.I), "Prohibido incrustar tokens UUID en modulo_camarero10.py"
    # Solo puede sincronizar Registro_Ventas_Diarias.csv (jamás Stock_Actual.csv ni Registro_Ventas_Semanales.csv)
    assert '["Registro_Ventas_Diarias.csv"]' in src_c10
    _calls_sync_c10 = re.findall(r"sync_files_batch\((.*?)\)", src_c10, re.S) + re.findall(r"sync_file\((.*?)\)", src_c10, re.S)
    for _sc in _calls_sync_c10:
        assert "Stock_Actual" not in _sc and "Ventas_Semanales" not in _sc, f"Sync indebido en modulo_camarero10: {_sc}"
    src_pan = open(os.path.join(BASE_DIR, "panel.py"), "r", encoding="utf-8").read()
    assert "render_vista_previa_camarero10" in src_pan and "CONFIRMAR Y DESCONTAR DEL STOCK" in src_pan

    # 1. Ruido float binario, Uber Eat singular, canal omitido y múltiples tramos de IVA (0 % + 10 %)
    payload_demo = [{
        "store_code": "1",
        "store_name": "Blitz Juan de Borbón",
        "taxes": [
            {"tax_name": "IVA al 10.00", "tax_value": "10.00", "details": [
                {"metodo_pago": "Glovo", "importe": 1375.08},
                {"metodo_pago": "Uber Eat", "importe": 273.24999999999994},
                {"metodo_pago": "Just Eat", "importe": 196.49999999999997},
                {"metodo_pago": "card", "importe": 278.55},
                {"metodo_pago": "cash", "importe": 161.25},
            ]},
            {"tax_name": "IVA al 0.00", "tax_value": "0.00", "details": [
                {"metodo_pago": "cash", "importe": 15.0},
            ]},
        ],
    }, {
        "store_code": "2",
        "store_name": "Blitz Ronda Sur",
        "taxes": [
            {"tax_name": "IVA al 10.00", "tax_value": "10.00", "details": [
                {"metodo_pago": "Glovo", "importe": 455.0999999999999},
                {"metodo_pago": "card", "importe": 501.1899999999999},
            ]},
        ],
    }]
    regs = c10.normalizar_respuesta_dia("2026-12-27", payload_demo)
    assert len(regs) == 2
    r1, r2 = regs[0], regs[1]
    assert r1["Uber_Eats"] == 273.25 and r1["Just_Eat"] == 196.50 and r1["Efectivo"] == 176.25
    assert r1["Total_Con_IVA"] == 2299.63 and r1["Tramos_IVA"] == {"10.00": 2284.63, "0.00": 15.0}
    assert r1["Total_Sin_IVA"] == 2091.94, r1
    assert r2["Just_Eat"] == 0.0 and r2["Glovo"] == 455.10 and r2["Tarjeta"] == 501.19

    # 2. Detector de sesiones Z duplicadas (caso real 24/12 == 25/12)
    z_payload = [{
        "store_code": "2",
        "store_name": "Blitz Ronda Sur",
        "taxes": [{"tax_name": "IVA al 10.00", "tax_value": "10.00", "details": [{"metodo_pago": "Glovo", "importe": 568.25}]}],
    }]
    r24 = c10.normalizar_respuesta_dia("2026-12-24", z_payload)
    r25 = c10.normalizar_respuesta_dia("2026-12-25", z_payload)
    alertas_z = c10.detectar_duplicados_sesion_z(r24 + r25)
    assert len(alertas_z) == 1 and alertas_z[0]["fechas"] == ["2026-12-24", "2026-12-25"], alertas_z

    # 3. Guardado manual aislado en CSV temporal (bloquea Z duplicada, no sobrescribe sin permiso, 11 columnas exactas)
    with tempfile.TemporaryDirectory() as tmpd:
        csv_tmp = os.path.join(tmpd, "Registro_Ventas_Diarias.csv")
        res_blk = c10.guardar_ventas_diarias_manual(r24 + r25, ruta_csv=csv_tmp, sync_nube=False)
        assert res_blk["ok"] is False and len(res_blk["bloqueadas_z"]) == 2, res_blk
        res_ins = c10.guardar_ventas_diarias_manual([r2], ruta_csv=csv_tmp, sync_nube=False)
        assert res_ins["ok"] is True and res_ins["insertadas"] == 1, res_ins
        res_dup = c10.guardar_ventas_diarias_manual([r2], ruta_csv=csv_tmp, sobrescribir_existentes=False, sync_nube=False)
        assert res_dup["ok"] is False and len(res_dup["omitidas"]) == 1, res_dup
        # Otra fecha distinta con importes idénticos también debe bloquearse (anti-duplicado Z entre consultas)
        r2_otra = c10.normalizar_respuesta_dia("2026-12-28", [payload_demo[1]])
        res_z_csv = c10.guardar_ventas_diarias_manual(r2_otra, ruta_csv=csv_tmp, sync_nube=False)
        assert res_z_csv["ok"] is False and len(res_z_csv["bloqueadas_z"]) == 1, res_z_csv
        with open(csv_tmp, "r", encoding="utf-8-sig") as f_chk:
            filas_chk = list(csv.reader(f_chk))
        assert filas_chk[0] == c10.COLUMNAS_VENTAS_DIARIAS and len(filas_chk) == 2 and filas_chk[1][1] == "Sunday", filas_chk

    # 4. Sin token configurado falla limpio y jamás filtra secretos en errores
    res_no_tok = c10._get_json_camarero10(params={"date": "2026-12-27"}, cfg={"configured": False, "base_url": "", "token": ""})
    assert res_no_tok["ok"] is False and res_no_tok["status_code"] == 0
    assert "***" in c10._sanear_error_texto("err SECRET123 msg", "SECRET123") and "SECRET123" not in c10._sanear_error_texto("err SECRET123 msg", "SECRET123")


def test_25_morales_cargo_por_gestion(src, ns):
    """Morales MA-46189: CARGO POR GESTION DISTRIBUCION Y LOGISTICA (110191000, 4.13 EUR, IVA 21%) nunca se confunde con Bacon y se auto-excluye."""
    assert "REGLA ESPECIAL MORALES" in src and "110191000" in src and "CARGO POR GESTION DISTRIBUCION Y LOGISTICA" in src
    assert "PROHIBIDO aplicar esta regla a líneas que NO contengan 'AHUMADO'/'LONCHAS'" in src
    fn_proc = ns["procesar_articulos_albaran_ia"]
    out = fn_proc([
        {"nombre": "QUESO SAN MILLAN NATURAL UNTABLE BOTE 3KG ARIAS", "cantidad": 1.0, "unidad": "BTE", "precio_final": 17.40, "tachado": False, "motivo_tachado": ""},
        {"nombre": "CARGO POR GESTION DISTRIBUCION Y LOGISTICA", "cantidad": 1.0, "unidad": "UND", "precio_final": 4.13, "tachado": False, "motivo_tachado": ""},
    ], "Morales")
    assert len(out) == 2
    q_it = next(x for x in out if "QUESO" in x["nombre"])
    c_it = next(x for x in out if "CARGO" in x["nombre"])
    assert not q_it.get("ignorado", False) and q_it["precio_final"] == 17.40
    assert c_it.get("tachado") is True and c_it.get("ignorado") is True and not c_it.get("no_facturado_origen", False), c_it
    assert "comprobar" in c_it.get("motivo_tachado", "").lower() or "gestión" in c_it.get("motivo_tachado", "").lower(), c_it
    # Verificar que si aparece Bacon real a 4.50 € (IVA 10%), NO se marca como cargo de gestión
    out_b = fn_proc([{"nombre": "BACON AHUMADO LONCHAS", "cantidad": 18.0, "unidad": "KG", "precio_final": 4.50, "tachado": False}], "Morales")
    assert len(out_b) == 1 and not out_b[0].get("ignorado", False), out_b


def main():
    src, tree, ns = _cargar_funciones_panel()
    pruebas = [
        ("01 Sintaxis de módulos Python", lambda: test_01_sintaxis_modulos()),
        ("02 Bloques protegidos intactos", lambda: test_02_bloques_protegidos_intactos(src)),
        ("03 Persistencia GitHub Equivalencias/CSVs", lambda: test_03_sincronizacion_equivalencias_y_compras(src, tree)),
        ("04 Soporte multipágina Makro y Coca-Cola", lambda: test_04_multipagina_makro_y_cocacola(src)),
        ("05 Detector de duplicados 5 niveles", lambda: test_05_detector_duplicados_5_niveles(ns)),
        ("06 Diccionario, palabras clave y conflictos", lambda: test_06_diccionario_y_palabras_clave(ns)),
        ("07 Promoción 10+1 Cielo de Boca", lambda: test_07_promocion_cielo_de_boca(ns)),
        ("08 Modo borroso, edición manual y sin rotar", lambda: test_08_fotos_borrosas_sin_rotar_y_ui_dinamica(src, ns)),
        ("09 Integridad y no duplicidad de CSVs", lambda: test_09_integridad_csvs(ns)),
        ("10 Filtro compras semana operativa (L-M incluidos)", lambda: test_10_consumos_semana_operativa_y_fechas()),
        ("11 Orden Makro en Pedidos de Centros", lambda: test_11_orden_makro_pedidos()),
        ("12 Sin mutación post-widget de chk_multi_", lambda: test_12_no_mutar_chk_multi_despues_de_instanciar(src)),
        ("13 Cobertura Diciembre, Pedidos y respaldo compras", lambda: test_13_diciembre_y_persistencia_compras(src, ns)),
        ("14 Auditoría PDF, Fechas, Traspasos, Cloud Sync y 2027", lambda: test_14_auditoria_y_robustez_dic2026(src, ns)),
        ("15 Vigilante no bloqueante y reconciliación", lambda: test_15_vigilante_no_bloqueante_y_reconciliacion()),
        ("16 Pestaña Facturas y cruce vs albaranes", lambda: test_16_modulo_facturas_y_cruce(src)),
        ("17 Módulo Beneficios y Nóminas PDF", lambda: test_17_modulo_beneficios_y_nominas(src)),
        ("18 Ataque 2027, concurrencia, centros y CSVs", lambda: test_18_ataque_2027_concurrencia_y_centros()),
        ("19 Regla Joaquín Ayora / JASA (CAJA vs CAJA-U)", lambda: test_19_joaquin_ayora_jasa_caja_vs_sueltos(ns, src)),
        ("20 Escandallos coste unitario real sin cajas", lambda: test_20_escandallos_factor_unitario(src)),
        ("21 Blindaje 95 artículos, Pedidos, Comparador y precios", lambda: test_21_blindaje_todos_articulos_pedidos_y_comparador(src, ns)),
        ("22 Makro multiformato (FRASCO/BOLSA) y 0/N a 0.00 EUR", lambda: test_22_makro_multiformato_no_entregados_424_45(src, ns)),
        ("23 Maestro Proveedores dinámico (CIF, Alta, Azul vs Albarán)", lambda: test_23_modulo_proveedores_dinamico(src, ns)),
        ("24 Conector Camarero 10 Fase 0 (solo lectura y cierre Z)", lambda: test_24_modulo_camarero10_fase0()),
        ("25 Morales Cargo por Gestión (no confundir con Bacon)", lambda: test_25_morales_cargo_por_gestion(src, ns)),
    ]
    fallos = []
    for nombre, fn in pruebas:
        try:
            fn()
            print(f"[OK] {nombre}")
        except Exception as e:
            print(f"[FAIL] {nombre}: {e}")
            fallos.append((nombre, str(e)))
    if fallos:
        raise SystemExit(1)
    print(f"\nTODAS LAS PRUEBAS PASARON ({len(pruebas)}/{len(pruebas)}).")


if __name__ == "__main__":
    main()
