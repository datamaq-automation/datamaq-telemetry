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
