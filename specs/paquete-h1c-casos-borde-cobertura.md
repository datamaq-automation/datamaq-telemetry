# Especificación: Paquete H1-C — Casos Borde, Gauntlet y Cobertura (datamaq-telemetry)

- **Fecha:** 2026-11-09
- **Repositorio Destino:** `datamaq-telemetry`
- **Rama Temática Obligatoria:** `test/issue-183-casos-borde-y-cobertura` (creada desde `develop`)
- **Issues GitHub Vinculados:** 
  - ↗ [datamaq#183](https://github.com/datamaq-automation/datamaq/issues/183) (Manejo defensivo contra divisiones por cero en `calcular_sec_hibrido`, factor de potencia y cobertura en mappers de telemetría)
  - ↗ [datamaq#184](https://github.com/datamaq-automation/datamaq/issues/184) (Elevación de cobertura mínima en auth y planta al 85%+; validación de `sesion_ws_vigente` y saneamiento de mocks laxos `lambda: None`)
  - ↗ [datamaq#185](https://github.com/datamaq-automation/datamaq/issues/185) (Inclusión explícita de `tests/domain`, `tests/application` y `tests/infrastructure` en el gauntlet local y CI)
- **Decisión Vinculada:** ↗ [decisions/2026-11-09_estrategia-ciclo-post-tarifas-hardening-antes-de-cbm.md](file:///home/agustin/proyectos_software/datamaq/decisions/2026-11-09_estrategia-ciclo-post-tarifas-hardening-antes-de-cbm.md)

---

## 1. Objetivo y Contexto

Garantizar la resiliencia numérica del motor de cálculo y la completitud del arnés de pruebas de `datamaq-telemetry`:

1. **Gobernanza del Gauntlet Local y CI (Issue #185):**
   - Asegurar que `scripts/pre-push.sh`, `scripts/ci.sh` y `.github/workflows/ci.yml` ejecuten formalmente y sin exclusiones las pruebas de `tests/domain`, `tests/application` y `tests/infrastructure`, garantizando que la suite local ($0 costo en CI) valide la totalidad de capas antes de permitir un commit o pull request.

2. **Blindaje contra División por Cero y Casos Borde (Issue #183):**
   - Blindar `CalculadorEnpiHibridoService.calcular` (`horas_activas_proceso <= 0`, `unidades_produccion <= 0`, `energia_kwh <= 0`).
   - Blindar `AnalizadorCalidadEnergiaService` / `AnalizadorMetrologicoService` ante `fp_val <= 0.0` para recargo por factor de potencia.
   - Corregir en `payload_helpers.py` y `payload_telemetria_parser.py` la extracción de totales cuando los valores de potencia son `0.0` (eliminando la trampa de falsedad en Python `0.0 or None`).
   - Crear suites unitarias exhaustivas para `CalcularSecHibridoUseCase`, `CalculadorCoherenciaService` y `TelemetriaPayloadParser` elevando su cobertura por encima del 90%.

3. **Cobertura de Seguridad y Dominios Críticos (Issue #184):**
   - Elevar la cobertura de `vigencia_sesion.py` al 100%, incorporando pruebas directas sobre `sesion_ws_vigente` (evaluación de tokens expirados, apertura de sesión DB de vida corta, fail-close ante excepciones de base de datos e integración OAuth).
   - Sanear los tests de routers (`test_dispositivos_router.py`, `test_potencia_referencia.py`, `test_planta_estructura_router.py`, `test_analitica_planta.py`) reemplazando los mocks laxos `lambda: None` por fixtures representativas con validación real de parámetros y respuestas 403/404.

---

## 2. Dominio y Casos Borde Numéricos

1. **SEC Híbrido (`src/domain/produccion/servicios/calculador_enpi_hibrido.py`):**
   - En medición dedicada, si `horas_activas_proceso <= 0`, se asigna `potencia_med = potencia_media_kw if potencia_media_kw is not None else 0.0`, eliminando el denominador artificial `max(horas, 1e-3)`.
   - `sec_kwh_por_unidad` se evalúa estrictamente como `None` si `unidades_produccion <= 0`.
   - `ratio_desperdicio_pct` es `0.0` si `energia_kwh <= 0`.

2. **Coherencia Fasorial (`src/domain/telemetria/servicios/calculador_coherencia.py`):**
   - Promedio de errores retorna `0.0` ante lista vacía sin arrojar `ZeroDivisionError`.
   - Evaluación de degradación ante `baseline_7d == 0`: retorna `(True, 100.0)` si `promedio_hoy > 0`, o `(False, 0.0)` si no hay error.

3. **Recargo por Factor de Potencia (`src/domain/telemetria/servicios/analizador_calidad_metrologica.py`):**
   - Cálculo de recargo porcentual blindado: `round(((0.95 / fp_val) - 1.0) * 100.0, 2) if fp_val and fp_val > 0.0 and fp_val < 0.95 else 0.0`, evitando divisiones por cero cuando el FP total sea `0.0` o `None`.

---

## 3. Casos de Uso y Mappers

1. **`CalcularSecHibridoUseCase` (`src/application/use_cases/calcular_sec_hibrido.py`):**
   - Orquesta la resolución de configuración de máquina desde `repo_proceso`, delegando ordenadamente en `CalculadorEnpiHibridoService.calcular`.
   - Soporta fallback declarativo o configuración por defecto (TGBT-GENERAL a 15 kW).

2. **`TelemetriaPayloadParser` y `payload_helpers`:**
   - La función `_primer_no_nulo` sustituye operadores encadenados `or`, asegurando que `0.0` se interprete como valor métrico válido y no como ausencia de dato.
   - Soporte extendido para diccionarios `phases`, `fases` y listas de elementos `f`.

---

## 4. Infraestructura, Auth y Validación de Planta

1. **`vigencia_sesion.py` (`src/infrastructure/fastapi/vigencia_sesion.py`):**
   - `sesion_ws_vigente` valida en primer término el claim `exp`. Si está vencido, rechaza inmediatamente.
   - Adquiere sesión de DB mediante el generador provisto en `app.dependency_overrides` y garantiza su cierre en el bloque `finally`.
   - Atrapa cualquier excepción operacional retornando `False` (fail-close) y registrando una advertencia estructurada.
   - Soporta marcas de tiempo naive en `sesiones_revocadas_antes_de` asignando `timezone.utc`.

2. **Saneamiento de Mocks de Seguridad en Routers:**
   - Erradicación de `app.dependency_overrides[...] = lambda: None` en validaciones de ownership y acceso a plantas.
   - Introducción de fixtures funcionales representativas que validan los identificadores pasados (`device_id`, `dispositivo_id`, `planta_id`) y rechazan con 404 o 403 cuando corresponde.

---

## 5. Estrategia de Testing y Cobertura ($0 Tokens CI)

- **Suites Creadas y Extendidas:**
  - `tests/unit/test_calcular_sec_hibrido.py` (100% de cobertura en use case y 96% en servicio de dominio).
  - `tests/unit/test_calculador_coherencia.py` (100% de cobertura).
  - `tests/unit/test_payload_telemetria_parser_exhaustivo.py` (92% de cobertura en parser y 91% en helpers).
  - `tests/unit/test_ws_revalida_sesion.py` (100% de cobertura en `vigencia_sesion.py`).
- **Gauntlet Integral:**
  - Ejecución de `tests/unit`, `tests/domain`, `tests/application` y `tests/infrastructure` con umbral mínimo global del 85%.
  - Pyright en modo estricto: 0 errores.
  - Linter Ruff y formateo en 100% verde.
