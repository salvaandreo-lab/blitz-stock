# 📋 Plan de Desarrollo: Perfil «Facturación» (Validador de Facturas vs Albaranes)

**Estado:** Pendiente de desarrollo (objetivo: en 1–2 semanas tras validar diciembre en `Blitz_Stock`).  
**Opción elegida:** Opción 1 — Perfil aislado **`Facturación`** dentro de la app web (Streamlit) para validar facturas sin depender del OK manual de Salva en cada documento.

---

## 1. Objetivo y Control de Acceso
- Crear un perfil / enlace directo de solo validación denominado **`Facturación`** (análogo a los accesos directos de centros, sin acceso a modificar stock, diccionario, borrados ni configuración).
- Evitar el envío continuo de emails y la comparación manual con la carpeta física de albaranes: Facturación trabaja **por excepciones** (paga directo lo que cuadra y solo escala a Salva lo que descuadra).

---

## 2. Modos Reales de Facturación por Proveedor (a soportar desde el día 1)

| Modalidad | Proveedores ejemplo | Comportamiento esperado en el Validador |
| :--- | :--- | :--- |
| **1. Factura directa en entrega (1 a 1)** | *La Vaca Rosa* (también *Makro*, *Coca-Cola*) | 1 PDF/imagen = 1 entrega. Cruce directo por `Nº Albarán / Factura`, `Proveedor`, `Centro` y `Base Imponible`. |
| **2. Facturación quincenal (~15 días)** | *Cielo de Boca* | 1 factura agrupa varios albaranes del período (`A26/...`). Extracción de la lista de albaranes incluidos + suma de bases. |
| **3. Lotes multi-factura cada 2–3 semanas** | *Morales* | Llegan varias facturas juntas en un mismo email ➔ **subida múltiple de varios PDFs/archivos a la vez** (`accept_multiple_files=True`) con informe conjunto del lote. |
| **4. Relación / factura mensual** | *Pedro Díaz*, *Riscales*, *Jasa (Joaquín Ayora)* | 1 documento largo con todos los albaranes del mes (`A26/...`, `NE26...`, `ALV26...`). Desglose tabla línea a línea albarán por albarán. |

---

## 3. Flujo Técnico Previsto
1. **Carga múltiple:** Facturación arrastra 1 o varios PDFs (o fotos) de facturas de un proveedor.
2. **Lectura IA (Gemini):** para cada documento extrae:
   - `proveedor`, `numero_factura`, `fecha_factura`, `centro` (si viene indicado).
   - `base_imponible_total`, `cuota_iva`, `total_factura`.
   - `albaranes_incluidos`: lista de `{num_albaran, fecha, base_imponible}`.
3. **Cruce automático contra `Registro_Albaranes_Compras.csv`:**
   - Busca cada `num_albaran` normalizando guiones, barras y espacios (y por `Base_Imponible` + `Proveedor` + rango de fechas si algún albarán antiguo careciera de número).
   - Calcula la suma de bases imponibles registradas frente a la base imponible de la factura.
4. **Semáforo de decisión:**
   - **🟢 OK PARA PAGAR:** todos los albaranes figuran archivados en `Registro_Albaranes_Compras.csv` y el descuadre es ≤ tolerancia (ej. `±0,15 €` por redondeos de céntimos). Se marca la factura como validada en un histórico (`Registro_Facturas_Validadas.csv`) para evitar pagos duplicados.
   - **🟡 REVISAR DIFERENCIA:** los albaranes están, pero algún importe no cuadra (`+X €` / `-X €`).
   - **🔴 BLOQUEADA / FALTA ALBARÁN:** algún albarán citado en la factura/relación no aparece en `Registro_Albaranes_Compras.csv` ➔ botón **«🔔 Enviar incidencia a Salva por Telegram»** con el nº de factura, proveedor y el nº de albarán exacto que falta o descuadra.

---

## 4. Prerrequisito Previo (En Curso durante Diciembre)
- Mantener `Registro_Albaranes_Compras.csv` 100 % completo y con `Num_Albaran`, `Centro` y `Base_Imponible` limpios (blindaje aplicado el `01/12/2026`).
