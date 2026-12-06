# Política y Procedimientos de Respaldos Cifrados (RPO / RTO) — ISO/IEC 27001 A.8.13

Este documento define los objetivos de continuidad, cifrado, verificación de integridad y ensayo de restauración de respaldos de **Datamaq Telemetry**, alineado con `scripts/deploy-local.sh`, `scripts/refrescar_staging.sh` y `scripts/verificar_respaldo.py`.

---

## 1. Objetivos RPO y RTO

| Parámetro | Objetivo | Alcance |
|---|---|---|
| **RPO** (*Recovery Point Objective*) | **≤ 24 horas** (backups diarios automatizados; **≤ 1 hora** previo a cada deploy vía `deploy-local.sh`) | Base relacional MySQL (`devices`, `organizations`, `facilities`, `users`, `audit_logs`, `telemetry_*`) |
| **RTO** (*Recovery Time Objective*) | **≤ 60 minutos** (restauración de dump + verificación `/health/ready` y `certificar_deploy.py`) | Servicio API + Worker MQTT en VPS |

---

## 2. Cifrado en Reposo e Integridad (AES-256-GCM + SHA-256)

Todo respaldo destinado a almacenamiento externo o archivo frío debe:

1. **Generarse de forma consistente:** `mysqldump --single-transaction --routines --triggers` con baja prioridad (`ionice -c 3 nice -n 19`) y permisos `600` (`umask 077`).
2. **Comprimirse** (`gzip` / `zstd`).
3. **Cifrarse en reposo con AES-256-GCM** (clave de 256 bits almacenada fuera del repositorio y separada del directorio de dumps, p. ej. `BACKUP_ENCRYPTION_KEY_HEX` o archivo con permisos `0400`). Sin la clave privada/simétrica correspondiente, el archivo `.enc` es ilegible.
4. **Acompañarse de un manifiesto de integridad `.sha256`** que registra el hash SHA-256 del archivo cifrado, su tamaño en bytes y la marca temporal UTC.

---

## 3. Procedimiento de Respaldo, Verificación y Ensayo (*Drill Recovery*)

### 3.1 Cifrar un respaldo existente

```bash
./.venv/bin/python scripts/verificar_respaldo.py cifrar \
  --entrada backups/pre_deploy_produccion_20261206.sql.gz \
  --salida backups/pre_deploy_produccion_20261206.sql.gz.enc \
  --clave-env BACKUP_ENCRYPTION_KEY_HEX
```

Genera `<salida>` (formato `DMQBKP1` + nonce 12B + ciphertext + tag GCM 16B) y `<salida>.sha256`.

### 3.2 Verificar integridad y descifrar (sin exponer clave por CLI)

```bash
./.venv/bin/python scripts/verificar_respaldo.py verificar \
  --entrada backups/pre_deploy_produccion_20261206.sql.gz.enc \
  --clave-env BACKUP_ENCRYPTION_KEY_HEX \
  --salida-json reports/verificacion_respaldo.json
```

El verificador:
1. Comprueba el hash SHA-256 contra `<entrada>.sha256`; si no coincide o falta, **aborta de inmediato** con código distinto de cero.
2. Descifra con AES-256-GCM; si la clave es incorrecta o el tag fue alterado, **aborta** con alerta clara.
3. Valida la integridad del stream comprimido (`gzip`) y, opcionalmente, restaura en una base temporal aislada (limpiada siempre al finalizar) o vía `scripts/refrescar_staging.sh` (anonimizado en staging).

---

## 4. Evidencia de Ensayo de Restauración

Cada ejecución de `scripts/refrescar_staging.sh` y `scripts/verificar_respaldo.py` emite un informe JSON con `resultado`, `duracion_s`, `tamano_restaurado_bytes` y `timestamp` UTC, utilizable como evidencia trimestral de ensayo de restauración bajo **ISO/IEC 27001 A.8.13**.

---

## 5. Reglas Operativas (No Negociables)

- Prohibido versionar claves de cifrado, dumps reales o archivos `.my.cnf` en git.
- Los respaldos pre-deploy en `scripts/deploy-local.sh` se almacenan fuera de `/tmp` (`$BACKUP_DIR`, permisos `700`/`600`).
- Ningún ensayo de restauración sobre datos reales de producción se ejecuta sin anonimización previa (`scripts/refrescar_staging.sh`).
