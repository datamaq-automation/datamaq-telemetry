# Especificación Técnica: Aislamiento del Catálogo MCP y Certificación de Tool #1

- **Fecha:** 2026-11-12
- **Estado:** ESPECIFICACIÓN TÉCNICA APROBADA
- **Issues Vinculadas:** ↗ [datamaq-telemetry#195](https://github.com/datamaq-automation/datamaq-telemetry/issues/195) (Epic), ↗ [datamaq-telemetry#196](https://github.com/datamaq-automation/datamaq-telemetry/issues/196) (Tool #1).
- **Decisiones Vinculadas:** ↗ [/home/agustin/proyectos_software/datamaq/decisions/2026-11-11_mcp-lanzamiento-escalonado-tool-por-tool.md](file:///home/agustin/proyectos_software/datamaq/decisions/2026-11-11_mcp-lanzamiento-escalonado-tool-por-tool.md).

---

## 1. Objetivo Técnico

Implementar el aislamiento del catálogo del servidor FastMCP en `datamaq-telemetry`, desacoplando las 8 herramientas preliminares no certificadas hacia un módulo de staging (`tools/mcp/staging.py`), y certificar rigurosamente la **Tool #1 (`datamaq_optimizar_capacidad_convenida`)** junto a la herramienta base de descubrimiento (**`datamaq_listar_plantas`**).

---

## 2. Alcance y Arquitectura de Módulos

### 2.1 Servidor Activo (`tools/mcp/server.py`)
En el servidor FastMCP montado en producción y expuesto vía SSE/stdio, solo deben figurar registradas con `@mcp.tool()` dos herramientas:
1. `datamaq_listar_plantas(ctx: Context | None = None)`: Bootstrap para descubrimiento de organizaciones, plantas e identificadores.
2. `datamaq_optimizar_capacidad_convenida(planta_id: str, ctx: Context | None = None)`: Recomendador analítico de potencia contratada en kW, ahorro económico anual en $ ARS y encuadre en Res. ENRE 303/2025.

### 2.2 Módulo de Staging (`tools/mcp/staging.py`)
Las 8 herramientas preliminares restantes se trasladan a este archivo sin decoradores `@mcp.tool()`, preservando sus funciones puras, tipado estricto y lógica para su posterior certificación individual:
- `datamaq_consultar_potencia_reciente`
- `datamaq_consultar_energia_periodo`
- `datamaq_analizar_capacitores`
- `datamaq_consultar_alertas`
- `datamaq_consultar_penalizaciones`
- `datamaq_consultar_facturas_distribuidora`
- `datamaq_auditar_balance_factura`
- `datamaq_diagnosticar_anomalias_electricas`

---

## 3. Contrato y Especificación de Tool #1

### 3.1 Entrada
- `planta_id: str`: Identificador lógico de la planta (ej. `"durax_avellaneda"` o UUID).
- `ctx: Context | None`: Contexto FastMCP para extracción transparente del token Bearer del cliente.

### 3.2 Docstring Semántico para LLM
El docstring de `datamaq_optimizar_capacidad_convenida` en `tools/mcp/server.py` debe optimizarse para que cualquier LLM comprenda con precisión:
- **Propósito:** Evalúa el histórico oficial de facturación de la distribuidora concesionaria (Edesur, Edelap, Edenor) para calcular la capacidad convenida (potencia contratada en kW) óptima que minimiza el costo eléctrico esperado.
- **Normativa:** Aplica la solución analítica de cuantil 1/3 (percentil 33.3) según la Resolución ENRE 303/2025 (relación de recargo por exceso de potencia k = 1.5).
- **Parámetros:** `planta_id` (debe ser obtenido previamente con `datamaq_listar_plantas`).
- **Interpretación de la Respuesta:**
  - `csc_actual_kw`: Capacidad contratada actual declarada en la acometida.
  - `csc_recomendada_kw`: Capacidad óptima recomendada calculada.
  - `ahorro_anual_estimado_ars`: Ahorro proyectado anual en pesos argentinos ($ ARS). Si es `0.0` y `meses_analizados == 0`, advertir al usuario que se requiere cargar al menos una factura oficial de distribuidora para liquidar el ahorro monetario.
  - `descargo_legal`: Recordar siempre al usuario que la recomendación técnica es informativa y que cualquier cambio contractual ante la distribuidora rige bajo los plazos mínimos estipulados por el reglamento de suministro.

---

## 4. Adaptación de la Suite de Pruebas

Para garantizar que el Gauntlet local (`APP_ENV=test ./scripts/pre-push.sh`) pase 100% verde sin regresiones:

1. **`tools/mcp/test_server.py`:**
   - Ajustar imports para importar únicamente `datamaq_listar_plantas` y `datamaq_optimizar_capacidad_convenida` desde `tools.mcp.server`.
   - En `test_herramientas_registradas`, acotar el set de herramientas esperadas a exactamente 2: `{"datamaq_listar_plantas", "datamaq_optimizar_capacidad_convenida"}`.
   - En `test_ninguna_herramienta_expone_direccion_ni_coordenadas`, parametrizar únicamente las 2 herramientas activas.
   - En `test_aislamiento_multitenant_rechaza_planta_ajena`, validar el rechazo HTTP 403 invocando `datamaq_optimizar_capacidad_convenida`.
2. **`tools/mcp/test_staging.py`:**
   - Crear suite de pruebas para verificar las 8 herramientas en staging mediante invocación directa con mocks de API.
3. **`tests/integration/test_mcp_fastapi_mount.py`:**
   - En `test_mcp_listar_herramientas_via_http`, verificar que `tools/list` exponga `"datamaq_listar_plantas"` y `"datamaq_optimizar_capacidad_convenida"`, y que no contenga herramientas no certificadas.

---

## 5. Criterios de Aceptación
1. `tools/mcp/server.py` expone exactamente 2 herramientas en el listado MCP.
2. Linters (`ruff check .`), formato (`ruff format --check .`) y tipado estricto (`pyright`) superados con 0 errores y 0 advertencias.
3. Límites de tamaño de código (`verify_code_size.py`) respetados.
4. Gauntlet local 7/7 superado (`APP_ENV=test ./scripts/pre-push.sh`) con cobertura >=85%.
