# AGENTS.md — Datamaq Telemetry

API FastAPI y Worker MQTT para la ingesta y persistencia de telemetría de medidores de energía Powermeter. Clean Architecture + DDD temático, tipado estático (`pyright` en modo `standard`), Python 3.12 (venv local: `.venv/`, Python 3.12 = CI y producción).

## Comandos (siempre desde la raíz del repo)

- Servidor dev: `./run.sh` — activa `.venv/`, setea `PYTHONPATH=.`, corre `uvicorn src.main:app --reload` en `:8000`.
- Push y Deploy con feedback en vivo: `./push.sh` o `git push-watch` — ejecuta el Gauntlet local, hace push y transmite el estado en vivo del CI/CD en GitHub Actions (el CI en la nube corre solo en PR a `main`).
- Inspección de logs en VPS: `./scripts/logs.sh [-f | -n 200 | --status | --mqtt | --save]` — consulta y transmite logs de producción.
- Gauntlet unificado (definición única para local, CI y hooks, #378): `./scripts/gauntlet.sh` — 7 etapas (secretos, integridad __init__, ruff check+format, pyright, tests unitarios con cobertura >=90%, integración, arquitectura y tamaño de código) o modo rápido automático si solo cambiaron docs/specs. Aliases compatibles: `./scripts/ci.sh` y `./scripts/pre-push.sh`.
  - Salida estructurada (#381): genera `reports/gauntlet-resumen.json` y `reports/junit-unit.xml` ignorados por git. Soporta `--no-color` o detección automática de entorno sin TTY.
  - Códigos de salida por etapa: éxito = 0, error entorno = 2, fallo Stage 0 (secretos) = 10, Stage 1 (inits) = 11, Stage 2 (ruff) = 12, Stage 3 (pyright) = 13, Stage 4 (unitarios) = 14, Stage 5 (integración) = 15, Stage 6 (arquitectura/tamaño) = 16.
- Hook de git: `git config core.hooksPath .githooks` (una vez por clonado; invoca `scripts/gauntlet.sh` en cada push).
- Tests unitarios: `.venv/bin/pytest tests/unit/` (agregar `-n auto` para usar todos los núcleos: 57 s → 24 s en 8 cores; un archivo suelto conviene correrlo sin `-n`, el arranque de los workers cuesta ~2 s).
- Verificación de arquitectura y tamaño: `.venv/bin/python scripts/verify_architecture.py && .venv/bin/python scripts/verify_code_size.py`
- Linter: `.venv/bin/ruff check .`
- LSP de OpenCode: habilitado vía `opencode.json` (servidor `pyright` → `.venv/bin/pyright-langserver --stdio`); da feedback de diagnósticos de tipos de `src/` al agente. La verificación autoritativa de tipos sigue siendo `.venv/bin/pyright` (etapa 3 del Gauntlet).
- **`gh` en este repo:** el remoto es SSH y `gh` sin `-R` falla con «none of the git remotes ... known GitHub host». Usar siempre `gh <cmd> -R datamaq-automation/datamaq-telemetry`. `gh run watch --exit-status` no es confiable como verificación: confirmar con `gh run list` después.

## CI/CD (decisiones 2026-10-27 y 2026-11-27)

- **`develop` se valida en local:** correr `APP_ENV=test ./scripts/gauntlet.sh` antes de cada push. Cada PR a `develop` y a `main` corre el Gauntlet completo en el runner `datamaq-ci` y exige check verde para mergear.
- **CI en PR a `develop` y `main` (`ci.yml`, runner `datamaq-ci`); no se mergea sin check verde** (decisión 2026-11-27, `decisions/2026-11-27_ci-obligatorio-en-develop-y-gate-de-merge.md` del repo padre).
- **Despliegues a producción y staging (patrón `www-madypack`):** Se ejecutan manualmente vía GitHub Actions (`workflow_dispatch` en `deploy-staging.yml` sobre `develop` y `deploy.yml` sobre `main` con etiqueta anotada `vYYYY.MM.DD[-N]`, verificando CI verde previo del SHA y aprobación del environment correspondiente), manteniendo `deploy-local.sh <tag>` y `scripts/deploy-server.sh` como respaldo en VPS (ver `docs/deploy.md`).
- **CI Nightly (`ci-nightly.yml`):** Corre semanalmente en el runner propio `datamaq-ci` (domingos 03:00 ART) o manual vía `workflow_dispatch` con dependencias frescas y orden aleatorio (#398).
- Decisiones de respaldo: `decisions/2026-11-27_*` y `docs/deploy.md`.

## Workflow de dependencias (desde 2026-09-29, actualizado #384)

**Lockfiles determinísticos segregados (#384 / ISO/IEC 27001 A.8.19):** `datamaq-telemetry` separa estrictamente las dependencias de producción de las herramientas de desarrollo y testing:
- **Producción:** `requirements.txt` y `requirements.lock` (solo paquetes de runtime). No contiene `pytest`, `coverage`, `ruff`, `pyright` ni `reportlab`.
- **Desarrollo y Testing:** `requirements-dev.txt` y `requirements-dev.lock` (herramientas de test, linters y `pip-tools`, ancladas con `-c requirements.lock` para garantizar versiones idénticas en dependencias compartidas).
- Los locks se resuelven para **Python 3.12**, que es lo que corre producción (VPS, `/var/www/datamaq-telemetry/.venv`, Python 3.12.14); CI y nightly también corren en 3.12.

**Quién instala desde el `.lock`:**
- CI (`ci.yml`) y Nightly (`ci-nightly.yml`): instalan tanto `requirements.lock` como `requirements-dev.lock`.
- Deploy al VPS (`scripts/deploy-server.sh` y `scripts/deploy-local.sh`): sincroniza con `pip-sync requirements.lock` eliminando dependencias sobrantes de test.

### Si cambias dependencias de producción (`requirements.txt`):

1. **Edita `requirements.txt`** con los cambios (ej. `fastapi>=0.110`)
2. **Regenera el lockfile de producción y desarrollo**:
   ```bash
   uvx --python 3.12 --from pip-tools pip-compile -o requirements.lock requirements.txt
   uvx --python 3.12 --from pip-tools pip-compile -o requirements-dev.lock requirements-dev.txt
   ```
3. **Commit de manifiestos y locks:**
   ```bash
   git add requirements.txt requirements.lock requirements-dev.txt requirements-dev.lock
   git commit -m "deps: actualizar fastapi a 0.110+"
   ```

### Si agregas o cambias herramientas de desarrollo/testing (`requirements-dev.txt`):

1. **Edita `requirements-dev.txt`**
2. **Regenera el lockfile de desarrollo**:
   ```bash
   uvx --python 3.12 --from pip-tools pip-compile -o requirements-dev.lock requirements-dev.txt
   ```
3. **Commit:**
   ```bash
   git add requirements-dev.txt requirements-dev.lock
   git commit -m "deps(dev): actualizar ruff"
   ```

### CI nightly detecta breaking changes

GitHub Actions instala `requirements.txt` en fresco contra PyPI sin usar `.lock`, en Python 3.12,
corre el gauntlet completo, y notifica si algo se rompe. **Desde 2026-10-27 corre solo a mano**
(Actions → CI Nightly → Run workflow, `workflow_dispatch`): correrlo antes de actualizar
dependencias. Antes fue diario y después semanal (`decisions/2026-10-09_minutos-github-actions-push-diferido.md`, D5);
se quitó el `schedule` por los minutos de Actions (`decisions/2026-10-27_ci-solo-en-pr-a-main.md`).
Ojo: con esa decisión, el CI de `ci.yml` corre solo en el PR a `main`, así que la verificación del
`.lock` en CI ocurre recién en el PR de release; en `develop` la cubre el gauntlet local.

**Ref:** `decisions/2026-09-29_ci-cd-lockfile-deuda.md` (D1–D4), `0-datamaq-orquestador/specs/done/ci-cd-deuda-dependencias.md`

## Entornos (Development vs Producción)

**Dos bases de datos completamente separadas:**
- **Desarrollo/Testing (127.0.0.1:3306, `.env` local):** Vacía salvo por fixtures. Usada por tests locales y `./run.sh`.
- **Producción (VPS, acceso via `ssh vps`):** Datos reales desde 2026-09. Script: `./scripts/logs.sh` (solo lectura de logs). Para queries SQL directas: `ssh vps` → `mysql -u ... -p...` (credenciales en VPS).

**Regla:** Antes de queryar datos históricos/reales de medidores, validar: ¿esto es fixture de test (dev) o datos de producción? Si es producción, usar `ssh vps`.

## Datos maestros (`data/`, repo `datamaq-data`)

- **Cambios que tocan valores testeados:** un cambio en `datamaq-data` que toque un valor testeado (`correccion_angular_fases`, `potencia_contratada`, etc.) debe actualizar en el mismo flujo los tests que lo hardcodean (`tests/unit/test_yaml_organizaciones_repository.py`, `tests/unit/test_nodo_unifilar_potencia_contratada.py`). Si no, el CI de `main` queda en rojo.
- **Despliegue de datos en el VPS:** el pull `--ff-only` trae todo `origin/main` de `datamaq-data`, no solo el commit propio. Antes de pullear, revisar `git log origin/main` contra el VPS. El pull no recarga el servicio: un cambio de datos necesita reinicio para que el proceso lo tome, con autorización explícita.

## Mapeo de IDs: YAML vs Base de Datos

**YAML usa IDs lógicos (números o nombres); DB usa UUIDs.** No confundir. Ver la tabla completa en la documentación operativa (repo privado).

**Importante:**
- **Las facturas se cargan a nivel PLANTA, NO dispositivo.** Una planta puede tener múltiples distribuidoras (no son opciones mutuamente excluyentes).
- `device_uid` es el identificador MAC (ej. `EC:C9:FF:B5:7F:20`), puede variar en formato entre YAML y DB
- Siempre validar consistencia: `python scripts/validate_topology.py`
- Para validar energía contra factura: sumar energía de TODOS los dispositivos de la planta, comparar contra factura de esa planta

**Validación automática:**
```bash
python scripts/validate_topology.py           # Verificar inconsistencias YAML ↔ DB
python scripts/validate_topology.py --strict  # Fallar en warnings
```

**Fuentes de verdad:**
- `data/organizaciones.yml` (topología, medidores, device_uid)
- `devices` en DB (device_id, last_seen_at, status)
- App viva (`https://app.datamaq.com.ar/plantas/...`) para verificación visual

## Política de Migraciones: "Expandir y después contraer" (ISO/IEC 27001:2022 A.8.32, #394)

Para garantizar deploys continuos sin tiempo de inactividad ni pérdida de telemetría ante rollbacks (Decisión 2026-11-27), **todo cambio de esquema debe realizarse en fases desacopladas**:

1. **Vigilancia Automática (`scripts/vigilar_migraciones.py`):**
   - El Gauntlet (Stage 6) y la suite de tests rechazan en `upgrade()` cualquier operación destructiva: `drop_column`, `drop_table`, `rename_table`, `alter_column` con cambio de tipo o nulabilidad restrictiva (`nullable=False` sin `server_default`), salvo que la migración declare `CONTRACCION = True` y se envíe en un PR exclusivo de contracción.
   - El árbol de migraciones debe mantener estrictamente un solo `head` (sin bifurcaciones).
   - Los `down_revision` de migraciones históricas liberadas en `main` son inmutables.
   - Toda migración debe soportar el ciclo `upgrade → downgrade -1 → upgrade`.

2. **Ejemplo Canónico: Renombre de Columna en Tres Pasos (Releases Distintos):**
   - **Paso 1: Expandir (Release N):**
     Migración que agrega la nueva columna nullable: `op.add_column('dispositivos', sa.Column('codigo_serie', sa.String(64), nullable=True))`.
     El código sigue leyendo la columna anterior (`numero_serie`) o empieza a escribir en ambas (doble escritura).
   - **Paso 2: Migrar código y backfill de datos (Release N+1):**
     Script o migración de datos copia los valores existentes (`codigo_serie = numero_serie`). El backend pasa a leer y escribir exclusivamente sobre `codigo_serie`.
   - **Paso 3: Contraer (Release N+2 — PR exclusivo):**
     Una vez que ningún componente ni versión anterior depende de la columna vieja, se elimina en una migración marcada con:
     ```python
     # alembic/versions/xxxx_eliminar_numero_serie_obsoleto.py
     CONTRACCION = True


     def upgrade():
         op.drop_column("dispositivos", "numero_serie")


     def downgrade():
         op.add_column("dispositivos", sa.Column("numero_serie", sa.String(64), nullable=True))
     ```

## Reglas de Dependencia y Arquitectura

- `src/domain/{tematica}/` — `entities.py`, `value_objects.py`, `services.py`, `ports.py`, `exceptions.py`. Dominio puro: solo stdlib y `src`, con `@dataclass(frozen=True)`; **prohibido importar librerías de terceros** (lo hace cumplir `tests/test_architecture.py`).
  - `threading` es stdlib y está permitido. **Excepción aceptada (decisión 2026-12-02):** seis servicios con estado en memoria usan un `threading.Lock` para ser thread-safe: `telemetria/servicios/{cooldown_notificaciones,calculos_potencia,persistencia_alertas,supresor_rafagas_alertas,consumo_mqtt}.py` y `disponibilidad/servicios/filtro_persistencia.py`.
- `src/application/` — `dtos/` (Pydantic v2), `mappers/`, `use_cases/`. Puede importar de `domain/`, la stdlib, `pydantic` (DTOs) y `structlog` (logging). **Prohibido** importar de `src/infrastructure/` y `src/adapters/`, frameworks web, ORM, drivers de base de datos y brokers; la lista exacta es `application_forbidden` en `tests/test_architecture.py`.
  - Hay dos formas de loguear: `LoggerPort` inyectado (`src/domain/telemetria/ports.py`) y `structlog.get_logger(__name__)` directo en seis casos de uso (`atribuir_consumo`, `agregacion_dispositivos`, `consultar_nodo_unifilar`, `reportar_consumo_periodo`, `ingesta/procesador_alertas_ingesta`, `oauth/autorizar_consentimiento`). Unificarlas es opcional, al tocar esos casos de uso.
  - Decisión: `decisions/2026-12-02_regla-arquitectura-structlog-threading.md` del repo padre.
- `src/adapters/` — `gateways/`, `presenters/`.
  - **Inversión de Dependencias:** Nunca importa `src/infrastructure/`.
  - **Agnosticismo Web:** Presenters y gateways son clases puras de Python agnósticas de frameworks web. La lógica de entrada vive en los casos de uso de `application/`; los routers de `infrastructure/fastapi/` los inyectan directamente (sin capa de controllers).
- `src/infrastructure/` — organizado por librería: `fastapi/`, `sqlalchemy/`, `paho_mqtt/`, `pydantic/`, `yaml/`.
- `data/` — repositorio git **independiente** (`datamaq-automation/datamaq-data`, privado), no submódulo,
  ignorado por este repo: `git clone git@github.com:datamaq-automation/datamaq-data.git data` (ver README).
  Persistencia declarativa GitOps de la jerarquía de activos industriales bajo estándar **ANSI/ISA-95** e **ISO 50001**:
  - Nivel 4 (Empresa / Tenant): `./data/organizaciones.yml` o `./data/organizaciones/{org_id}/organizacion.yml`.
  - Nivel 3 (Sitio / Frontera SGE): `.../plantas/{planta_id}/planta.yml`.
  - Nivel 2 (Área / Topología y USEs): `.../plantas/{planta_id}/unifilar.yml` y `layout.yml`.
  - Verificación en startup: Toda relación de `organization_id` en MySQL se valida contra el modelo declarativo vía `verificador_consistencia_organizaciones`.
- `src/main.py` — Entrypoint ASGI (`app = create_app()`).


## Convenciones

- **Imports absolutos `from src....` — nunca relativos.**
- **Todos los `__init__.py` (`src/` y `tests/`) deben ser de 0 bytes.**
- **El LSP del editor (Pylance) debe alinear su exclusión con `pyrightconfig.json` vía `.vscode/settings.json` (`python.analysis.exclude`). Los `tests/` están excluidos del análisis de tipos por diseño; prohibido "corregirlos" con `cast`/`# type: ignore`.**
- Commits: Conventional Commits (`feat:`, `fix:`, `refactor:`, `test:`, `docs:`).
- **Reportes y rutas:** Al generar reportes/documentos, siempre dar rutas absolutas completas (`/home/agustin/...`), no relativas.

## Comunicación con Sesión Padre Orquestadora (el padre, ver `ListAgents`)

**TODA respuesta, cierre de tarea o reporte de bloqueadores DEBE dirigirse al PADRE, no al dueño.**

**Protocolo (obligatorio):**
1. Carga la herramienta `SendMessage` (si está deferred, usa `ToolSearch("select:SendMessage")`)
2. Envía mensaje al padre (ver `ListAgents`):
   ```
   SendMessage(to="<nombre del padre (ver ListAgents)>", 
     summary="[Resumen corto de lo que reportas]",
     message="[Detalle completo del cierre / bloqueador / status]")
   ```
3. Verifica que el resultado diga `"success":true`

**Ejemplos:**
```
✅ Correcto:
SendMessage(to="<nombre del padre (ver ListAgents)>", 
  summary="Trazabilidad TI Bloque A ✅",
  message="T1–T5 commiteado en feat/trazabilidad-cambios-ti. Gauntlet pasó, integración en deploy-server.sh pendiente.")

❌ Incorrecto:
"Completé la tarea" (sin SendMessage → va a dueño)
SendMessage(to="agustin", ...) (envío directo al dueño, saltándose padre)
```

**Criterio: ¿a quién reportar?**
- **Padre (el padre, ver `ListAgents`):** Status de tarea, cierre de bloque, bloqueadores técnicos, coordinaciones con otros repos
- **Dueño:** Solo si padre te pide que plantees pregunta de negocio al dueño explícitamente

---

## Cuando Tengas Dudas o Preguntas

**SIEMPRE indicar explícitamente:**
```
📋 PREGUNTA PARA: [Sesión Padre | Dueño]
```

**Criterio:**
- **Sesión Padre:** Ambigüedad en briefing, inconsistencias YAML↔DB, bloqueos transversales
  - Usar SendMessage: `SendMessage(to="<nombre del padre (ver ListAgents)>", summary="Pregunta", message="...")`
- **Dueño:** Clarificación de negocio, detalles técnicos de este repo que padre no puede responder
  - Padre te indicará explícitamente si traspasar pregunta al dueño

La tabla de criterios está en la memoria de la sesión (`clarificar-destinatario-preguntas.md`), fuera del repo.

## Optimización de Tokens y Hardware Local (CPU, RAM, iGPU)

- **Hardware Local Primero ($0 tokens):** Aprovechar la CPU Ryzen multi-hilo, 32GB RAM e iGPU para realizar el trabajo pesado (AST, linters, tests) antes y después de interactuar con el modelo.
- **Poda AST de Contexto Obligatoria:** Prohibido leer archivos completos >100 líneas con `view_file` sin acotar (`StartLine`/`EndLine` ≤ 150). Usar poda AST local:
  `python3 /home/agustin/.agents/skills/token-optimizer/scripts/prune_python_ast.py <archivo.py>`
- **Herramientas MCP Locales:** Usar `tokenix-filter` (`tokenix_read`, `tokenix_symbols`, `tokenix_callers`) y `codebase-memory` (`search_graph`, `get_code_snippet`) para navegar código con mínimo consumo de tokens.
- **Auto-reparación Local en CPU:** Ejecutar `ruff check --fix && ruff format` y `pytest` en local antes de pedir correcciones al modelo remoto.
- **Diffs Quirúrgicos:** Usar `replace_file_content` con bloques mínimos de contexto (2-3 líneas).
- **Orquestador `agy-opt`:** Utilizar utilidades de `agy-opt` (`agy-opt inject`, `agy-opt heal`, `agy-opt stats`) para acelerar el desarrollo.
