# Runbook de Despliegue — Datamaq Telemetry

Este documento describe el procedimiento formal de despliegue a producción y staging de `datamaq-telemetry` en la VPS (ISO/IEC 27001:2022 A.8.32, A.5.15 y Decisión 4, 2026-11-27).

---

## 1. Política de Despliegue (Decisión 4, 2026-11-27)

- **Despliegues Manuales por DevOps:** El CD automático mediante GitHub Actions (`deploy.yml` y `deploy-staging.yml`) se encuentra en desuso para preservar minutos y cumplir con el principio de mínimo privilegio (no almacenar credenciales SSH de root/sudo en repositorios remotos).
- **Ejecución Local en VPS:** Los despliegues se ejecutan directamente en la VPS mediante el script local unificado `deploy-local.sh <tag>` (o `scripts/deploy-server.sh`), garantizando el mismo código y pasos para staging y producción.
- **Precondición de Release:** Ningún cambio llega a `main` ni se despliega sin tener el Gauntlet 7/7 en verde en el runner local `datamaq-ci` (`gh pr checks`).

---

## 2. Requisitos Previos en el Servidor (VPS)

1. Repositorio clonado en el directorio de servicio (`/var/www/datamaq-telemetry/` en producción, `/var/www/staging-datamaq-telemetry/` en staging).
2. Entorno virtual Python 3.12 (`.venv/`) con dependencias sincronizadas desde `requirements.lock`.
3. Servicio systemd configurado (`datamaq-telemetry.service`).
4. Archivo de variables de entorno `.env` local no versionado.

---

## 3. Procedimiento Estándar de Despliegue

```bash
# 1. Conectar a la VPS
ssh vps

# 2. Ir al directorio de la aplicación
cd /var/www/datamaq-telemetry

# 3. Traer el tag o versión autorizada de producción
git fetch origin main --tags
git checkout <tag_a_desplegar>

# 4. Sincronizar dependencias de producción (#384 / ISO 27001 A.8.19)
if [ -x ".venv/bin/pip-sync" ]; then
    .venv/bin/pip-sync requirements.lock
else
    .venv/bin/pip install -r requirements.lock
fi

# 5. Aplicar migraciones pendientes (patrón expandir y contraer)
APP_ENV=production .venv/bin/alembic upgrade head

# 6. Reiniciar servicio systemd
sudo systemctl restart datamaq-telemetry

# 7. Certificación post-deploy (health check)
curl -fsS http://127.0.0.1:8885/health/build
curl -fsS http://127.0.0.1:8885/health/ready
```

---

## 4. Procedimiento de Rollback (Solo Código)

Conforme a ISO 27001 A.8.32 y la política de migraciones de expansión, el rollback ante incidentes se realiza **exclusivamente a nivel de código** (sin ejecutar `alembic downgrade` que destruiría datos o telemetría):

```bash
# 1. Volver al tag estable anterior
git checkout <tag_anterior>

# 2. Reinstalar dependencias de la versión anterior
if [ -x ".venv/bin/pip-sync" ]; then
    .venv/bin/pip-sync requirements.lock
else
    .venv/bin/pip install -r requirements.lock
fi

# 3. Reiniciar el servicio
sudo systemctl restart datamaq-telemetry

# 4. Verificar recuperación
curl -fsS http://127.0.0.1:8885/health/ready
```

---

### Gate de CI de `deploy-local.sh`

`ci.yml` corre solo en `pull_request`, así que el commit que queda en `develop` o `main` no tiene run propio. El script
exige que el tag sea el resultado del merge de un PR, que el head de ese PR tenga el **mismo árbol** que el tag y que su
último run de `ci.yml` esté en verde. Requiere `gh` instalado y autenticado en la VPS con lectura de pull requests y
Actions: sin eso aborta, salvo `--emergencia`.

**Antes de mergear un PR, su rama tiene que estar actualizada con la base** (y el CI en verde sobre ese head). Si la
base avanzó, el commit mergeado tiene un contenido que nadie probó, el árbol difiere y el gate lo rechaza.

### Permisos y ubicación de los backups

El dump y el listado de dependencias nacen con modo 600, y el directorio de backups queda sin acceso para otros. El
script fija `umask 022` para que el checkout quede legible aunque el operador tenga uno más cerrado.

El directorio por defecto sigue siendo `<árbol>/backups`. Moverlo fuera del árbol (`DEPLOY_BACKUP_DIR`, por ejemplo
`/var/backups/datamaq-telemetry`) es recomendable, porque un `git clean -x` los borraría, pero requiere que DevOps cree
antes ese directorio con el usuario de deploy como dueño y modo 750.

### Primer deploy con el gate de CI (propuesta, sin ejecutar)

Los árboles desplegados todavía no contienen `scripts/deploy-local.sh`, y `gh` no tiene sesión en la VPS.

#### Credencial de `gh`: token por variable en cada deploy

Token *fine-grained* limitado a este repositorio, de solo lectura (Contents, Pull requests y Actions), con vencimiento
corto. Lo crea y guarda el dueño. Los permisos exactos y si la organización exige aprobarlo no están verificados.

| Opción | A favor | En contra |
|---|---|---|
| **`GH_TOKEN` en cada deploy (recomendada)** | No queda ninguna credencial en el servidor | Un paso manual; los procesos hijos del script (`pip`, la app) heredan la variable |
| `gh auth login` persistente | Sin pasos por deploy | Credencial en texto plano en el home de `datamaq`, el usuario que además correría la aplicación; el login por navegador otorga permisos amplios |
| `--emergencia` sin credencial | Nada que configurar | Anula el gate: es solo para incidentes |

#### Desde dónde ejecutarlo: una copia del script extraída del tag

Se ejecuta una copia **fuera del árbol**. Así el script parte del commit que está desplegado y el rollback vuelve a él.

No hacer `git checkout <tag>` antes de correrlo: el script tomaría el commit nuevo como "anterior" y el rollback no
revertiría nada. `deploy-server.sh` desde la estación queda como alternativa, pero no ejercita el gate.

#### Pasos (staging primero)

Precondiciones, a confirmar por DevOps:

- Directorio de staging: el script asume `/var/www/datamaq-telemetry-dev`; este runbook menciona
  `/var/www/staging-datamaq-telemetry`. Si no es el primero, pasar `DEPLOY_REMOTE_DIR`.
- El usuario que despliega puede hacer `sudo systemctl` sobre el servicio.
- Existe un tag sobre un commit de `develop` (hoy no hay tags de release en `origin`).
- `git status --porcelain --untracked-files=no` vacío: el script hace `checkout -f` y descarta cambios locales.

```bash
cd /var/www/datamaq-telemetry-dev
git status --porcelain --untracked-files=no   # tiene que salir vacío
git fetch --tags origin
git show <tag>:scripts/deploy-local.sh > ~/deploy-local-<tag>.sh
read -rs GH_TOKEN && export GH_TOKEN          # pegar el token; no queda en el historial
bash ~/deploy-local-<tag>.sh <tag> --entorno staging
unset GH_TOKEN
```

Producción va después, con la misma secuencia, una vez hecho el release `develop` → `main` y con un tag sobre `main`.

Los dumps anteriores a este cambio conservan sus permisos: revisarlos una vez a mano.

## 5. Camino de Emergencia (`--emergencia`, DEV-8 / #406)

Si el runner `datamaq-ci` está caído y existe una falla crítica en producción:

1. **Autorización explícita:** requiere aprobación escrita del dueño en `datamaq-vps`.
2. **Rama y tag:** el tag debe apuntar a un hotfix desde `main`.
3. **Gauntlet mínimo en venv descartable:**
   ```bash
   python3 -m venv /tmp/venv-emergencia
   /tmp/venv-emergencia/bin/pip install -r requirements.lock -r requirements-dev.txt
   APP_ENV=test /tmp/venv-emergencia/bin/pytest tests/unit/ tests/test_architecture.py
   rm -rf /tmp/venv-emergencia
   ```
4. **Despliegue:**
   ```bash
   ./scripts/deploy-local.sh <tag> --entorno produccion --emergencia \
     --autorizado-por "<nombre>" --motivo-emergencia "<incidente>"
   ```
5. **Post-emergencia obligatorio:** al recuperarse `datamaq-ci`, correr el CI completo y registrar el incidente en `incidentes/YYYY-MM-DD_slug.md` del repo padre.

### Plantilla de incidente post-emergencia

```markdown
# Incidente YYYY-MM-DD — Deploy de emergencia <tag>

- **Autorizado por:** <dueño>
- **Motivo:** <falla crítica en producción>
- **Tag / Commit:** <tag> (`<sha>`)
- **Gauntlet mínimo en venv descartable:** <resultado>
- **CI posterior en `datamaq-ci`:** <verde/rojo + link al run>
- **Acciones correctivas:** <seguimiento>
```
