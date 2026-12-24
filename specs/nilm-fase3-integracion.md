# Spec: integración NILM Fase 3 (lado telemetry)

> **Estado:** en construcción (falta la prueba de punta a punta con `datamaq-ml`) · **Fecha:** 2026-11-21 · **Dueño:** orquestadora (padre), decide el dueño
> **Issue:** `datamaq-automation/datamaq#208`
> **Decisiones aplicables:** `decisions/2026-11-21_desagregacion-nilm-arquitectura-batch-diario.md` (con adenda del 2026-11-21)
> **Repos afectados:** `datamaq-telemetry` (este), `datamaq-ml` (produce el JSON; PR #1 mergeado en `develop`, `e9ad9703`)

## Contexto cruzado (certezas verificadas)

- El destino de la salida NILM es `load_activity_intervals`, no `machine_availability_events`. `machines.device_id` es UNIQUE (`src/infrastructure/sqlalchemy/models.py:288`): un medidor no puede tener dos máquinas, y NILM atribuye varias cargas por medidor.
- `load_activity_intervals` tiene `UNIQUE (device_id, start_at, end_at)` (`src/infrastructure/sqlalchemy/models_cargas.py:119`). **Consecuencia:** dos cargas distintas no pueden compartir la misma ventana exacta en un medidor. El contrato acepta ventanas repetidas, y la importación omite la colisión y la reporta (ver «Dudas»).
- La cadencia permanente es de 300 s (`docs/desagregacion-cargas-nilm.md:20-22`): ~288 lecturas por medidor y día. Durante ráfagas (1–5 s, `docs/desagregacion-cargas-nilm.md:16`) el volumen sube.
- Nadie escribe `es_dato_confiable` en el código: solo la migración `alembic/versions/w7x8y9z0a1b2_add_es_dato_confiable_telemetry_instantaneous.py`, para un dispositivo de San Martín antes de 2026-09-27 17:00. Hoy el filtro casi no filtra.
- Mapeo de medidores (adenda): «Trafo arriba» → `a01b1642-ed29-4c3e-a793-f57de09504f8` (medidor «TGBT Arriba», `data/organizaciones.yml:249`); «Trafo abajo» → `ce7e5a9a-c5e8-4936-be9a-a2057ccf8b4c` («TGBT Abajo», `data/organizaciones.yml:255`).
- Formato fijado por datamaq-ml (PR #1, `e9ad9703`): entrada `<MEDICIONES_CSV_DIR>/<device-id>_<AAAA-MM-DD>.csv`; salida JSON `nilm.intervalos.v1` con claves exactas.

## Dudas / decisiones pendientes del dueño

- **Resuelto:** el contrato sigue el JSON fijado por datamaq-ml (su test de contrato). La versión inicial de este bloque usaba otros nombres y se reemplazó en `2b3ff2ca`.
- **Confirmación de firmas (resuelto):** el camino que promueve `INFERIDA` a `CONFIRMADA` lo hace un operador, por el endpoint `POST /api/v1/cargas/{carga_id}/firma/confirmar` (ver sección «Contrato de confirmación de firma»). Hasta que haya firmas confirmadas, el exportador devuelve código 2 y el pipeline se detiene en el paso 1.
- **Carga con `load_id` nulo:** no se inserta; se cuenta en `omitidos_sin_carga` y se reporta en el log. Decisión tomada en la implementación, a confirmar por el padre: la alternativa es crear un `NO_ATRIBUIDO`.
- **Mismas ventanas en dos cargas (límite conocido):** la unicidad `(device_id, start_at, end_at)` no permite dos cargas con el mismo inicio y fin en un medidor. La importación conserva la primera, omite la colisión y la reporta con un WARNING (`device_id`, inicio, fin y ambas cargas). El resto del día se importa igual. El proceso termina con código 4 («importado con omisiones») para que DevOps lo vea. **No hay migración de la clave**: corregirlo exige incluir `load_id` en la UNIQUE, y queda para otro issue.

## Repo: `datamaq-telemetry`

**Traspasada a hija:** sí · **Bloque cerrado:** no (pendiente validación E2E con datamaq-ml, diferida)

### 1. Objetivo y Contexto

**Objetivo:** que telemetry entregue un día de lecturas confiables por medidor a datamaq-ml, y que importe de vuelta el JSON de intervalos de forma idempotente a `load_activity_intervals`. Telemetry no es el motor de desagregación: solo extrae e importa.

**Alcance:**
- Extractor diario de P, Q y energía acumulada por `device_id` en la ventana argentina `[D 03:00Z, D+1 03:00Z)`, con CSV `instante,potencia_kw,reactiva_kvar,energia_kwh`, nombrado `<device-id>_<AAAA-MM-DD>.csv`.
- Contrato `nilm.intervalos.v1` y su validación, con la forma fijada por datamaq-ml.
- Importador idempotente con reemplazo de ventana en una transacción, sin pisar correcciones humanas.

**Fuera de alcance:** rediseñar `es_dato_confiable`; proyectar intervalos a `machine_availability_events` (horómetros, HMI); el motor de desagregación (vive en datamaq-ml); las unidades `datamaq-nilm.service`/`timer` (DevOps, con confirmación del dueño).

**Certezas verificadas en este repo (rutas, callers, qué borrar):**
- `src/domain/cargas/ports.py`: `RepositorioSeriePotenciaPort`, `RepositorioIntervalosActividadPort.reemplazar_ventana`.
- `src/infrastructure/sqlalchemy/repositories/intervalos_repository.py`: reemplazo de ventana existente, usado también por `src/application/use_cases/atribuir_consumo.py:192`.
- Nada se borra. `atribuir_consumo` conserva su comportamiento (default de ventana cerrada).

**Ya hecho por el padre (no repetir):** la decisión y la adenda con destino, pipeline, claves y zona horaria; el PR #1 de datamaq-ml.

### 2. Dominio & Puertos

- **`src/domain/cargas/ventana_diaria.py`** (nuevo): `ventana_dia_argentina(fecha) -> (desde, hasta)` en UTC, semiabierta. Desfase fijo UTC-3 (Argentina no usa horario de verano desde 2009).
- **`src/domain/cargas/value_objects.py`**: `OrigenClasificacionCarga.INFERIDA` (salida del motor NILM). Cabe en `origin VARCHAR(20)`, sin migración.
- **`src/domain/cargas/ports.py`**:
  - `RepositorioEnergiaAcumuladaPort` (nuevo): `listar_energia_acumulada_kwh(dispositivo_id, desde, hasta) -> dict[datetime, float]`. Puerto aparte para no romper los fakes de `RepositorioSeriePotenciaPort`.
  - `RepositorioIntervalosActividadPort.reemplazar_ventana(..., hasta_exclusivo=False)`: modo semiabierto. El default conserva el comportamiento existente.
- **`src/domain/cargas/exceptions.py`**: `LecturasExcedenLimiteError` (nuevo). `CargaNoEncontradaError` existente para cargas inexistentes o de otro medidor.

### 3. Casos de Uso & DTOs

- **`ExtraerLecturasDiaUseCase`** (`src/application/use_cases/extraer_lecturas_nilm.py`): pide `max_filas + 1` al repositorio y falla con `LecturasExcedenLimiteError` si vuelve con esa fila extra. Nunca trunca en silencio. Convierte W→kW y var→kvar. La energía acumulada se anexa solo en el instante coincidente, sin interpolar.
- **`formatear_csv_lecturas_nilm` y `nombre_archivo_mediciones`** (`src/application/mappers/csv_lecturas_nilm_mapper.py`): cabecera fija, instante UTC con `Z`, valor ausente vacío (nunca 0), nombre `<device-id>_<AAAA-MM-DD>.csv`.
- **Contrato `nilm.intervalos.v1`** (`src/application/dtos/intervalos_nilm_dto.py`), Pydantic v2 con `extra="forbid"` en todos los niveles:
  - Raíz: `contrato`, `generado_en_utc`, `fecha_local`, `zona_horaria`, `ventana_utc`, `medidor`, `cargas`.
  - `medidor`: `device_id`, `etiqueta_ml`, `ultima_lectura_utc` (nula o dentro del día).
  - `cargas[]`: `load_id` (uuid o nulo), `nombre`, `intervalos[]`.
  - Intervalo: `inicio_utc`, `fin_utc`, `horas` (4 decimales, validado contra `fin - inicio` con 1 s de tolerancia), `energia_kwh_medida` ≥ 0, `potencia_media_kw` ≥ 0, `delta_reactiva_kvar` (nulo o número), `confianza` en [0,1], `origen` = `INFERIDA`.
  - Validación de archivo: ventana igual a `ventana_dia_argentina(fecha_local)`; intervalos dentro del día; las ventanas repetidas entre cargas se aceptan aquí y se resuelven al importar.
- **`ImportarIntervalosNilmUseCase`** (`src/application/use_cases/importar_intervalos_nilm.py`):
  - Verifica antes de escribir las cargas con `load_id`: deben existir y pertenecer al medidor. Si una falla, se rechaza el archivo entero.
  - `load_id` nulo: no se inserta, se cuenta en `omitidos_sin_carga`.
  - Convierte kW→W y kvar→var. Llama a `reemplazar_ventana(..., hasta_exclusivo=True)`.
  - Devuelve `escritos`, `omitidos_por_correccion_humana` y `omitidos_sin_carga`.
- **Repositorio** (`src/infrastructure/sqlalchemy/repositories/intervalos_repository.py`, `reemplazar_ventana`): una transacción. Borra la ventana salvo `CORRECCION_HUMANA`, inserta, y ante cualquier error hace rollback. Antes de este cambio, un error dejaba los borrados sin confirmar.
- **Infraestructura de energía** (`MySQLEnergiaAcumuladaRepository`, `src/infrastructure/sqlalchemy/repositories/cargas_repository.py`).
- **Exportador de firmas** (`ExportarFirmasConfirmadasUseCase`, solo lectura): cargas activas del medidor con firma `CONFIRMADA`, en el catálogo `--firmas` de datamaq-ml. Claves exactas: `machine_id`, `nombre`, `potencia_nominal_kw`, `reactiva_tipica_kvar`, `tolerancia_kw`, `load_id`. `machine_id` y `load_id` valen el `loads.id`. La potencia es la de la firma (no la de placa). La tolerancia es la dispersión medida, con el default de datamaq-ml (5.0 kW) si no hay dispersión, y la carga se reporta. Sin firmas confirmadas falla con código 2 y no escribe archivo. `umbral_marcha_kw` no se exporta (default de datamaq-ml).
- **Pipeline diario** (`scripts/nilm_diario.sh`): por cada dispositivo, encadena firmas → extracción → `./run.sh disaggregate --firmas --salida-json` de datamaq-ml → importación. Es el punto de entrada del timer de DevOps.
  - Dispositivos: sin `NILM_DEVICE_ID` ni `NILM_DISPOSITIVOS`, la lista sale de `scripts/listar_dispositivos_nilm.py`: los medidores con al menos una carga activa con firma `CONFIRMADA`. Esa confirmación es el gate del NILM.
  - Un dispositivo con error no frena a los demás. Al final hay un resumen por dispositivo.
  - Código de salida: el primero que falló; si no hubo fallas, 4 si alguna importación tuvo colisiones omitidas; si no, 0. Sin dispositivos para procesar, 2.
  - Configuración por variables de entorno obligatorias: `NILM_WORK_DIR` y `NILM_ML_DIR`. `NILM_DRY_RUN=1` imprime sin ejecutar ni consultar la base.
- **Scripts (capa delgada, sin lógica):**
  - `scripts/extraer_lecturas_nilm.py`: `--salida-dir` (nombre automático) o `--salida` (ruta exacta). Escribe de forma atómica. Código 2 si el día excede el máximo.
  - `scripts/importar_intervalos_nilm.py`: `--archivo`, con `--validar-solo`. Códigos 0 / 1 / 2.

### 4. Matriz de Pruebas (RED Suite)

Todas con repositorios en memoria o SQLite en memoria (la base de test del repo). Ninguna toca MySQL real. Total: 47 tests nuevos.

| Archivo | Tests | Qué cubre |
|---|---|---|
| `tests/unit/test_extraer_lecturas_nilm.py` | 9 | Ventana semiabierta; límite+1 y exclusión de `hasta`; W→kW y var→kvar; reactiva ausente = None; energía solo en instante coincidente; exactamente el máximo no falla; superar el máximo falla; `max_filas` > 0; CSV con cabecera UTC y vacíos. |
| `tests/unit/test_nombre_archivo_mediciones.py` | 1 | Nombre `<device-id>_<AAAA-MM-DD>.csv`. |
| `tests/unit/test_extraccion_nilm_repositorio.py` | 3 | Serie con Q; filtro `es_dato_confiable` y de ventana; límite; energía por instante y solo del dispositivo. |
| `tests/unit/test_intervalos_nilm_dto.py` | 20 | Contrato válido y forma; `load_id` nulo; cargas y última lectura vacías; reactiva nula; versión, zona, ventana y fecha incorrectas; última lectura fuera del día; intervalo fuera del día; fin no posterior; `horas` inconsistente; tolerancia al redondeo; ventana repetida entre cargas aceptada; origen distinto; campos de más en intervalo y raíz (`machine_id`, `cos_phi_medio`); hora sin zona; valores fuera de rango. |
| `tests/unit/test_importar_intervalos_nilm.py` | 11 | Resolución por `load_id`; conversión de unidades y origen `INFERIDA`; ventana semiabierta y medidor; reactiva nula; carga de otro medidor rechaza el archivo; `load_id` inexistente sin escribir; `load_id` nulo omitido y contado; correcciones humanas contadas; colisión de ventana (se conserva la primera, se omite la segunda y se reporta; el resto se importa); sin colisiones la lista queda vacía. |
| `tests/unit/test_exportar_firmas_confirmadas.py` | 10 | Solo `CONFIRMADA` de cargas activas (y no las de otro medidor); potencia y reactiva a kW y kvar; reactiva no medida = 0.0; `machine_id` = `load_id` = `loads.id`; tolerancia desde la dispersión; sin dispersión, default y reporte; sin firmas confirmadas falla; DTO rechaza potencia no positiva; claves exactas del catálogo. |
| `tests/unit/test_firma_confirmada_repositorio.py` | 2 | Una fila con `signature_source = 'CONFIRMADA'` se lee sin error; un origen fuera del enum sigue siendo error. |
| `tests/unit/test_importar_intervalos_repositorio.py` | 6 | Round-trip de `INFERIDA`; idempotencia; no pisa `CORRECCION_HUMANA`; borde semiabierto; modo cerrado por defecto; rollback ante ventana repetida en el lote. |
| Regresión: `test_cargas_repositorio`, `test_cargas_atribucion`, `test_cargas_batch_atribucion`, `test_cargas_atribucion_reglas` | existentes | Sin cambios de comportamiento de `reemplazar_ventana` por defecto. |

**Verificación manual:** `scripts/importar_intervalos_nilm.py --validar-solo` con un JSON de muestra en la forma final: exit 0 con contrato válido, exit 2 con uno inválido.

**Validación diferida (no bloquea):** E2E con datamaq-ml sobre un día real, cuando la salida `--salida-json` se use en producción.

### 5. Desglose de Commits Atómicos Planificados

- [x] **Commit 1 (Extracción):** `e5980660` `feat(nilm): extractor diario de lecturas P, Q y energía para datamaq-ml`. Puerto de energía, ventana, caso de uso, CSV, script y tests.
- [x] **Commit 2 (Contrato v1):** `b9d0342c` `feat(nilm): contrato nilm.intervalos.v1 para el JSON de datamaq-ml`. Reemplazado en el commit 6.
- [x] **Commit 3 (Importador v1):** `17de5b6b` `feat(nilm): importador idempotente de intervalos NILM a load_activity_intervals`. Enum `INFERIDA`, modo semiabierto, rollback. Las piezas de repositorio siguen vigentes.
- [x] **Commit 4 (Spec v1):** `7c500fa4` `docs(spec): bloque datamaq-telemetry de la integración NILM fase 3 (#208)`.
- [x] **Commit 5 (Nombre de archivo):** `c58123e9` `feat(nilm): nombrar el CSV de mediciones como lo espera datamaq-ml`. `--salida-dir`.
- [x] **Commit 6 (Contrato final):** `2b3ff2ca` `feat(nilm): alinear el contrato nilm.intervalos.v1 con el JSON final de datamaq-ml`. DTO, caso de uso, CLI y tests reescritos a la forma fijada por datamaq-ml.
- [x] **Commit 7 (Spec):** `docs(spec): actualizar el bloque NILM a la forma final de datamaq-ml`. Este archivo con el contrato final.
- [x] **Commit 8 (Colisiones, PR #279, `4c09c3e8`):** la colisión de ventana se omite y se reporta; código de salida 4; sin migración de la clave.
- [x] **Commit 9 (Enum CONFIRMADA):** `6cfd1e7f` `feat(cargas): reconocer la firma CONFIRMADA en el dominio`.
- [x] **Commit 10 (Exportador):** `c9a10282` `feat(nilm): exportador de firmas confirmadas al catálogo --firmas de datamaq-ml`.
- [x] **Commit 11 (CLI y pipeline):** `d7f1dcf0` `feat(nilm): CLI del exportador y pipeline diario nilm_diario.sh`.
- [x] **Commit 12 (Caso de uso de confirmación):** `7771d1d7` `feat(cargas): caso de uso para confirmar una firma INFERIDA`.
- [x] **Commits 14 y 15 (Dispositivos del NILM):** `06f9718c` listado de dispositivos con firma CONFIRMADA como gate; `b00938b1` `nilm_diario.sh` itera esa lista y propaga el peor código. `5ff4d854` borra el caso de uso `ConsultarMaquinasInferida` sin uso.
- [x] **Commit 13 (Ruta de confirmación):** `f2d8526e` `feat(cargas): ruta POST /firma/confirmar para que un operador confirme la firma`, más la documentación de 404 y 409 en OpenAPI.

## Contrato de confirmación de firma (para app-datamaq)

Un operador confirma la firma que infirió el motor: pasa de `INFERIDA` a `CONFIRMADA`. Es la única forma en que una firma entra al catálogo de datamaq-ml.

**Endpoint:** `POST /api/v1/cargas/{carga_id}/firma/confirmar`

**Autorización:**
- Token válido (cookie `datamaq_token` o `Authorization: Bearer`).
- Rol `superadmin` u `operador`. Cualquier otro rol recibe 403.
- La carga tiene que ser de la organización del token. Si no, 404 (no se revela que exista).

**Body (opcional, JSON, sin campos extra):**

| Campo | Tipo | Regla |
|---|---|---|
| `potencia_nominal_kw` | número o null | > 0. Reemplaza la potencia de la firma (kW). |
| `tolerancia_kw` | número o null | > 0. Reemplaza la dispersión de la firma (kW). |

Sin body, o con `null` en ambos campos, la firma se confirma tal como la infirió el motor. La dispersión no puede superar a la potencia: si el ajuste lo rompe, responde 422 y no guarda.

**Respuestas:**

| Código | Cuándo | Efecto |
|---|---|---|
| `200` | La firma era `INFERIDA` y pasó a `CONFIRMADA`. | Guarda y audita. |
| `200` | La firma ya era `CONFIRMADA` (idempotente). | No guarda, no audita, ignora el body. |
| `404` | La carga no existe o es de otra organización. | Nada. |
| `409` | La carga no tiene firma, o su firma es `CHAPA` o `CAMPANA`. | Nada. |
| `403` | El rol no es `superadmin` ni `operador`. | Nada. |
| `422` | Body inválido (campo desconocido, valor fuera de rango). | Nada. |

**Respuesta 200:** el `CargaResponseDTO` completo de la carga (mismo esquema que `GET /api/v1/cargas/{carga_id}`). Con la firma ya en origen `CONFIRMADA`.

**Auditoría:** solo las transiciones reales. Categoría `METROLOGIA`, acción `FIRMA_CONFIRMADA`, recurso `carga` con su id, y actor del token. Un fallo al escribir la auditoría se loguea y no cambia la respuesta.

**Ejemplo:**

```
POST /api/v1/cargas/5f0c2a7e-1b9d-4c3a-9e2f-7a6b5c4d3e2f/firma/confirmar
Content-Type: application/json

{ "potencia_nominal_kw": 37.0, "tolerancia_kw": 2.5 }
```

**Esquemas (OpenAPI de FastAPI, `components.schemas`):**
- `ConfirmarFirmaRequestDTO`: `potencia_nominal_kw` (number | null, exclusiveMinimum 0), `tolerancia_kw` (number | null, exclusiveMinimum 0), `additionalProperties: false`.
- `CargaResponseDTO`: el mismo que ya consume la app.

**Límite conocido:** el origen `CAMPANA` (medida sobre el equipo) tampoco se confirma por este endpoint: ya es más confiable que una inferida. Si el dueño quiere promover una `CAMPANA` a `CONFIRMADA`, es un cambio de regla aparte.
