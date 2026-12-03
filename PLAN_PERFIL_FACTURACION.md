# 📋 Plan de Desarrollo: Perfil «Facturación» (Validador de Facturas vs Albaranes)

**Estado:** Pendiente de desarrollo (recordatorio programado para el **10/12/2026**, tras validar diciembre en `Blitz_Stock` — no implementar aún).  
**Opción elegida:** Opción 1 — Perfil aislado **`Facturación`** dentro de la app web (Streamlit) para validar facturas sin depender del OK manual de Salva en cada documento.

---

## 1. Objetivo y Control de Acceso (Decisiones confirmadas el 02/12/2026)
- Crear un perfil / enlace directo de solo validación denominado **`Facturación`** (`?perfil=facturacion`), **protegido con PIN propio sencillo** (distinto a la contraseña de administrador de Salva; sin acceso a modificar stock, diccionario, borrados ni configuración).
- Añadir también la vista dentro del panel de Administración para que Salva revise incidencias bloqueadas.
- Evitar el envío continuo de emails y la comparación manual con la carpeta física de albaranes: Facturación trabaja **por excepciones** (paga directo lo que cuadra y solo escala a Salva lo que descuadra).

---

## 2. Modos Reales de Facturación por Proveedor (a soportar desde el día 1)

| Modalidad | Proveedores ejemplo | Comportamiento esperado en el Validador |
| :--- | :--- | :--- |
| **1. Factura directa en entrega (1 a 1)** | *La Vaca Rosa* (también *Makro*, *Coca-Cola*) | 1 PDF/imagen = 1 entrega. Cruce directo por `Nº Albarán / Factura`, `Proveedor`, `Centro` y `Base Imponible`. |
| **2. Facturación quincenal (~15 días)** | *Cielo de Boca* | 1 factura PDF agrupa varios albaranes del período (`A26/...`). Extracción de la lista de albaranes incluidos + suma de bases. |
| **3. Lotes multi-factura cada 2–3 semanas** | *Morales* | Llegan varias facturas juntas en un mismo email ➔ **subida múltiple de varios PDFs/archivos a la vez** (`accept_multiple_files=True`) con tabla resumen del lote y desglose por documento. |
| **4. Relación / factura mensual** | *Pedro Díaz*, *Riscales*, *Jasa (Joaquín Ayora)* | PDFs multipágina con todos los albaranes del mes (`A26/...`, `NE26...`, `ALV26...`). Desglose tabla línea a línea albarán por albarán. |

---

## 3. Flujo Técnico e Ideas Validadas (02/12/2026)
1. **Carga múltiple (formato principal: PDF multipágina y lotes de PDFs):** Facturación arrastra 1 o varios PDFs (o fotos) de facturas de un proveedor, reutilizando el lector de PDFs multipágina de `panel.py`.
2. **Lectura IA (Gemini):** para cada documento extrae:
   - `proveedor`, `numero_factura`, `fecha_factura`, `centro` (si viene indicado) y si es **abono / rectificativa** (importe negativo).
   - `base_imponible_total`, `cuota_iva`, `total_factura`.
   - `albaranes_incluidos`: lista de `{num_albaran, fecha, base_imponible}`.
3. **Cruce automático contra `Registro_Albaranes_Compras.csv`:**
   - Busca cada `num_albaran` usando el normalizador `_numeros_albaran_equivalentes` (tolerando serie/prefijos como `1 007755` vs `007755`, guiones y barras) y el número secundario (`Alb. ...` guardado en `Notas`), con fallback por `Base_Imponible` + `Proveedor` + fecha solo para registros antiguos sin número.
   - **Aviso inteligente de líneas tachadas / no entregadas:** detectar `[Modificado albarán/tachado: ...]` en `Notas` del albarán; si la factura mensual cobra el importe sin descontar lo tachado, resaltar automáticamente el artículo faltante y la diferencia para reclamar abono.
   - **Soporte de abonos:** emparejar PDFs de abono/rectificativa (`-X €`) con las incidencias de albaranes tachados/descuadrados.
4. **Semáforo de decisión (tolerancia mínima):**
   - **Tolerancia mínima acordada:** `±0,05 €` por redondeos de céntimos (cualquier diferencia mayor se marca para revisar).
   - **🟢 OK PARA PAGAR:** todos los albaranes figuran archivados en `Registro_Albaranes_Compras.csv` y el descuadre es ≤ tolerancia mínima (`±0,05 €`). Se registra la factura en `Registro_Facturas_Validadas.csv` y sus albaranes quedan marcados como **conciliados** (para evitar pagos duplicados y ver qué albaranes siguen pendientes de facturar a fin de mes).
   - **🟡 REVISAR DIFERENCIA:** los albaranes están, pero hay descuadre > `0,05 €` o incidencia por línea tachada sin abonar (`+X €` / `-X €`).
   - **🔴 BLOQUEADA / FALTA ALBARÁN:** algún albarán citado en la factura/relación no aparece en `Registro_Albaranes_Compras.csv` ➔ botón **«🔔 Enviar incidencia a Salva por Telegram»** con el nº de factura, proveedor y el nº de albarán exacto que falta o descuadra.

---

## 4. Prerrequisito Previo (En Curso durante Diciembre)
- Mantener `Registro_Albaranes_Compras.csv` 100 % completo y con `Num_Albaran`, `Centro`, `Base_Imponible` y `[Modificado albarán/tachado]` limpios (blindaje atómico + doble Vigilante 24/7 operativo desde el `02/12/2026`).
- Pendiente de recopilar cuando cierre mes: 1 ejemplo real en PDF de relación mensual (*Jasa*, *Pedro Díaz*, *Riscales*, *Cielo de Boca*) para afinar el extractor al 100 % antes de activar el perfil.

---

## 5. Flujo Operativo de Mayte (Oficina) y Captura de Facturas (Aprobado el 02/12/2026)

### A. Automatización de descarga y entrada de facturas a la app (2 vías combinadas)
1. **Canal automático 100 % sin intervención (Opción elegida el 03/12/2026 — segundo plano 24/7, cero clics para Mayte):**
   - **Buzón real en servidor propio (`facturas@blitzfoo.es` / `@blitzfood.es`):** al estar en servidor propio, se prioriza la descarga **automática en segundo plano 24/7** antes de que Mayte abra la app:
     1) **Vía principal 24/7:** regla de reenvío de copia desde el correo de facturas hacia una cuenta Gmail + **Google Apps Script** cada 5 min extrayendo los `.pdf`/`.zip` a **`Entrada_Facturas`** y subiéndolos directo a GitHub/App (igual que el Vigilante 24/7 de albaranes, sin tocar el buzón original y con aviso opcional en Telegram).
     2) **Respaldo IMAP en segundo plano:** chequeo periódico IMAP (`imaplib` + credenciales en `secrets.toml`/entorno local) desde el Vigilante cuando el PC esté encendido y/o auto-refresco silencioso al cargar `?perfil=facturacion`.
   - **Resultado para Mayte:** al abrir `?perfil=facturacion` no pulsa ningún botón manual; ya tiene todas las facturas nuevas cargadas instantáneamente delante.
   - **Portales web:** activar en la configuración de cuenta de los proveedores que lo permitan (*Makro*, *Coca-Cola*, etc.) el envío automático de facturas PDF hacia ese correo para que entren también solas.
2. **Portales web sin envío por email (descarga asistida en lote):**
   - Solo para portales protegidos por 2FA/SMS/CAPTCHA que no envíen PDF por email: Mayte descarga los PDFs del portal en lote y los suelta en **`Entrada_Facturas`** o los arrastra directo al Validador web.
   - *(A valorar al implementar)*: en portales estables sin CAPTCHA/2FA, estudiar descarga programada específica sin guardar contraseñas en texto plano.

### B. Rutina diaria/semanal de Mayte en `?perfil=facturacion`
1. **Acceso aislado:** entra en `?perfil=facturacion` e introduce su **PIN propio** (solo ve el Validador; cero acceso a stock, diccionario ni configuración).
2. **Carga en lote y análisis:** arrastra 1 o varios PDFs (o selecciona los llegados a `Entrada_Facturas`) y pulsa **`🔍 Comprobar Facturas contra Albaranes`**.
3. **Decisión rápida por semáforo:**
   - **🟢 VERDE (`OK PARA PAGAR`, descuadre `≤ ±0,05 €`):** pulsa **`✅ Validar y Marcar para Pago`** (se guarda en `Registro_Facturas_Validadas.csv` y sus albaranes quedan conciliados para evitar pagos duplicados) y paga directo sin consultar a Salva.
   - **🟡 AMARILLO (`REVISAR DIFERENCIA / TACHADO`):** muestra el desglose exacto (p. ej. artículo tachado no abonado `-30,83 €`), genera una **plantilla de texto lista para copiar** al correo de reclamación al proveedor y ofrece el botón **`🔔 Avisar a Salva por Telegram`**.
   - **🔴 ROJO (`BLOQUEADA / FALTA ALBARÁN`):** indica el nº de factura, proveedor, fecha, importe y nº exacto del albarán no encontrado en `Registro_Albaranes_Compras.csv`, con botón **`🔔 Avisar a Salva por Telegram`**.

---

## 6. Garantías de Seguridad y Despliegue en Modo Piloto (Anotado el 03/12/2026)
1. **Aislamiento en modo solo lectura sobre compras/stock:** `?perfil=facturacion` nunca podrá editar `Stock_Actual.csv`, `Registro_Albaranes_Compras.csv`, `Equivalencias.csv`, `Recetas.csv` ni borrar albaranes; únicamente lee compras y escribe en su histórico aislado `Registro_Facturas_Validadas.csv`.
2. **Principio «cero falsos verdes»:** ante cualquier duda (diferencia `> ±0,05 €`, suma de albaranes distinta a la base de la factura, línea `[Modificado albarán/tachado]` sin descontar, dígito ilegible, factura ya validada o albarán ya conciliado en otra factura previa), el semáforo bloquea obligatoriamente en **🟡/🔴** y jamás da **🟢**.
3. **Despliegue en Modo Piloto Paralelo (2 fases antes de pagos reales):**
   - **Fase 1 (Pruebas internas con históricos reales):** validar tú y el asistente el cruce contra facturas reales ya pagadas de noviembre/diciembre hasta clavar el 100 %.
   - **Fase 2 (Quincena en paralelo con Mayte):** durante los primeros 15 días Mayte usa el Validador en paralelo a su revisión habitual (sin delegar pagos únicamente en el semáforo) hasta comprobar 2 semanas seguidas con **0 fallos** antes de pasarlo a flujo oficial.
