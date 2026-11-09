# Especificación: Paquete H1-B — Integridad de Datos y Aislamiento de Planta (datamaq-telemetry)

- **Fecha:** 2026-11-09
- **Repositorio Destino:** `datamaq-telemetry`
- **Rama Temática Obligatoria:** `fix/issue-180-integridad-decimal-y-aislamiento` (creada desde `origin/develop`)
- **Issues GitHub Vinculados:**
  - ↗ [datamaq#180](https://github.com/datamaq-automation/datamaq/issues/180) (Consistencia de tipos Decimal en SQL de facturas y cálculos económicos; validación estricta en parser sin totales en 0.0)
  - ↗ [datamaq#181](https://github.com/datamaq-automation/datamaq/issues/181) (Fail-close en la ingesta de telemetría ante planta u organización suspendida)
  - ↗ [datamaq-telemetry#87](https://github.com/datamaq-automation/datamaq-telemetry/issues/87) (Deduplicación de alertas y supresión de ráfagas en calidad de energía)
- **Decisión Vinculada:** ↗ [decisions/2026-11-09_estrategia-ciclo-post-tarifas-hardening-antes-de-cbm.md](file:///home/agustin/proyectos_software/datamaq/decisions/2026-11-09_estrategia-ciclo-post-tarifas-hardening-antes-de-cbm.md)

---

## 1. Objetivo y Contexto

Implementar el paquete H1-B de integridad contable y observabilidad defensiva en el núcleo de backend y telemetría:
1. **Precisión Contable y Validación en Parser (Issue #180):** Estandarizar la precisión contable de `Decimal` en el dominio y repositorio SQL de facturas de distribuidora, eliminando la asunción silenciosa de `importe_total_ars = 0.0` si el parser de PDF no localiza el total a pagar en liquidaciones de Edelap o Cammesa.
2. **Fail-Close en Ingesta MQTT (Issue #181):** Garantizar el aislamiento y fail-close defensivo en el pipeline de ingesta (`IngestarTelemetriaUseCase`), descartando inmediatamente cualquier lectura proveniente de un dispositivo, planta o entidad suspendida (`esta_activo is False`), sin persistir en base de datos ni emitir eventos por WebSocket, emitiendo un log structured `info`.
3. **Supresión de Ráfagas y Cooldown en Alertas (Issue telemetry#87):** Evitar saturación de almacenamiento y ruido operacional limitando la emisión de logs repetitivos para alertas activas de calidad de energía mediante un servicio de supresión de ráfagas con ventana de enfriamiento de 1 hora.

---

## 2. Dominio y Puertos

1. **Parser y Excepciones de Facturas (`src/infrastructure/pdfplumber/parser_factura_distribuidora.py`):**
   - Cuando el parser no localiza el total a pagar en una factura de potencia (Edelap) o de energía (Cammesa), debe fallar explícitamente lanzando `FacturaDistribuidoraIlegibleError` en lugar de asignar `importe_total_ars = 0.0` o `None`.
   - Preservar `Decimal` en la capa de dominio y persistencia para importes monetarios y cálculos de recargos (Res. ENRE 303/2025 y ENRE 628/2024).

2. **Aislamiento en Ingesta (`src/application/use_cases/ingestar_telemetria.py`):**
   - Al recibir telemetría (tópicos estándar o por bloque multimedidor Pro15), tras resolver el `Dispositivo`, verificar `dispositivo.esta_activo`.
   - Si `not dispositivo.esta_activo`:
     - Retornar de inmediato sin almacenar en `repo_telemetria`.
     - No emitir en vivo por WebSockets (`publicador.publicar_telemetria_en_vivo`).
     - Emitir log estructurado a nivel `info` con identificador `telemetria_descartada_entidad_suspendida`, `dispositivo_id` y mensaje descriptivo `"Telemetría descartada: planta o entidad suspendida"`.

3. **Supresor de Ráfagas de Alertas (`src/domain/telemetria/servicios/supresor_rafagas_alertas.py`):**
   - Servicio de dominio puro `SupresorRafagasAlertasService` con memoria en proceso acotada y ventana de cooldown configurable (default: 3600 segundos = 1 hora).
   - Clave de tracking: `(dispositivo_id, tipo_alerta)`.
   - Determina si un evento de alerta debe registrarse en logs (`debe_loguear_alerta`) basándose en flanco de subida (primera ocurrencia tras estar inactiva) o superación de la ventana de enfriamiento mientras persista activa.

---

## 3. Casos de Uso y Procesadores

- **`IngestarTelemetriaUseCase` (`src/application/use_cases/ingestar_telemetria.py`):**
  - Mover la publicación en vivo de telemetría posterior a la resolución y validación de actividad del dispositivo.
  - Interceptar `not dispositivo.esta_activo` tanto en `ejecutar` como en `procesar_con_dispositivo` (cubriendo llamadas delegadas desde `IngestarPro15UseCase`).
- **`ProcesadorAlertasIngesta` (`src/application/use_cases/ingesta/procesador_alertas_ingesta.py`):**
  - Integra `SupresorRafagasAlertasService` antes de invocar `logger.warning("alerta_calidad_energia_detectada", ...)`.
  - Cuando la alerta cesa o se normaliza, notifica al supresor para resetear el estado y permitir logging inmediato ante una nueva incidencia.

---

## 4. Infraestructura y Adaptadores

- **Serialización DTO:** Se mantiene compatibilidad de salida JSON con `float` en los DTOs de API pública consumidos por la aplicación frontend, mientras que el almacenamiento SQL y las fórmulas de recargo operan con precisión `Decimal`.
- **Concurrencia de Estado Local:** El cache del supresor de ráfagas opera en memoria volátil de proceso de forma segura y liviana, sin requerir migraciones adicionales de base de datos.

---

## 5. Estrategia de Testing y Verificación ($0 Tokens)

- **Unit Tests:**
  - `tests/unit/test_parser_factura_distribuidora.py`: Valida que facturas con campos de total faltantes o corruptos levanten `FacturaDistribuidoraIlegibleError` y no produzcan importes cero silenciosos.
  - `tests/unit/test_ingesta_fail_close_inactivo.py`: Certifica el descarte completo de telemetría (MySQL y WebSockets) y emisión de log `info` ante entidades inactivas.
  - `tests/unit/test_supresor_rafagas_alertas.py`: Verifica el enfriamiento de 1h y detección por flanco de alertas repetidas.
- **Validaciones Automatizadas Locales:**
  - `scripts/verify_architecture.py` & `scripts/verify_code_size.py`: Conformidad con Clean Architecture y topes de líneas.
  - `ruff check` & `ruff format`: Sin advertencias ni infracciones de estilo.
  - `pyright`: Cero errores de tipado en `src/`.
  - `APP_ENV=test ./scripts/pre-push.sh`: Gauntlet completo en verde.
