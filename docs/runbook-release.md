# Runbook del release `develop` → `main` (deploy manual por DevOps)

Complementa `docs/deploy.md` (procedimiento general) con lo **específico de este release**. El merge a `main` y el deploy los decide y autoriza el dueño; este documento no los dispara.

**Estado de partida verificado (2026-12-02):** producción corre `4d6aa03` (2026-11-25), con la base en la revisión Alembic `9a48a30d4190`. Está 58 commits por detrás de `main` y 75 por detrás de `develop`: el salto trae más que los 18 commits que `develop` tiene sobre `main`.

---

## 1. Antes del deploy (lo que no hace el script)

1. **Cargar `OBSERVABILITY_TOKEN` en el `.env` del servicio** (lo hace el dueño; hoy falta en producción y en dev). Se genera y se agrega sin imprimir el valor:

   ```bash
   # En la VPS, en /var/www/datamaq-telemetry, como el usuario del servicio. No cambia el modo del archivo.
   printf 'OBSERVABILITY_TOKEN=%s\n' "$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')" >> .env
   ```

   Sin esta variable, **el deploy aborta antes de tocar la base** (el script lo exige y revierte solo el código, con un mensaje que lo dice). Si el script no la exigiera, fallarían igual la certificación post-deploy y la verificación de `/health/build`, y `/health/ready` y `/health/build` dejarían de informar commit y detalle a quien no tenga JWT. El valor no se escribe en logs ni en el informe de certificación.

2. **Datos maestros:** `deploy-server.sh` hace `git -C data pull --ff-only`, que trae todo `origin/main` de `datamaq-data`. Revisar antes `git log` de ese remoto contra el de la VPS (ver `AGENTS.md`, "Datos maestros").

3. **Respaldo persistente:** el dump pre-migración va por defecto a `<árbol>/backups/pre-migracion` (se conservan los 5 más nuevos). `DEPLOY_BACKUP_DIR` permite otro directorio persistente; no usar `/tmp`, que se limpia solo. El usuario del deploy tiene que ser dueño del directorio.

## 2. Deploy

`scripts/deploy-server.sh` **se corre desde una máquina externa por SSH**, con un usuario que no sea root, y se niega a ejecutarse dentro de la VPS. Variables: `DEPLOY_SSH_HOST`, `DEPLOY_SSH_PORT`, `DEPLOY_SSH_USER`, `DEPLOY_REMOTE_DIR`, `DEPLOY_SERVICE_NAME` (en `scripts/.env.deploy` o en el entorno), más `DEPLOY_BRANCH=main`, `DEPLOY_COMMIT=<sha>` y `DEPLOY_BACKUP_DIR`.

Qué hace, en orden:

1. Guarda el commit y las dependencias actuales (`pip freeze`) para rollback.
2. `git fetch` y `merge --ff-only` de la rama indicada.
3. `pip install -r requirements.lock` (no `pip-sync`, ver §4).
4. Sincroniza `data/`, normaliza permisos y exige `OBSERVABILITY_TOKEN` en el `.env` (§1).
5. Escribe `build_info.json`.
6. Dump pre-migración (`mysqldump`, modo 600, validado).
7. `scripts/check_pending_migrations.py`: si hay migraciones, para el servicio, corre `alembic upgrade head` y lo vuelve a arrancar; si no, solo reinicia.
8. Verifica `/health` y `/health/build` (con el token, comparando el commit) y revierte código y base si falla.

### Migraciones de este release

Hay **3 migraciones pendientes** en producción, aditivas (expandir, política de `AGENTS.md`):

| Orden | Revisión | `down_revision` | Archivo |
|---|---|---|---|
| 1 | `b1c2d3e4f5a6` | `9a48a30d4190` | `add_identity_to_organizations` |
| 2 | `c2d3e4f5a6b7` | `b1c2d3e4f5a6` | `add_facility_zones_and_device_layouts` |
| 3 | `d3e4f5a6b7c8` | `c2d3e4f5a6b7` | `expansion_topologia_unifilar_y_devices` |

Verificado en `origin/develop` y en `origin/main` (2026-12-02): las dos ramas tienen el mismo único head, `d3e4f5a6b7c8`, y la cadena es lineal desde `9a48a30d4190`. No hay heads dobles. Nota: en dev, `current` es `c2d3e4f5a6b7` porque el código de dev todavía no tiene `d3e4f5a6b7c8`; se corrige solo al desplegar este release.

## 3. Rollback

Solo de código (`docs/deploy.md` §4), no `alembic downgrade`: las migraciones son aditivas. Si el health falla, el script ya revierte código y restaura la base desde el dump.

## 4. Opcional, aparte: limpiar el venv

El deploy usa `pip install -r requirements.lock`, que **instala lo que falta pero no desinstala lo que sobra**. Si este release incluye la retirada de `SchedulerTI` (#475), `apscheduler`, `pytz`, `six` y `tzlocal` quedan instalados sin uso hasta que se limpie el venv (`pip-sync requirements.lock` lo haría). No afecta al servicio; se hace en una ventana propia.

## 5. Certificación manual (opcional)

El script ya certifica con `/health` y `/health/build`. Para la certificación completa (migraciones, logs):

```bash
export OBSERVABILITY_TOKEN="$(grep -E '^OBSERVABILITY_TOKEN=' .env | cut -d= -f2-)"
.venv/bin/python scripts/certificar_deploy.py --entorno produccion --commit <sha_desplegado> --rapido
```

Si falta el token, el informe dice `token_ausente`; si el valor no coincide con el del servicio, `token_sin_efecto` (revisar el `.env` y reiniciar).

---

## 6. FUERA de este release: `deploy/mosquitto/`

Los cambios de `deploy/mosquitto/` (`mosquitto.acl` nuevo y `mosquitto.conf` con `password_file` y `acl_file`) **no forman parte de este deploy** y ningún script los aplica. Según DevOps (2026-12-02), **producción ya corre** con `allow_anonymous false`, `password_file` y `acl_file` en `/etc/mosquitto`. Lo pendiente es solo verificar que el ACL del repo coincida con el de producción; no se modifica nada del broker.

> ⚠️ **Advertencia:** la ACL autoriza a cada medidor solo sobre sus propios tópicos usando su **username** (`pattern ... %u`). Los medidores deben conectar con `username = device_uid`; si alguno conecta con otro username, se corta su ingesta. Cualquier cambio al broker exige una decisión y una ventana propias.
