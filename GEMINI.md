# Reglas Permanentes de Blitz_Stock (Memoria Anti-Regresiones)

Este archivo protege las soluciones ya validadas en producción en `Blitz_Stock` (tanto en ejecución local como en **Streamlit Cloud**). Cualquier agente o asistente debe respetar estas reglas antes de editar código o CSVs.

## 1. Reglas Críticas que Nunca Deben Romperse

1. **Persistencia en la Nube (`Equivalencias.csv` y CSVs):**
   - La app se usa desde **Streamlit Cloud**, cuyo disco es efímero.
   - Toda función que modifique `Equivalencias.csv` (`guardar_nueva_equivalencia`, `actualizar_precio_en_csv`, `confirmar_borrado_diccionario`, edición manual) **debe** llamar a `_sincronizar_equivalencias_nube()` / `sync_file("Equivalencias.csv")`.
   - El archivado de albaranes debe capturar los 4 CSVs en RAM y sincronizar `Stock_Actual.csv`, `Historico_Precios.csv`, `Registro_Albaranes_Compras.csv`, `Equivalencias.csv` + borrado del origen en **un único commit atómico** con `sync_files_batch()` (`sync_repo.py`) para impedir que los resets de webhook en Streamlit Cloud borren CSVs aún pendientes de subir.

2. **Bloques Protegidos en `panel.py`:**
   - Prohibido modificar sin permiso explícito del usuario los bloques marcados como `[BLOQUE PROTEGIDO]`:
     - Conversión de kilos a cajas/bolsas y precios homogéneos.
     - Selección de variante por precio.

3. **Albaranes Multipágina (Makro y Coca-Cola `1/2` y `2/2`):**
   - Mantener en `prompt_estricto` la extracción de `pagina_actual` y `total_paginas` desde la esquina superior derecha.
   - Mantener la opción multi-página en cola (`archivo_segunda_pagina`) y la compatibilidad en `notificaciones.py` (`arch.split("+")`).
   - La página `2/2` de un albarán ya registrado en página `1/2` no debe bloquearse como falso duplicado.

4. **Detector Anti-Duplicados (5 Niveles):**
   - Mantener activas las 5 comprobaciones en `verificar_albaran_duplicado()`: huella MD5 (en carpetas locales y en `auditoria_completa_albaranes.json`), `Registro_Albaranes_Compras.csv`, importe exacto, `Historico_Precios.csv` (incluyendo aviso cercano ±2 días y entre centros) y `auditoria_completa_albaranes.json` (comparando `numero_albaran` + `numero_secundario` normalizados con `_proveedores_equivalentes` entre todos los centros e ignorando códigos de cliente `16/785321` / `B75760785`).
   - Todo albarán archivado en `panel.py` debe ejecutar `registrar_en_auditoria_albaran()` e incluir `auditoria_completa_albaranes.json` en `sync_files_batch()`, y el botón `Forzar Archivo` debe permanecer bloqueado tras la casilla `chk_force_dup_`.

5. **Diccionario y UI de Vinculación:**
   - En `buscar_equivalencia()`, mantener el emparejamiento por palabras clave (`paso 2e`) y las `palabras_criticas` (incluyendo `boniato`, `dulce`, `zero`) para evitar cruces erróneos.
   - En los widgets dinámicos de vinculación (`Ref. Blitz`, `Unidad`, `Rendimiento`), mantener `maestro_final` / `ref_final` en el `key` del widget para que Streamlit refresque los valores al elegir otro producto.

6. **Imágenes Borrosas y Preferencias de UI:**
   - Mantener `preparar_imagen_ia()` con corrección EXIF automática y la casilla `chk_nitidez_` (sin añadir botón de rotar imagen, por petición expresa del usuario).
   - Nunca modificar `chk_multi_` o `sel_pag2_` en `st.session_state` después de instanciar sus widgets (usar banderas previas `desmarcar_multi_` / `activar_multi_`).

7. **Consumos, Ciclo Operativo y Pedidos del Local:**
   - En `modulo_consumos.py`, mantener `rango_semana_actual()` como rango por defecto (Lunes a Domingo de la semana actual en curso) y el filtro por ciclo operativo completo (incluyendo entregas de Lunes y Martes).
   - En `panel.py`, mantener el respaldo directo de escritura en `Registro_Albaranes_Compras.csv` y el aviso persistente `error_consumos_persistente`.
   - En `gestion_pedidos_centros.py`, mantener `ORDEN_MAKRO` para Telegram y el panel de administrador sin alterar el orden por zonas para los locales.

8. **PDFs, Fechas con Puntos, Traspasos, Centro 1 Espacio y Secretos:**
   - Mantener soporte `.pdf` en `sync_repo.EXTENSIONES_ALBARAN`, `panel.py` (`_preparar_contenido_ia` / `_render_preview_albaran`), `notificaciones.py` y `Vigilante_Google_Apps_Script.js`.
   - Usar `"Blitz Juan de Borbón"` (1 espacio) en código y CSVs, `9` columnas alineadas en `modulo_traspasos.py`, `parsear_fecha_str` con `.`/`/`/`-`, envío Telegram seguro en HTML multipart (`enviar_telegram_seguro`), merge concurrente en `Pedidos_Centros.json` (`actualizar_json_con_merge`) y `PropertiesService` en Apps Script (nunca tokens en `.js`).

9. **Vigilante No Bloqueante y Reconciliación Automática:**
   - Prohibido llamar a `win11toast.toast(...)` de forma síncrona en hilos principales (`notificaciones.py`, `modulo_alertas_stock.py`, `lanzar_blitz.py`); siempre debe ejecutarse dentro de un hilo `daemon=True`.
   - En `notificaciones.py` (`vigilar_carpetas`), mantener las tareas horarias en segundo plano con lock, tolerancia a errores dentro del bucle `while True`, la reconciliación periódica cada 15 ciclos (`sincronizar_pendientes_con_github()`) para garantizar que ningún albarán local quede sin subir a GitHub y la auto-limpieza de archivos (`limpiar_albaranes_antiguos(dias=75)`) exclusivamente sobre imágenes/PDFs de `Albaranes_Procesados` y `Albaranes_Descartados` con más de 75 días.

10. **Coca-Cola Europacific Partners (`SUBUNIDADES/NETO` y 3 decimales):**
   - Mantener `"cocacola": "Coca-Cola"` en `MAPA_PROVEEDORES_CANONICOS` y la Regla 16 de `prompt_estricto` + extracción neta en `procesar_articulos_albaran_ia()` usando `SUBUNIDADES/NETO` (`importe_neto_linea / cantidad`, jamás el precio bruto superior).
   - Mantener `_fmt_precio_unit()` y la precisión de 3 decimales en artículos `< 5 €` con milésimas reales (`0.348`, `0.433`, `1.345`).

11. **Lucas Caballero SL (`CAJAS` vs `UNIDADES`/`KGRS` y factor 1.0 en `UNIDADES`):**
   - Mantener la Regla 17 de `prompt_estricto` (extraer `KGRS` si > 0, o si no `UNIDADES` + `NETO`, nunca `CAJAS` con precio unitario de `UNIDADES`).
   - En `Equivalencias.csv`, las filas de `UNIDADES`/`BOTE` de artículos unitarios como `Salsa ranch dressing 1L. Bangor` deben tener `Factor_Multiplicador = 1.0` (ej. `12` botes × `3.88 €` = `46.56 €`), reservando `Factor = 6.0` únicamente para la variante `CAJA`.

12. **Buzón de Facturas IMAP Infalible (cero pérdidas silenciosas en `Entrada_Facturas`):**
   - Mantener en `modulo_facturas.py` (`sincronizar_entrada_facturas_imap`) ventana mínima `dias=45`, hasta `200` UIDs, `timeout=45` con reintento/reconexión (`uid_completo_ok`), e inventario `imap_uid_files` para re-rescatar cualquier adjunto pendiente si desaparece de disco efímero.
   - Nunca omitir futuras facturas con nombre genérico (`factura.pdf` / `document.pdf`) sin verificar el texto del PDF o código numérico único en `_archivo_cola_ya_validado()`.
   - Mantener confirmación obligatoria en `🗑️ Descartar` (`chk_confirmar_descarte_cola_`) para impedir borrados accidentales de toda la cola, aviso IMAP visible en `tab_val`, y respaldo periódico 24/7 desde `notificaciones.py` (`sincronizar_buzon_facturas_con_github()` en hilo `daemon=True` con `_lock_facturas`).

13. **Vigilante Apps Script 24/7 Sin Fallos Silenciosos (`Vigilante_Google_Apps_Script.js`):**
   - Mantener `notificarFalloCritico()` con lanzamiento explícito `throw new Error(mensaje)` y aviso Telegram anti-spam (`LAST_ERROR_ALERT_TS`, enfriamiento 6 h) si falta `GITHUB_TOKEN` o GitHub responde `401`/`403`, impidiendo que Apps Script marque `Completada` en silencio cuando no puede subir albaranes.
   - Mantener la desaparición inmediata de facturas ya validadas en ambos almacenamientos (`_purgar_cola_ya_validada(eliminar_nube=True)` y `_factura_en_texto_pdf()`).

14. **Pestaña Facturas (`modulo_facturas.py` — Reglas por Proveedor y Validaciones):**
   - Mantener en `PROVEEDORES_SIN_ALBARAN` (`🔵 AZUL`) los proveedores recurrentes sin albarán (`Iris Energía`, `Iberdrola`, `Gálvez Abogados`, `Aguas de Murcia`, `Avanta Prevención`, `Camarero 10`, `Supra Seguridad`, `Argot Mediterráneo`, `Clínica Veterinaria El Carmen`, `Ingeniatic`, `Telefónica`, `eifaro (Fernando Méndez)`), impidiendo que `Macanao` entre en `AZUL`.
   - Mantener tolerancia `0.07 €` en `La Vaca Rosa`, detección por códigos `C05335`/`C05341`/`25L.FAMOSOL` en `Aceites Manzano`, y herencia del centro real desde `Registro_Albaranes_Compras.csv`.

15. **Módulo Beneficios (`modulo_beneficios.py` — Nóminas, Delivery, Fijos Auto-Recurrentes y Cero Duplicidades):**
   - En `Eventos`, mantener el bloqueo `ym not in meses_con_nominas` para nunca duplicar salarios cuando existen nóminas reales del mes en `Registro_Nominas.csv`.
   - Mantener las comisiones delivery en `Config_Comisiones_Delivery.json` (`Uber Eats 30.0%`, `Glovo 30.25%` [25%+IVA sin marketing], `Just Eat 26.75%`, `incluye_iva_21=true`) y su respaldo en `copia_seguridad.py` y `descargar_csvs_maestros`.
   - Mantener la auto-proyección mensual hacia delante de gastos con `Recurrente = Si` (`Registro_Gastos_Fijos.csv`) y el filtro `_gf_cubierto_por_azul()` para que si llega factura `🔵 AZUL` del mismo proveedor en ese centro/mes nunca se duplique el gasto.

16. **Fechas en Informes Mensuales Sin Fallback al Día de Hoy (`_mes_de_fecha`):**
   - Prohibido usar `parsear_fecha_str()` (que devuelve `date.today()` al fallar) para agrupar ventas o eventos por mes en `modulo_beneficios.py`. `_mes_de_fecha()` debe basarse en `_parsear_fecha_o_none()` + lector de rangos/meses en español y devolver `""` si no hay fecha válida, garantizando que ningún registro histórico mal formateado caiga en el mes en curso.

17. **Joaquín Ayora / JASA (`CAJA` vs `CAJA-U` sueltos `0 - 5` y `P.V.P` vs `IMPORTE`):**
   - Mantener la Regla 18 de `prompt_estricto` y la normalización `es_jasa_prov` en `procesar_articulos_albaran_ia()`: en JASA el `P.V.P` impreso es siempre el precio unitario de la subunidad (`BOTE`/`KG`/`BOLSA`), mientras que `IMPORTE` es el total neto de línea. Cuando viene en `CAJA` (`1` caja de `3` botes de Cheddar ➔ `26,55 €`), debe mantenerse `unidad="CAJA"` con `precio_final=IMPORTE/cantidad` (`26,55 €`); cuando viene en `CAJA-U` / sueltos (`0 - 5` botes de Smokey ➔ `23,75 €`), debe pasarse a `unidad="BOTE"` (`5.0` botes a `4,75 €`) y nunca multiplicar otra vez por el factor de la caja.
   - En `Equivalencias.csv`, todas las salsas de Joaquín Ayora (`SALSA CHEDDAR`, `SALSA BARBACOA`, `SALSA SMOKE BACON`, `MAYONESA EMY`, `MAYONESA TRUFADA`) deben conservar doble variante: `CAJA` (`Factor_Multiplicador = N`, `Precio_Actual = N * precio_bote`) y `BOTE`/`UNIDADES` (`Factor_Multiplicador = 1.0`, `Precio_Actual = precio_bote`).

18. **Resolución Unitaria Real (`resolver_tarifa_unitaria_equivalencia` en Escandallos, Pedidos, Comparador y `actualizar_precio_en_csv`):**
   - Mantener centralizada `resolver_tarifa_unitaria_equivalencia()` en `panel.py` y usarla en **Escandallos** (`get_coste_unitario_ing`), **Asistente de Pedidos** (`info_proveedor`) y **Comparador de Proveedores** (`tab_h2`): debe descartar filas a `0.00 €` si existe tarifa positiva, priorizar siempre `Factor_Multiplicador == 1.0` (unidad de inventario individual) para nunca aplicar el precio de una `CAJA` cerrada (como ocurría en `LA CRIMINAL 11,92 €` o `SANTA BLITZ 13,79 €`), y si solo existe `CAJA`/`BULTO` cerrada (`p > 12.0`), normalizar dividiendo por `Factor_Multiplicador`.
   - Mantener en `actualizar_precio_en_csv()` la preservación proporcional (`p_nuevo * fac_idx`) cuando un artículo tiene doble fila (`Factor == 1.0` + `CAJA` con precio de caja cerrada), evitando machacar tarifas de `CAJA` sin romper el `[BLOQUE PROTEGIDO]`. Validado por `test_20_escandallos_factor_unitario` y `test_21_blindaje_todos_articulos_pedidos_y_comparador`.

19. **Makro Multiformato (`2 FRASCO`/`3 FRASCO`/`2 BOLSA`), `0/N` No Entregados y Cuadre con Base Imponible (`calcular_subtotal_linea_albaran`):**
   - Mantener la Regla 13 de `prompt_estricto` + recuperación determinista en `procesar_articulos_albaran_ia()` para líneas Makro donde `Importe total` = `Unidades × N_Formato × Importe unitario` (evitando pérdidas como `-9,45 €` en Tomate Caramel, Zanahoria Rallada y Fregona), junto a `_ya_en_subuds` incluyendo `FRASCO`/`BOLSA`/`PAQUETE` para no duplicar stock si `Factor_Multiplicador > 1`.
   - Los artículos en `ARTÍCULOS NO ENTREGADOS` (`0/N` e `Importe total: 0,00 €`) deben marcarse `no_facturado_origen=True` con `0.00 €` sin mostrar deducciones ficticias (`-28,64 €`), y mantener el cuadre visible frente a `base_imponible_documento` + `calcular_subtotal_linea_albaran()`. Validado por `test_22_makro_multiformato_no_entregados_424_45`.

20. **Maestro Dinámico de Proveedores (`modulo_proveedores.py` + `Proveedores.csv`):**
   - Mantener `Proveedores.csv` sincronizado con GitHub (`sync_repo.descargar_csvs_maestros` + `copia_seguridad.py`) con sus 13 columnas (`Proveedor`, `CIF`, `Alias`, `Categoria`, `Tipo_Proveedor`, `Periodicidad`, `Subtipo_Gasto`, `Centro_Defecto`, `Tolerancia_Euros`, `Correo`, `Contacto`, `Telefono`, `Notas`).
   - En `normalizar_cif()`, ignorar siempre el CIF propio del cliente (`B75760785`), y respetar las reglas dinámicas en `panel.py` y `modulo_facturas.py` (`Suministros / Gasto Fijo` ➔ `🔵 AZUL`, `Alimentación / Mercancía` ➔ albarán obligatorio). Validado por `test_23_modulo_proveedores_dinamico`.

21. **Facturas Anti-Colisión, Anti-Duplicados, Centro en `🔵 AZUL` y Visor de Albaranes (`modulo_facturas.py`):**
   - En `_variantes_num()`, aislar siempre el último segmento tras `/` para no colisionar por prefijos de tienda/serie (Makro `(016)0052`, OBRAMAT `F0018`) e ignorar siempre el código de cliente `1212` de La Vaca Rosa junto a `16785321`/`16750420`/`B75760785`.
   - En `_enriquecer_con_texto_pdf()`, rescatar deterministamente el nº real `1 00XXXX` en La Vaca Rosa (nunca `1212`) y el `Número de pedido 9-XXXX` en Makro (nunca `(052-XXXXXX)`).
   - En `guardar_factura_validada()`, deduplicar por `(Proveedor, Num_Factura)` para impedir dobles filas por doble clic, mostrar `📍 <Centro / General>` al final del resumen en `🔵 AZUL`, y mantener la casilla bajo demanda `chk_ver_alb_` + `recuperar_archivo_albaran()` (local + historial de commits GitHub) junto a las notas completas de tachados. Validado por `test_16_modulo_facturas_y_cruce`.

22. **Imputación Estricta por `Fecha_Factura` y Cero Doble Conteo Delivery (`modulo_beneficios.py`):**
   - Todas las facturas (`🟢 VERDE`, `🔵 AZUL`, `🟡 AMARILLO`, `🔴 ROJO`) se asignan únicamente por `Fecha_Factura` / fecha del albarán (jamás `Fecha_Validacion`), con deduplicación adicional al leer `Registro_Facturas_Validadas.csv`.
   - Mantener `_es_factura_delivery_comision()` para que las facturas `🔵 AZUL` de `Just Eat`, `Glovo` o `Uber Eats` nunca se sumen en `Suministros y Fijos` encima de `🛵 COMISIONES DELIVERY`. Validado por `test_17_modulo_beneficios_y_nominas`.

23. **Radar Sin Descarga Fantasma y Blindaje Makro `RETRACTIL` / Pesos / Descuadre (`sync_repo.py` + `panel.py`):**
   - `panel.py` debe descargar siempre `Registro_Albaranes_Compras.csv` **antes** de `descargar_archivos_de_github()`, y `sync_repo.descargar_archivos_de_github()` debe omitir cualquier archivo ya presente en `_archivos_ya_registrados()` para evitar falsos avisos de *"albaranes nuevos"*.
   - Mantener `RETRACTIL` / `RETRACTILES` en la Regla 13, `_ya_en_subuds` y `unidades_discretas`, recuperación de peso decimal `KG` (`1,46/1,35`) en `procesar_articulos_albaran_ia()`, y la confirmación obligatoria `chk_confirmar_descuadre_` cuando el total calculado difiere en más de `±0,50 €` respecto a `base_imponible_documento`. Validado por `test_15` y `test_22`.

24. **Anti-Colisión de Hojas Multipágina Escaneadas en el Mismo Minuto (`sync_repo.py`, `notificaciones.py`, `Vigilante_Google_Apps_Script.js`):**
   - Nunca comprobar existencia en GitHub solo por nombre de ruta cuando dos hojas (`1/2` y `2/2`) se escanean en el mismo minuto (`HH:MM`) y reciben el mismo nombre base (`Escaneado_YYYYMMDD-HHMM.jpg`).
   - `Vigilante_Google_Apps_Script.js` (`resolverDestinoUnicoGithub` + `calcularGitBlobSha`), `notificaciones.py` (`procesar_nuevo_albaran` + `sincronizar_pendientes_con_github` + `_resolver_nombre_libre_colision`), y `sync_repo.py` (`obtener_info_github` + `git_blob_sha`) deben comparar `size` y Git blob `sha`, renombrando automáticamente el segundo archivo a `... (1).jpg`, `... (2).jpg` si su contenido difiere, y `descargar_archivos_de_github()` debe re-descargar si el `size` en GitHub difiere del archivo local. Validado por `test_15`.

25. **Blindaje Completo 2027 (Reinicio desde 0 y Números Bajos), Abonos, Cola Persistente y Edición en `🧾 Facturas` (`panel.py`, `modulo_facturas.py`, `modulo_proveedores.py`, `modulo_beneficios.py`):**
   - `_ano_explicito_num()`/`_ano_explicito_numero_alb()` + `_fechas_compatibles_albaran()` deben impedir colisiones entre años distintos en reinicios 2027 (tanto en series con año `1001/26` vs `1001/27`, `A26/...` vs `A27/...`, como en albaranes reiniciados desde `0`/`1`/`15`/`0001`/`MA-5` en `verificar_albaran_duplicado()` Niveles 2 y 5, `_indice_auditoria_secundarios()` y `cruzar_factura_contra_albaranes()` con ventana `<= 75` días para entregas de finales de diciembre facturadas en enero), soportando ceros a la izquierda (`"1"` ↔ `"0001"`, `"15"` ↔ `"0015"`) sin falsos positivos en notas ni PDFs (`_factura_en_texto_pdf()`).
   - En `cruzar_factura_contra_albaranes()`, `albaranes_conciliados_prev` debe filtrarse por proveedor, el bucle de emparejamiento debe excluir `comp["id_albaran"] in ids_encontrados` para no doblar un mismo albarán en una factura, y los abonos (`es_abono=True`, `bi_fac < 0` sin faltantes) deben ir a `🟡 AMARILLO` (no `🔴 ROJO`).
   - En la cola `Entrada_Facturas`, `_archivo_cola_ya_validado()` debe ignorar años/fechas (`2026`, `20261224`) al buscar códigos únicos para no omitir PDFs escaneados (`factura_2026.pdf`), `_purgar_cola_ya_validado()` debe respetar archivos activos en `resultados_validacion_facturas`, y los descartes manuales deben persistirse en `Entrada_Facturas/.descartadas.json` y sincronizarse junto con los fallos visibles de `_sync_facturas_csv_con_aviso()`.
   - Mantener editable el selector `📍 Centro de imputación` antes de guardar, escape `html.escape()` en avisos Telegram, gestión/edición/borrado en `tab_hist`, prevención de subcadena inversa en `resolver_proveedor_dinamico()`, y el reparto de facturas `🔵 AZUL` de alquileres/otros fijos en `modulo_beneficios.py`. Validado por `test_05`, `test_16`, `test_17` y `test_23`.

26. **Traspasos Cruzados por Fila y Sync Atómico (`modulo_traspasos.py`):**
   - Cada línea de `traspaso_items` debe guardar su propio `origen` y `destino` en el momento de pulsar `➕ Añadir Fila` para que nunca se engloben traspasos en direcciones opuestas (`Ronda Sur → Juan de Borbón` y `Juan de Borbón → Ronda Sur` dentro del mismo lote) bajo el selector actual.
   - `ejecutar_traspaso()` debe ajustar `Stock_Actual.csv`, agrupar `Registro_Albaranes_Compras.csv` por `(origen, destino, proveedor)` con `Id_Albaran` únicos (`-1-SAL`/`-1-ENT`, `-2-SAL`/`-2-ENT` si hay varias rutas, manteniendo las 9 columnas alineadas), registrar cada ruta en `Registro_Traspasos.csv`, renderizar el balance neto real con HTML escapado (`<strong>`, nunca `**` literales dentro de HTML) y sincronizar los 3 CSVs en **un único commit atómico** con `sync_files_batch()`. Validado por `test_14`.

27. **Verificación MD5 en Visor de Albaranes e Integridad de `hash_md5` (`modulo_facturas.py`, `panel.py`):**
   - `recuperar_archivo_albaran()` debe consultar `_obtener_md5_esperado_albaran()` en `auditoria_completa_albaranes.json` (solo archivos individuales) y verificar el MD5 tanto en disco local como en el historial de commits GitHub (`per_page=15`, clave de caché `(nom, md5_obj)`), impidiendo mostrar el archivo de otro proveedor cuando un nombre (`Escaneado_YYYYMMDD-HHMM.jpg`) se reutilizó en GitHub (caso `Andrés Mármol SF 236` commit `2ab89fe` vs `JASA` commit `9f4fc4a`). Si `hash_md5` es conocido y ningún archivo/commit coincide, debe devolver `(None, "MD5_MISMATCH:...")` y avisar en UI sin mostrar jamás la imagen equivocada.
   - En `panel.py`, `registrar_en_auditoria_albaran()` debe recibir `ruta_origen=ruta_destino` (no `ruta_origen`, ya movido por `shutil.move`) para evitar que `hash_md5` quede vacío en `auditoria_completa_albaranes.json`. Validado por `test_16` (incluyendo las 3 colisiones corregidas del `23/12`: `1 008187`, `ALV261228230`, `MA-45533`, con `0` individuales sin `hash_md5`).

28. **Refresco Forzado de Buzón y Selección Automática en `🧾 Facturas` (`modulo_facturas.py`):**
   - El botón `🔄 Buzón` (`btn_refrescar_buzon_facturas`) debe ejecutar `descargar_csvs_maestros(..., force=True)` antes de `sincronizar_entrada_facturas_desde_github(force=True)`, limpiar `_visor_albaranes_cache` e incrementar `facturas_uploader_nonce` para que `sel_cola_entrada_{nonce_up}` y el visor reflejen siempre el estado real de GitHub sin cachés antiguos.
   - Al descargarse facturas nuevas (`nuevas_totales`), `facturas_uploader_nonce` debe incrementarse automáticamente antes de instanciar los widgets para que las recién llegadas queden seleccionadas de inmediato. Validado por `test_16`.

29. **Camarero 10 Fase 0 y Fase 1 Conservadora (`modulo_camarero10.py`, `panel.py`):**
   - `CAMARERO10_BASE_URL` y `CAMARERO10_TOKEN` se leen exclusivamente desde `st.secrets`, entorno o `.streamlit/secrets.toml` (jamás en código ni GitHub) y `_sanear_error_texto()` debe enmascarar el token ante cualquier error HTTP/red.
   - `normalizar_respuesta_dia()` redondea importes con `Decimal` (`2` decimales), recorre **todos** los tramos de IVA devueltos (no asume solo `10 %`), mapea `store_code` (`"1"` → `"Blitz Juan de Borbón"`, `"2"` → `"Blitz Ronda Sur"`), `"Uber Eat"` → `Uber_Eats` y canales omitidos a `0.00`, y calcula `firma_z` para bloquear sesiones Z duplicadas (caso real `2026-12-24` == `2026-12-25`).
   - En Fase 1 conservadora, la vista previa `render_vista_previa_camarero10()` vive dentro de `⚡ Ventas y Cierre (Camarero10)` (junto al cierre manual de stock intacto), **no guarda nada automáticamente**, **no modifica `Registro_Ventas_Semanales.csv` ni `Stock_Actual.csv`**, y `guardar_ventas_diarias_manual()` bloquea tanto sesiones Z repetidas dentro del lote como coincidencias exactas en otras fechas del CSV, además de no sobrescribir `(Fecha, Centro)` existentes sin permiso explícito. Puntos de restauración: `2a7f261` (pre-Fase 0), `64c664c` (Fase 0) y `Copia_de_Seguridad/Copia_Blitz_Stock_PRE_CAMARERO10_2026-12-29.zip`. Validado por `test_24`.

30. **Morales — `CARGO POR GESTION DISTRIBUCION Y LOGISTICA` (`110191000`, `4.13 €`, `IVA 21%`) en `panel.py`:**
   - La Regla 9 (`BACON AHUMADO LONCHAS` vs salmón) queda estrictamente limitada a líneas que contengan `AHUMADO`/`LONCHAS` (`IVA 10%`, `056826100`), jamás a líneas tachadas, código `110191000`, `4.13 €` o `IVA 21%`.
   - Mantener la Regla 19 de `prompt_estricto` y la auto-exclusión determinista en `procesar_articulos_albaran_ia()` (`tachado=True`, `ignorado=True`, sin `no_facturado_origen` para que `_base_esperada` descuente los `4.13 €` sin disparar falso descuadre y quede anotado para revisar que no venga cobrado en la factura mensual de Morales). Validado por `test_25`.

## 2. Verificación Obligatoria Antes de Terminar

Siempre que edites cualquier archivo `.py` o `.csv` del proyecto:
1. Ejecuta `python tests_blitz.py` y asegúrate de que pasen **todas** las pruebas.
2. Si has corregido un error nuevo, añade su prueba correspondiente a `tests_blitz.py` (en modo solo lectura) y documéntalo en esta lista.
3. No sincronices a GitHub (`sync_repo.py`) si `tests_blitz.py` falla.
