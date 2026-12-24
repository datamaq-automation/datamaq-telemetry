# Runbook de Despliegue — Datamaq Telemetry

Este documento describe el procedimiento formal de despliegue a producción y staging de `datamaq-telemetry` en la VPS (ISO/IEC 27001:2022 A.8.32, A.5.15 y Decisión 4, 2026-11-27).

---

## 1. Política de Despliegue (Patrón `www-madypack`)

- **Despliegues Manuales vía GitHub Actions (`workflow_dispatch`):**
  - **Staging (`.github/workflows/deploy-staging.yml`):** se dispara manualmente solo sobre `refs/heads/develop`, verifica que exista corrida verde previa de `ci.yml` para el SHA (si no, ejecuta `ci.yml` por `workflow_call`), requiere aprobación del environment `staging` y ejecuta `scripts/deploy-server.sh` + `scripts/smoke_post_deploy.py` contra `https://api-dev.datamaq.com.ar/health/ready`.
  - **Producción (`.github/workflows/deploy.yml`):** se dispara manualmente solo sobre `refs/heads/main`, exige una etiqueta anotada `vYYYY.MM.DD` (o `vYYYY.MM.DD-N`) apuntando a `HEAD`, verifica corrida verde previa de `ci.yml` (o ejecuta `ci.yml`), requiere aprobación del environment `production` y ejecuta `scripts/deploy-server.sh` + `scripts/smoke_post_deploy.py` contra `https://api.datamaq.com.ar/health/ready`.
- **Respaldo Local en VPS:** En caso de contingencia, los despliegues pueden ejecutarse directamente en la VPS mediante `deploy-local.sh <tag>` (o `scripts/deploy-server.sh`), manteniendo el mismo flujo y validaciones.
- **Precondición de Release:** Ningún cambio llega a `main` ni se despliega sin tener el Gauntlet 7/7 en verde (`gh pr checks`).

---

## 2. Requisitos Previos en el Servidor (VPS)

1. Repositorio clonado en el directorio de servicio (`/var/www/datamaq-telemetry/` en producción, `/var/www/datamaq-telemetry-dev/` en staging).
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

# 4. Verificar recuperación (si el deploy que se revierte traía una migración, ver abajo)
curl -fsS http://127.0.0.1:8885/health/ready
```

### Si el deploy que se revierte traía una migración

La base queda en la revisión nueva y el código, en la anterior. Es lo esperado: las migraciones de expansión son
compatibles con el código anterior y las tablas o columnas nuevas conservan sus datos.

- **`/health` y `/health/ready` responden 503 aunque la API funcione**, porque exigen que las dos revisiones coincidan.
  No es una caída, pero un monitor que mire esas rutas va a alertar.
- **Verificar de otra forma:** con el token de observabilidad, `/health/ready` tiene que mostrar
  `database_conectada: true` y `migraciones.sincronizado: false`. Además, entrar a la app y leer datos.
- **No correr `alembic downgrade` ni restaurar el dump:** se pierde lo escrito desde el deploy.
- **No correr `alembic stamp` para sacar el 503:** el próximo deploy intentaría crear de nuevo lo que ya existe y fallaría.
- **No volver atrás con `deploy-server.sh`:** Alembic no encuentra la revisión de la base en el código anterior y falla.
  El script detiene el servicio, restaura el dump que acaba de tomar y deja la versión que se quería revertir.
- El 503 se va al desplegar una versión que incluya esa migración. Si el problema es menor, conviene corregir hacia
  adelante.

---

### Gate de CI de `deploy-local.sh`

`ci.yml` corre solo en `pull_request`, así que el commit que queda en `develop` o `main` no tiene run propio. El script
exige que el tag sea el resultado del merge de un PR, que el head de ese PR tenga el **mismo árbol** que el tag y que su
último run de `ci.yml` esté en verde. Requiere `gh` instalado y autenticado en la VPS con lectura de pull requests y
Actions: sin eso aborta, salvo `--emergencia`.

**Antes de mergear un PR, su rama tiene que estar actualizada con la base** (y el CI en verde sobre ese head). Si la
base avanzó, el commit mergeado tiene un contenido que nadie probó, el árbol difiere y el gate lo rechaza.

### Confirmación, validación del backup e informe

- `--confirmado-por <quién>` es obligatorio (`--autorizado-por` sigue valiendo como alias).
- Sin un dump válido no hay deploy, tampoco con `--emergencia`: aborta sin modificar nada si faltan las credenciales
  `DB_*` o `mysqldump`, si el volcado falla, si no pasa `gzip -t` o si está vacío.
- Si no se puede consultar el estado de las migraciones, revierte sin reiniciar el servicio.
- El informe (`--salida`, o `<backups>/informe_deploy_<entorno>_<fecha>.json`) cumple
  `specs/schemas/deploy_informe.schema.json` (copia del contrato CON-2 del repo padre). `mqtt_conectado` y `lag_s`
  van en `null` cuando no se pueden medir.
- MQTT desconectado revierte, salvo que `MQTT_HABILITADO=false`. Sin telemetría desde el reinicio no revierte. El lag
  revierte solo si **todos** los equipos que reportan superan el umbral (900 s); si son algunos, queda como advertencia.
- Con `--restaurar-dump`, el informe lleva `restauracion_base` (`ok` o `fallida`). Si la restauración falla,
  `rollback.tipo` no incluye la base, que puede haber quedado a medio restaurar: revisarla a mano con el dump
  indicado en el motivo. El servicio se reinicia igual.
- Si `systemctl start` o `restart` falla durante el deploy, revierte y emite el informe.
- `build_info.json` se escribe antes de reiniciar y de certificar, y el rollback lo restaura.
- La certificación reintenta `/health` 15 veces cada 2 s (`DEPLOY_CERT_INTENTOS`, `DEPLOY_CERT_INTERVALO`).
- `DEPLOY_CERT_CICLOS` (por defecto 1) exige MQTT y lag en orden durante N ciclos de ingesta, separados por
  `DEPLOY_CERT_INTERVALO_CICLO` segundos (por defecto 300). Cada ciclo extra alarga el deploy ese tiempo; el primero que
  falla revierte. Un ciclo sin telemetría no cuenta como falla.
- Con la certificación en verde corre la prueba de humo pública (`scripts/smoke_post_deploy.py`, por Cloudflare). Si
  falla, **avisa y no revierte**; queda en `smoke_publico` del informe. `DEPLOY_PUBLIC_HEALTH_URL` cambia la URL y,
  definida vacía, la desactiva.
- Una vuelta atrás incompleta (restauración, `git checkout`, dependencias o `systemctl restart` fallidos) **sale con
  código 3**; los demás fallos salen con 1. `rollback_errores` lista los pasos fallidos y `rollback.tipo` refleja solo lo que
  volvió atrás (`null` si nada).
- Un aborto previo a tener un dump válido no genera informe: el esquema exige `backup.tamano_bytes >= 1`.

### Dependencias cuando no hay `pip-sync` (#384)

`pip-tools` está solo en `requirements-dev.lock`, así que el venv de la VPS puede no tener `pip-sync`. En ese caso el
script usa `pip install -r requirements.lock`, que **instala lo que falta y no desinstala lo que sobra**. Lo avisa en
consola y lo deja en el informe: `sincronizacion_dependencias` (`pip-sync` o `pip-install`) y
`paquetes_fuera_del_lock` (`null` si no se pudo comparar).

| Opción | Evaluación |
|---|---|
| **Informar y no desinstalar (elegida)** | Sin cambios en la VPS ni sorpresas en el primer deploy; la limpieza queda a la vista |
| Sumar `pip-tools` al lock de producción | Siempre sincroniza, pero mete herramientas de desarrollo en producción (contra #384) |
| Desinstalar desde el script | Reimplementa `pip-sync`; puede borrar algo instalado a mano que otro proceso usa (el timer de NILM comparte el venv) |
| Abortar sin `pip-sync` | Bloquea el primer deploy |

Si el venv **ya tiene** `pip-sync`, el script lo usa y desinstala lo que sobra.

**Limpieza, en ventana propia y con confirmación del dueño** (no es parte del deploy): revisar la lista del informe y
correr `pip-sync` desde un venv descartable, sin instalarlo en el de la aplicación:

```bash
python3 -m venv /tmp/venv-piptools && /tmp/venv-piptools/bin/pip install pip-tools
/tmp/venv-piptools/bin/pip-sync --dry-run --python-executable .venv/bin/python requirements.lock   # revisar
/tmp/venv-piptools/bin/pip-sync --python-executable .venv/bin/python requirements.lock
rm -rf /tmp/venv-piptools
```

### Permisos y ubicación de los backups

El dump y el listado de dependencias nacen con modo 600, y el directorio de backups queda sin acceso para otros. El
script fija `umask 022` para que el checkout quede legible aunque el operador tenga uno más cerrado.

El directorio por defecto sigue siendo `<árbol>/backups`. En la VPS conviene sacarlo del árbol, porque un
`git clean -x` borraría los backups. `/var/backups` no sirve (es 700 de `root`). Ubicación recomendada, pasada en
`DEPLOY_BACKUP_DIR`: `/var/lib/datamaq-telemetry-backups/<entorno>`. El directorio padre
`/var/lib/datamaq-telemetry-backups` lo crea el dueño en la VPS, con dueño `datamaq` y modo 750; el script crea el
subdirectorio. Sin el padre creado, no pasar la variable.

### Primer deploy con el gate de CI (propuesta, sin ejecutar)

Los árboles desplegados todavía no contienen `scripts/deploy-local.sh`, y `gh` no tiene sesión en la VPS.

#### Credencial de `gh`: token por variable en cada deploy

Token *fine-grained* limitado a este repositorio, de solo lectura (Contents, Pull requests y Actions), con vencimiento
corto. Lo crea y guarda el dueño. Los permisos exactos y si la organización exige aprobarlo no están verificados.

| Opción | A favor | En contra |
|---|---|---|
| **`GH_TOKEN` en cada deploy (recomendada)** | No queda ninguna credencial en el servidor | Un paso manual; el token queda en la shell hasta el `unset` (el script lo quita de su entorno después del gate) |
| `gh auth login` persistente | Sin pasos por deploy | Credencial en texto plano en el home de `datamaq`, el usuario que además correría la aplicación; el login por navegador otorga permisos amplios |
| `--emergencia` sin credencial | Nada que configurar | Anula el gate: es solo para incidentes |

#### Desde dónde ejecutarlo: una copia del script extraída del tag

Se ejecuta una copia **fuera del árbol**. Así el script parte del commit que está desplegado y el rollback vuelve a él.

No hacer `git checkout <tag>` antes de correrlo: el script tomaría el commit nuevo como "anterior" y el rollback no
revertiría nada. `deploy-server.sh` desde la estación queda como alternativa, pero no ejercita el gate.

#### Tag de release

El script despliega un tag que ya exista en `origin`. Hoy solo hay tags `archivo/*`.

Formato `vAAAA.MM.DD` (con `-2`, `-3` si hay más de uno en el día), tag anotado. Lo crea quien prepara el release,
**solo con autorización del dueño**, sobre un commit que sea el resultado de un PR mergeado (decisión técnica de la
sesión orquestadora, 2026-12-04):

```bash
git fetch origin
git tag -a vAAAA.MM.DD origin/develop -m "Release de staging vAAAA.MM.DD"   # producción: origin/main
git push origin refs/tags/vAAAA.MM.DD
```

Subir **ese** tag, nunca `git push --tags`: publicaría también tags locales que no son releases.

#### Pasos (staging primero)

Precondiciones, a confirmar por DevOps:

- El usuario que despliega puede hacer `sudo systemctl` sobre el servicio.
- Existe un tag sobre un commit de `develop` (ver "Tag de release").
- El dueño creó `/var/lib/datamaq-telemetry-backups`; si no, quitar `DEPLOY_BACKUP_DIR` del comando.
- `git status --porcelain --untracked-files=no` vacío. El script aborta si hay cambios locales, o archivos sin
  seguimiento que el tag pisaría, también con `--emergencia`.

```bash
cd /var/www/datamaq-telemetry-dev
git status --porcelain --untracked-files=no   # tiene que salir vacío
git fetch --tags origin
git show <tag>:scripts/deploy-local.sh > ~/deploy-local-<tag>.sh
read -rs GH_TOKEN && export GH_TOKEN          # pegar el token; no queda en el historial
DEPLOY_BACKUP_DIR=/var/lib/datamaq-telemetry-backups/staging \
  bash ~/deploy-local-<tag>.sh <tag> --entorno staging --confirmado-por "<quién confirmó>"
unset GH_TOKEN
```

Producción va después, con la misma secuencia, una vez hecho el release (`release/AAAA-MM-DD` → `main`, ver `CONTRIBUTING.md`) y con un tag sobre `main`.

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
     --incidente "YYYY-MM-DD_slug" --confirmado-por "<nombre>" --motivo-emergencia "<incidente>"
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

## 6. Base nueva: primera escritura de auditoría

Con `audit_logs` vacía, dos operaciones auditadas simultáneas pueden chocar en MySQL (error 1213, *deadlock*) y una
falla. Se vio en una base descartable, en 9 de 12 intentos; con registros previos no pasó en 150. No afecta a una base
con historia. En una nueva, hacer un primer inicio de sesión antes de abrirla a varios usuarios.

---

## Requisitos y límites que no se ven en los comandos

- **`OBSERVABILITY_TOKEN` tiene que estar en el `.env` del servicio.** Sin él `/health/build` no informa el commit y
  `scripts/deploy-server.sh` revierte. Lo carga el dueño, sin mostrarlo:
  ```bash
  printf 'OBSERVABILITY_TOKEN=%s\n' "$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')" >> .env
  ```
- **`scripts/deploy-server.sh` se corre desde afuera de la VPS**, por SSH y sin ser root.
- **Datos maestros:** el deploy trae todo `origin/main` de `datamaq-data`. Revisar antes qué cambios entran. El rollback
  no los revierte: si un YAML nuevo rompe el arranque, hay que volver `data/` a mano.
- **`deploy/mosquitto/` no se despliega con el backend.** La configuración del broker se cambia aparte, con su propia
  autorización: la ACL solo deja a cada medidor en sus tópicos si su usuario es su `device_uid`.
- **Certificación completa:** `scripts/certificar_deploy.py --entorno produccion --commit <sha> --rapido`, con
  `OBSERVABILITY_TOKEN` exportado. `token_ausente` es que falta; `token_sin_efecto`, que no coincide con el del servicio.
