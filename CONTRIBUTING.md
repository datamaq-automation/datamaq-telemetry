# Contribuir a datamaq-telemetry

## Ramas y flujo de integración

1. Crear una rama temática desde `develop`: `feat/...`, `fix/...`, `chore/...`, `docs/...`.
2. Commits atómicos por capa, en Conventional Commits y en español. El cuerpo explica el porqué.
3. El hook de pre-push corre `scripts/controles_rapidos.sh`: secretos, integridad, ruff, pyright, arquitectura, política de
   PR, DCO y los tests de los archivos tocados. La suite completa, con cobertura e integración, corre en el CI del PR. Para
   correrla en la máquina: `APP_ENV=test ./scripts/gauntlet.sh`.
4. Abrir el PR hacia `develop`. Se mergea solo con el CI en verde
   (`gh pr checks`) y con la rama al día (ver abajo).
   La plantilla de PR es la del repo padre (`datamaq-automation/datamaq`, `.github/PULL_REQUEST_TEMPLATE.md`). Este repo no tiene una propia.
5. Release: crear `release/AAAA-MM-DD` desde `develop` y abrir el PR `release/AAAA-MM-DD` → `main`; **nunca** desde
   `develop`, porque el borrado automático de la rama de origen la eliminaría (decisión
   2026-12-11_release-desde-rama-release, repo padre). Si el release necesita un arreglo, va a `develop` y la rama se
   vuelve a crear. Ese PR también corre el CI; se mergea solo con el CI en verde (verificar con `gh pr checks`) y con
   autorización del dueño. El merge a `main` no despliega: el deploy a producción es manual, por DevOps
   con confirmación del dueño (decisión 2026-11-21_deploys-manuales-por-devops, repo padre).

## Rama al día antes de mergear

Antes de mergear un PR (a `develop` o a `main`), su rama tiene que incluir la punta de la base, con el CI en verde sobre
ese head. `ci.yml` corre solo en `pull_request`: el gate de `scripts/deploy-local.sh` y el de `scripts/informe_release.py`
dan por probado un commit solo si el head de su PR tiene el **mismo árbol**. Si la base avanzó y no se actualizó la rama,
ese commit queda como no verificado: no se puede desplegar sin `--emergencia`.

## CI/CD

| Workflow | Disparador | Qué hace |
|---|---|---|
| `ci.yml` | `pull_request` a `develop` y `main` | Gauntlet completo en `ubuntu-latest` (integridad, ruff, pyright, unit con cobertura ≥ 90 %, integración, arquitectura y licencias) |
| `deploy.yml` | `workflow_dispatch` (manual; sin `push` a `main` desde 2026-11-21) | Deploy a producción (api, 8885) con verificación de `/health/build` y rollback |
| `deploy-staging.yml` | `workflow_dispatch` | Deploy a staging (api-dev, 8886) desde `develop` |
| `ci-nightly.yml` | `workflow_dispatch` / `schedule` semanal | Gauntlet en `ubuntu-latest` con dependencias frescas, antes de actualizar dependencias |

- El CI del PR corre en runners estándar de GitHub (`ubuntu-latest`). Es el único lugar donde la suite completa es
  obligatoria (decisión `2026-12-24_suite-completa-en-github.md`, repo padre).
- Staging y el nightly son manuales: staging una vez por tanda de cambios; el nightly antes de actualizar
  dependencias.
- No se mergea un PR con el CI en rojo o sin terminar.

Decisión completa: `decisions/2026-11-27_ci-obligatorio-en-develop-y-gate-de-merge.md` (repo padre).

## Requisitos de calidad

- `ruff check .` y `ruff format --check .` sin errores ni warnings.
- `pyright` sin diagnósticos (modo `standard`).
- Tests unitarios con cobertura ≥ 90 % y tests de integración en verde.
- Los `__init__.py` de `src/` y `tests/` quedan en 0 bytes.
- Imports absolutos (`from src....`), nunca relativos.

## Documentación

Cada archivo responde una sola pregunta. Dónde va cada cosa:

| Qué | Dónde |
|---|---|
| Cómo funciona o cómo se opera hoy | `docs/`, con su línea en `docs/README.md` |
| Lo que se está construyendo, o está aprobado y pendiente | `specs/` |
| Por qué se decidió algo | `decisions/` del repo orquestador |
| Lo pendiente | Issues |

**Cuándo escribir una spec:** antes de un cambio que toca varias capas o varios repos, o que necesita una aprobación. Un
arreglo chico no lleva spec: alcanza con el Issue y el PR.

**Cuándo borrarla:** en el PR que termina el trabajo. Lo que siga vigente pasa a `docs/`; lo que falte, a un Issue. El
historial queda en git.

**Estado:** toda spec dice en sus primeras 15 líneas `> **Estado:** en construcción`, `aprobada` o `en duda`, y después lo
que haga falta aclarar.

**Enlaces:** entre archivos del repo, relativos. Nunca `file:///`. Lo de otro repo se nombra con el repo delante
(`app-datamaq/docs/x.md`).

`scripts/verificar_markdown.py` falla si hay un enlace roto o una spec sin estado. Corre en el gauntlet, también cuando el
PR es solo de documentación.

## Licencia y Developer Certificate of Origin (DCO)

El código se publica bajo la licencia **GNU Affero General Public License v3.0 o posterior** (`AGPL-3.0-or-later`,
ver `LICENSE`). Al contribuir, aceptás que tu aporte se distribuya bajo esa licencia.

No se pide un CLA. Cada commit lleva la línea `Signed-off-by`, que certifica el
[Developer Certificate of Origin 1.1](https://developercertificate.org/): que escribiste el cambio, o que tenés
derecho a aportarlo, bajo la licencia del proyecto. Se agrega con `git commit -s`, y el nombre y el email tienen que
coincidir con los del autor del commit. Todavía no hay un control automático en CI.

La marca, los contenidos y los datos no están cubiertos por la licencia: ver `README.md` y `TRADEMARKS.md`.
