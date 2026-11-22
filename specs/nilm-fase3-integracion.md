# Spec: integración NILM Fase 3 (lado telemetry)

> **Estado:** en curso · **Fecha:** 2026-11-21 · **Dueño:** orquestadora (padre), decide el dueño
> **Issue:** `datamaq-automation/datamaq#208`
> **Decisiones aplicables:** `decisions/2026-11-21_desagregacion-nilm-arquitectura-batch-diario.md` (con adenda del 2026-11-21)
> **Repos afectados:** `datamaq-telemetry` (este), `datamaq-ml` (produce el JSON)

## Contexto cruzado (certezas verificadas)

- El destino de la salida NILM es `load_activity_intervals`, no `machine_availability_events`. `machines.device_id` es UNIQUE (`src/infrastructure/sqlalchemy/models.py:288`): un medidor no puede tener dos máquinas, y NILM atribuye varias cargas por medidor.
- `load_activity_intervals` tiene `UNIQUE (device_id, start_at, end_at)` (`src/infrastructure/sqlalchemy/models_cargas.py:119`). **Consecuencia:** dos cargas distintas no pueden compartir la misma ventana exacta en un medidor.
- La cadencia permanente es de 300 s (`docs/desagregacion-cargas-nilm.md:20-22`): ~288 lecturas por medidor y día. Durante ráfagas (1–5 s, `docs/desagregacion-cargas-nilm.md:16`) el volumen sube.
- Nadie escribe `es_dato_confiable` en el código: solo la migración `alembic/versions/w7x8y9z0a1b2_add_es_dato_confiable_telemetry_instantaneous.py`, para un dispositivo de San Martín antes de 2026-09-27 17:00. Hoy el filtro casi no filtra.
- Mapeo de medidores (adenda): «Trafo arriba» → `a01b1642-ed29-4c3e-a793-f57de09504f8` (medidor «TGBT Arriba», `data/organizaciones.yml:249`); «Trafo abajo» → `ce7e5a9a-c5e8-4936-be9a-a2057ccf8b4c` («TGBT Abajo», `data/organizaciones.yml:255`).

## Dudas / decisiones pendientes del dueño

- **Divergencia de campos con datamaq-ml (pendiente de confirmar):** la rama `feat/issue-208-fase3-operativa` de `datamaq-ml` no está publicada en GitHub al momento de esta spec (404). El formato implementado usa los nombres del DTO local de ML (`nombre`, `inicio`, `fin`, `duracion_segundos`, `potencia_media_kw`, `reactiva_media_kvar`, `energia_kwh`). Ese DTO trae también `machine_id` y `cos_phi_medio`, que el contrato **rechaza**. ML debe emitir `carga_id` (UUID de `loads.id`) o `nombre` para resolver la carga.
- **Clave de la carga:** el contrato acepta `carga_id` o `nombre` (resuelto dentro del medidor). No hay salida para «NO_ATRIBUIDO» en v1: ML no debe emitir intervalos sin carga.
- **Regla de solapamiento:** el reemplazo de la ventana borra intervalos inferidos (origen `INFERIDA` o `REGLA`) del día y preserva `CORRECCION_HUMANA`.

## Repo: `datamaq-telemetry`

**Traspasada a hija:** sí · **Bloque cerrado:** no (pendiente validación E2E con datamaq-ml, diferida)

### 1. Objetivo y Contexto

**Objetivo:** que telemetry entregue un día de lecturas confiables por medidor a datamaq-ml, y que importe de vuelta el JSON de intervalos de forma idempotente a `load_activity_intervals`. Telemetry no es el motor de desagregación: solo extrae e importa.

**Alcance:**
- Extractor diario de P, Q y energía acumulada por `device_id` en la ventana argentina `[D 03:00Z, D+1 03:00Z)`, con CSV `instante,potencia_kw,reactiva_kvar,energia_kwh`.
- Contrato `nilm.intervalos.v1` y su validación.
- Importador idempotente con reemplazo de ventana en una transacción, sin pisar correcciones humanas.

**Fuera de alcance:** rediseñar `es_dato_confiable`; proyectar intervalos a `machine_availability_events` (horómetros, HMI); el motor de desagregación (vive en datamaq-ml); las unidades `datamaq-nilm.service`/`timer` (DevOps, con confirmación del dueño).

**Certezas verificadas en este repo (rutas, callers, qué borrar):**
- `src/domain/cargas/ports.py`: `RepositorioSeriePotenciaPort`, `RepositorioIntervalosActividadPort.reemplazar_ventana`.
- `src/infrastructure/sqlalchemy/repositories/intervalos_repository.py`: reemplazo de ventana existente, usado también por `src/application/use_cases/atribuir_consumo.py:192`.
- Nada se borra. `atribuir_consumo` sigue con su comportamiento (default de ventana cerrada).

**Ya hecho por el padre (no repetir):** la decisión y la adenda con destino, pipeline, claves y zona horaria.

### 2. Dominio & Puertos

- **`src/domain/cargas/ventana_diaria.py`** (nuevo): `ventana_dia_argentina(fecha) -> (desde, hasta)` en UTC, semiabierta. Desfase fijo UTC-3 (Argentina no usa horario de verano desde 2009).
- **`src/domain/cargas/value_objects.py`**: `OrigenClasificacionCarga.INFERIDA` (salida del motor NILM). Cabe en `origin VARCHAR(20)`, sin migración.
- **`src/domain/cargas/ports.py`**:
  - `RepositorioEnergiaAcumuladaPort` (nuevo): `listar_energia_acumulada_kwh(dispositivo_id, desde, hasta) -> dict[datetime, float]`. Puerto aparte para no romper los fakes de `RepositorioSeriePotenciaPort`.
  - `RepositorioIntervalosActividadPort.reemplazar_ventana(..., hasta_exclusivo=False)`: modo semiabierto. El default conserva el comportamiento existente.
- **`src/domain/cargas/exceptions.py`**: `LecturasExcedenLimiteError` (nuevo). `CargaNoEncontradaError` existente para cargas inexistentes o de otro medidor.

### 3. Casos de Uso & DTOs

- **`ExtraerLecturasDiaUseCase`** (`src/application/use_cases/extraer_lecturas_nilm.py`): pide `max_filas + 1` al repositorio y falla con `LecturasExcedenLimiteError` si vuelve con esa fila extra. Nunca trunca en silencio. Convierte W→kW y var→kvar. La energía acumulada se anexa solo en el instante coincidente, sin interpolar.
- **`formatear_csv_lecturas_nilm`** (`src/application/mappers/csv_lecturas_nilm_mapper.py`): cabecera fija, instante UTC con `Z`, valor ausente vacío (nunca 0).
- **`ContratoIntervalosNilmDTO` / `IntervaloNilmDTO` / `VentanaNilmDTO`** (`src/application/dtos/intervalos_nilm_dto.py`), Pydantic v2 con `extra="forbid"`. Validación:
  - versión `nilm.intervalos.v1`, zona `America/Argentina/Buenos_Aires`;
  - ventana igual a `ventana_dia_argentina(fecha)`;
  - intervalos dentro del día;
  - `fin > inicio` y `duracion_segundos` a 1 s de `fin - inicio`;
  - sin ventanas repetidas en el archivo;
  - `origen == "INFERIDA"`;
  - `confianza` en [0,1], `energia_kwh` y potencias no negativas;
  - sin campos desconocidos.
- **`ImportarIntervalosNilmUseCase`** (`src/application/use_cases/importar_intervalos_nilm.py`): resuelve todas las cargas antes de escribir (por `carga_id` o por `nombre`). Convierte kW→W y kvar→var. Llama a `reemplazar_ventana(..., hasta_exclusivo=True)`. Devuelve `escritos` y `omitidos_por_correccion_humana`.
- **Repositorio** (`src/infrastructure/sqlalchemy/repositories/intervalos_repository.py`, `reemplazar_ventana`): una transacción. Borra la ventana salvo `CORRECCION_HUMANA`, inserta, y ante cualquier error hace rollback. Antes de este cambio, un error dejaba los borrados sin confirmar.
- **Infraestructura de energía** (`MySQLEnergiaAcumuladaRepository`, `src/infrastructure/sqlalchemy/repositories/cargas_repository.py`).
- **Scripts (capa delgada, sin lógica):** `scripts/extraer_lecturas_nilm.py` (escribe el CSV de forma atómica, código 2 si el día excede el máximo) y `scripts/importar_intervalos_nilm.py` (con `--validar-solo`; códigos 0/1/2).

### 4. Matriz de Pruebas (RED Suite)

Todas con repositorios en memoria o SQLite en memoria (la base de test del repo). Ninguna toca MySQL real.

| Archivo | Qué cubre |
|---|---|
| `tests/unit/test_extraer_lecturas_nilm.py` (8) | Ventana semiabierta; límite+1 y exclusión de `hasta`; W→kW y var→kvar; reactiva ausente = None; energía solo en instante coincidente; exactamente el máximo no falla; superar el máximo falla; `max_filas` > 0; CSV con cabecera UTC y vacíos. |
| `tests/unit/test_extraccion_nilm_repositorio.py` (3) | Serie con Q; filtro `es_dato_confiable` y de ventana; límite; energía por instante y solo del dispositivo. |
| `tests/unit/test_intervalos_nilm_dto.py` (18) | Contrato válido; intervalos opcionales; `carga_id` opcional; versión, zona, ventana y fecha incorrectas; intervalo fuera del día; fin no posterior; duración inconsistente; tolerancia de 1 s; ventana repetida; origen distinto; campos desconocidos (`machine_id`); hora sin zona; valores fuera de rango. |
| `tests/unit/test_importar_intervalos_nilm.py` (7) | Resolución por id y por nombre; conversión de unidades; ventana semiabierta; carga de otro medidor rechaza el archivo; nombre inexistente sin escribir; conteo de correcciones omitidas; origen `INFERIDA`. |
| `tests/unit/test_importar_intervalos_repositorio.py` (7) | Round-trip de `INFERIDA`; idempotencia; no pisa `CORRECCION_HUMANA`; borde semiabierto; modo cerrado por defecto; rollback ante ventana repetida en el lote. |
| Regresión: `test_cargas_repositorio`, `test_cargas_atribucion`, `test_cargas_batch_atribucion`, `test_cargas_atribucion_reglas` | Sin cambios de comportamiento de `reemplazar_ventana` por defecto. |

**Verificación manual:** `scripts/importar_intervalos_nilm.py --validar-solo` con un JSON de muestra: exit 0 con contrato válido, exit 2 con uno inválido.

**Validación diferida (no bloquea):** E2E con datamaq-ml cuando su salida `--salida-json` esté publicada.

### 5. Desglose de Commits Atómicos Planificados

- [x] **Commit 1 (Extracción):** `e5980660` `feat(nilm): extractor diario de lecturas P, Q y energía para datamaq-ml`. Puerto de energía, ventana, caso de uso, CSV, script y tests.
- [x] **Commit 2 (Contrato):** `b9d0342c` `feat(nilm): contrato nilm.intervalos.v1 para el JSON de datamaq-ml`. DTOs y validación.
- [x] **Commit 3 (Importador):** `17de5b6b` `feat(nilm): importador idempotente de intervalos NILM a load_activity_intervals`. Enum `INFERIDA`, modo semiabierto, rollback, caso de uso, CLI y tests.
- [x] **Commit 4 (Spec):** `docs(spec): bloque datamaq-telemetry de la integración NILM fase 3 (#208)`. Este archivo.
