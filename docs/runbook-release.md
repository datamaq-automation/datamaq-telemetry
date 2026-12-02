# Runbook del release `develop` → `main` (deploy manual por DevOps)

Complementa `docs/deploy.md` (procedimiento general) con lo **específico de este release**. El merge a `main` y el deploy los decide y autoriza el dueño; este documento no los dispara.

**Estado de partida verificado (2026-12-02):** producción corre `4d6aa03` (2026-11-25), 58 commits por detrás de `main` y 75 por detrás de `develop`. El salto trae más que los 18 commits que `develop` tiene sobre `main`.

---

## 1. Qué debe aplicar DevOps y en qué orden

| # | Paso | Comando (en `/var/www/datamaq-telemetry`, como usuario `datamaq`, nunca root) | Por qué |
|---|------|------|------|
| 0 | Respaldo de la base | lo hace `deploy-local.sh` (mysqldump a `backups/`); si se deploya a mano, hacerlo antes | El paso 3 cambia el esquema. |
| 1 | Traer el tag autorizado | `git fetch origin main --tags && git checkout <tag>` | Código a desplegar. |
| 2 | Sincronizar dependencias | `.venv/bin/pip-sync requirements.lock` | El lock cambia: `requirements.txt` deja de incluir las herramientas de test (van a `requirements-dev.lock`, que **no** se instala en producción) y, si se incluye #475, salen `apscheduler`, `pytz`, `six` y `tzlocal`. |
| 3 | Migraciones | `APP_ENV=production .venv/bin/alembic upgrade head` | Hay 3 migraciones de topología que producción aún no tiene: `b1c2d3e4f5a6`, `c2d3e4f5a6b7`, `d3e4f5a6b7c8`. |
| 4 | Variable nueva en `.env` | agregar `OBSERVABILITY_TOKEN=<valor aleatorio largo>` | Sin ella, `/health/build` y `/health/ready` no informan commit ni detalle a nadie sin JWT. Es opcional para el servicio (default vacío), pero **la certificación la necesita**. |
| 5 | Reinicio | `sudo systemctl restart datamaq-telemetry` | El proceso toma el `.env` y el código nuevos al arrancar. |
| 6 | Certificación | ver §2 | Confirma commit, salud y migraciones. |

`scripts/deploy-local.sh <tag> --entorno produccion` ejecuta los pasos 0 a 6 (con rollback de código si la certificación falla). Con él, el único paso previo manual es agregar `OBSERVABILITY_TOKEN` al `.env` (paso 4): el script lo lee de ahí para certificar.

**Variables de entorno:** las únicas nuevas respecto de `main` son `OBSERVABILITY_TOKEN`. `OCR_FALLBACK_HABILITADO` y `OCR_MAX_CONCURRENTES` ya existen en `main` y tienen default seguro (`False` y `2`).

**Sin cambios:** unidades systemd, puertos (8885 producción, 8886 staging).

## 2. Certificación

```bash
export OBSERVABILITY_TOKEN=<el mismo valor del .env>   # no hace falta si se usa deploy-local.sh
.venv/bin/python scripts/certificar_deploy.py --entorno produccion --commit <sha_desplegado> --rapido
```

- Si falta el token, el informe lo dice (`motivo: token_ausente`) en lugar de reportar una discrepancia de commit.
- Si el token está pero el valor no coincide con el del servicio, dice `motivo: token_sin_efecto`: revisar el `.env` y reiniciar.
- El valor del token nunca se escribe en el informe JSON.

## 3. Rollback

Solo de código, nunca `alembic downgrade` (política "expandir y contraer", `docs/deploy.md` §4). Las 3 migraciones de topología son aditivas.

---

## 4. FUERA de este release: `deploy/mosquitto/` (paso aparte)

El cambio en `deploy/mosquitto/` (`mosquitto.acl` nuevo y `mosquitto.conf` con `password_file` y `acl_file`) **no forma parte del deploy de este release** y ningún script de deploy lo aplica. **No se aplica junto con los pasos anteriores.**

> ⚠️ **Advertencia:** la ACL autoriza a cada medidor solo sobre sus propios tópicos usando su **username** (`pattern ... %u`). Los medidores deben conectar con `username = device_uid`; si alguno conecta con otro username, o sin credenciales, **se corta su ingesta**. Aplicarlo exige una decisión y una ventana propias, con verificación previa de cómo conecta cada medidor.
