# 📋 Plan de Integración: APIs de Camarero10 ➔ Blitz_Stock

**Estado:** Pendiente de recibir las credenciales/APIs de Camarero10 (solo planificación; no implementar aún).  
**Objetivo:** Automatizar el descuento diario de stock según escandallos y el registro de ventas reales netas en **📊 Ratio Compras vs Ventas** para **Blitz Ronda Sur** y **Blitz Juan de Borbón**, con tolerancia cero a descuentos duplicados.

---

## Fase 1 — Auditoría de la API de Camarero10 (al recibir credenciales)
- Guardar tokens, claves y IDs de cada centro (**Blitz Ronda Sur** y **Blitz Juan de Borbón**) exclusivamente en `.streamlit/secrets.toml` / variables de entorno (nunca en código fuente).
- Verificar endpoints disponibles:
  1. **Totales de cierre por fecha y centro:** extraer **Base Imponible / Venta Neta (sin IVA)** para que el cálculo de **Food Cost (%)** frente a compras sin IVA sea homogéneo.
  2. **Detalle de artículos vendidos** y soporte de **modificadores/extras** (doble carne, extra bacon, cambios de guarnición, combos/menús).
  3. **Invitaciones / consumo interno / mermas:** identificar tickets a `0,00 €` para descontar su stock sin alterar el importe de ventas.

---

## Fase 2 — Diccionario TPV ➔ Escandallos (`Mapeo_Camarero10.csv`)
- Crear una tabla de equivalencias entre nombres/IDs del TPV y tus recetas en `Recetas.csv` (análogo a `Equivalencias.csv` para proveedores):
  - Permite enlazar combos (ej. *Menú Burger + Patatas + Bebida* ➔ 1 burger + 1 ración patatas + 1 bebida) y modificadores (`EXTRA CARNE` ➔ `+1` carne).
  - Si entra en caja un artículo nuevo sin enlazar, **el sistema avisa y bloquea** el cierre de ese artículo hasta vincularlo (evita pérdidas silenciosas de inventario).

---

## Fase 3 — Motor Idempotente (Prohibido descontar 2 veces)
- Crear histórico `Registro_Cierres_TPV.csv` indexado por clave única `Centro + Fecha_Operativa + ID_Cierre_TPV`.
- Cada cierre confirmado o automático se guarda mediante **commit atómico (`sync_files_batch`)** actualizando conjuntamente:
  1. Descuento de ingredientes en `Stock_Actual.csv` (respetando `Rendimiento` y unidades de inventario).
  2. Registro de venta neta (sin IVA) en `Registro_Ventas_Diarias.csv` / `Registro_Ventas_Semanales.csv`.
  3. Sello de cierre ya aplicado en `Registro_Cierres_TPV.csv`.
- Aunque se pulse sincronizar varias veces o reintente en automático, cualquier cierre ya registrado se omite y **nunca vuelve a descontar stock ni duplicar ventas**.

---

## Fase 4 — Despliegue en 2 Etapas (Asistido ➔ Automático Diario)
1. **Etapa 1 — Piloto asistido con previsualización (primeras ~2 semanas):**
   - Dentro de la pestaña **`⚡ Ventas y Cierre (Camarero10)`** en `panel.py`, botón para traer el cierre de un día/local y previsualizar: platos vendidos, venta neta e ingredientes a restar antes de confirmar.
   - Sirve para calibrar rendimientos reales en `Equivalencias.csv` / `Recetas.csv` (`GRS`, `UNIDADES`, `BOTELLAS`) antes de automatizarlo.
2. **Etapa 2 — Sincronización automática diaria en segundo plano:**
   - Ejecución programada tras cierre/madrugada para ambos locales: actualiza stock, alimenta el **Ratio Compras vs Ventas** al día y envía resumen diario a **Telegram** con ventas netas y alertas de artículos bajo stock mínimo.

---

## Puntos Críticos a Verificar Antes de Activar la Etapa 2
- Confirmar que el dato de ventas importado desde Camarero10 sea **Base Imponible (sin IVA)** igual que `Registro_Albaranes_Compras.csv`.
- Revisar rendimientos y unidades de escandallos en `Recetas.csv` y `Equivalencias.csv` para evitar desviaciones acumuladas día tras día.
