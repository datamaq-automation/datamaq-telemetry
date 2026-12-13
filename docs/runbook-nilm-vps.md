# Runbook: timer NILM en la VPS

> Para DevOps (sesión `datamaq-vps`). **Este documento no se ejecuta desde ninguna sesión de desarrollo.**
> Cada comando de escritura o de `sudo` se hace en `datamaq-vps` con la confirmación del dueño, como
> manda `AGENTS.md` §1. Decisión de origen: `decisions/2026-11-21_desagregacion-nilm-arquitectura-batch-diario.md`
> (repo padre), con la adenda del mismo día.

## 1. Qué se instala

| Pieza | Dónde queda | Qué hace |
|---|---|---|
| `datamaq-nilm.service` | `/etc/systemd/system/` | Un `oneshot` que ejecuta `scripts/nilm_diario.sh` como `datamaq`. |
| `datamaq-nilm.timer` | `/etc/systemd/system/` | Dispara el service todos los días a las **03:30 UTC** (00:30 en Buenos Aires). |
| `/etc/datamaq-nilm/nilm.env` | VPS, fuera del repo | Variables de ruta y de base (ver §5). Plantilla: `deploy/systemd/nilm.env.example`. |

El pipeline procesa el **día argentino que ya cerró (D-1)**. Por cada medidor con al menos una carga activa
con firma `CONFIRMADA`: exporta las firmas, extrae las lecturas del día, desagrega en `datamaq-ml` e importa
los intervalos a `load_activity_intervals`. Un medidor con error no frena a los demás.

**Prerrequisito de código:** las unidades y `scripts/nilm_diario.sh` están en `develop`. Llegan a la VPS solo con
el release a `main` que el dueño autorice. Verificar antes de instalar que `scripts/nilm_diario.sh` existe en el
checkout de producción.

## 2. Prerrequisitos de la VPS

**Python.**
- `datamaq-telemetry`: el venv de producción usa Python **3.12** (`/var/www/datamaq-telemetry/.venv`, como dice
  `AGENTS.md` de telemetry, sección «Workflow de dependencias»).
- `datamaq-ml`: su `pyproject.toml` declara `requires-python = ">=3.10"`. Su `requirements.txt` no fija versión
  de intérprete (`fastapi`, `scikit-learn>=1.5`, `pandas>=2.1`, `joblib`). Su `run.sh` crea el `.venv` con el
  `python3` del sistema. **Verificar `python3 --version` en la VPS: tiene que ser 3.10 o superior.** Si no lo es,
  instalar un 3.10+ aparte y crear el venv de ML con ese intérprete antes de correr `run.sh`.
- Memoria: ML con `scikit-learn` y `pandas` ronda 150–250 MB durante la corrida
  (`padre/decisions/2026-11-21_desagregacion-nilm-arquitectura-batch-diario.md`, §2).
  Por eso el timer es diario y no un daemon.

**Usuario y directorios.** `datamaq` ya existe en la VPS (`padre/AGENTS.md`, §2: git se corre como
`sudo -u datamaq`). Crear, con la confirmación del dueño:

```bash
sudo install -d -o datamaq -g datamaq -m 750 /var/lib/datamaq-nilm      # trabajo: CSV, firmas, salidas
sudo install -d -o root -g datamaq -m 750 /etc/datamaq-nilm             # configuración del timer
```

Los nombres `/var/lib/datamaq-nilm`, `/var/www/datamaq-ml` y `/etc/datamaq-nilm` son **propuestos**. Si DevOps usa
otros, cambiar las rutas en `nilm.env` y en las dos líneas de `ReadWritePaths` y `ExecStart`/`WorkingDirectory`
del service. Después correr `systemd-analyze verify` sobre las unidades.

## 3. Clonar `datamaq-ml` con una deploy key de solo lectura

No se genera ninguna clave en este documento. El procedimiento que sigue DevOps, con confirmación del dueño:

1. Como `datamaq`, generar un par de claves dedicado para este repo (por ejemplo `ed25519`), en
   `/home/datamaq/.ssh/`. La clave privada queda en la VPS y nunca sale de ella.
2. En GitHub, `datamaq-automation/datamaq-ml` → *Settings → Deploy keys → Add deploy key*. Pegar **solo la clave
   pública**. **No marcar "Allow write access"**: la clave tiene que quedar de solo lectura.
3. En `/home/datamaq/.ssh/config`, un `Host` dedicado (por ejemplo `github-datamaq-ml`) que apunte a esa clave con
   `IdentitiesOnly yes`. No reutilizar claves de otros repos.
4. Clonar, como `datamaq`:
   `git clone git@github-datamaq-ml:datamaq-automation/datamaq-ml.git /var/www/datamaq-ml`.
5. Preparar el entorno de ML: `cd /var/www/datamaq-ml && ./run.sh install`.
6. Verificar que la clave no puede escribir: un `git push` de prueba **no** se hace; alcanza con confirmar en
   GitHub que la deploy key figura como *read-only*.

## 4. Usuario de MySQL: lectura y solo lo necesario para importar

El pipeline necesita, de la base `datamaq_telemetry`:

- **Lectura** de `telemetry_instantaneous` (P, Q; el extractor), `telemetry_energy` (energía acumulada) y `loads`
  (catálogo de cargas y firmas; el exportador, el listado de medidores y el importador).
- **Escritura** solo sobre `load_activity_intervals` (el importador reemplaza la ventana del día).

Dejarlo como usuario propio, separado del usuario de la API. El SQL es el mínimo; **la contraseña la genera
DevOps y no va en este documento ni en el repo**:

```sql
CREATE USER 'datamaq_nilm'@'localhost' IDENTIFIED BY '<CONTRASEÑA_GENERADA_POR_DEVOPS>';
GRANT SELECT ON datamaq_telemetry.telemetry_instantaneous TO 'datamaq_nilm'@'localhost';
GRANT SELECT ON datamaq_telemetry.telemetry_energy        TO 'datamaq_nilm'@'localhost';
GRANT SELECT ON datamaq_telemetry.loads                   TO 'datamaq_nilm'@'localhost';
GRANT SELECT, INSERT, UPDATE, DELETE ON datamaq_telemetry.load_activity_intervals TO 'datamaq_nilm'@'localhost';
```

Notas:
- **Sin privilegios sobre `devices`, `telemetry_*` de escritura, ni DDL.** El pipeline no crea tablas ni columnas.
- Si al importar MySQL devuelve un error de permisos sobre una clave foránea (`load_activity_intervals` referencia
  `devices` y `loads`), agregar `GRANT REFERENCES` sobre esa tabla padre y repetir la prueba en seco. No conceder
  más de lo que MySQL pida, y dejar constancia en el reporte.
- `UPDATE` y `DELETE` solo sobre `load_activity_intervals`. Las filas `CORRECCION_HUMANA` no se tocan
  (`reemplazar_ventana` las protege en código).

**Cómo usa el pipeline esas credenciales.** `Settings` de telemetry lee primero las variables de entorno y después
el `.env` del repo. Por eso la credencial de NILM va en `/etc/datamaq-nilm/nilm.env` (640, `root:datamaq`) como
`DB_USER` y `DB_PASSWORD`, y el service la toma con `EnvironmentFile`. Del `.env` de la API sale el resto de la
configuración; si faltan esas dos variables, el pipeline corre con el usuario de la API sin avisar.
**Decisión pendiente del dueño:** si se acepta que la credencial viva en `nilm.env` de la VPS, o si prefiere otro
mecanismo. Este documento no la decide.

## 5. Configuración: `/etc/datamaq-nilm/nilm.env`

Partir de `deploy/systemd/nilm.env.example`. Variables que usa el pipeline:

| Variable | Obligatoria | Valor propuesto |
|---|---|---|
| `NILM_WORK_DIR` | sí | `/var/lib/datamaq-nilm` |
| `NILM_ML_DIR` | sí | `/var/www/datamaq-ml` |
| `NILM_ETIQUETA` | no | `Trafo arriba` (etiqueta humana para ML, no identifica el medidor) |
| `NILM_PYTHON` | no | `/var/www/datamaq-telemetry/.venv/bin/python` |
| `NILM_DEVICE_ID` / `NILM_DISPOSITIVOS` | no | **No definir.** Sin ellas, el pipeline procesa todos los medidores con firma `CONFIRMADA`. |
| `DB_USER` / `DB_PASSWORD` | sí (ver §4) | usuario `datamaq_nilm` y su contraseña |

El archivo no se versiona y tiene permisos 640. No pegar su contenido en tickets ni en el repo.

## 6. Instalar (con confirmación del dueño en `datamaq-vps`)

**`datamaq-nilm.timer` no se habilita hasta que exista al menos una firma `CONFIRMADA`**
(datamaq-automation/0-datamaq-orquestador#208: hoy `loads` está vacía). Hasta entonces se copian y verifican las
unidades, sin ejecutar la línea `systemctl enable --now`.

```bash
sudo cp /var/www/datamaq-telemetry/deploy/systemd/datamaq-nilm.service /etc/systemd/system/
sudo cp /var/www/datamaq-telemetry/deploy/systemd/datamaq-nilm.timer   /etc/systemd/system/
sudo systemd-analyze verify /etc/systemd/system/datamaq-nilm.service /etc/systemd/system/datamaq-nilm.timer
sudo systemctl daemon-reload
# Solo con una firma CONFIRMADA (ver arriba):
sudo systemctl enable --now datamaq-nilm.timer
systemctl list-timers datamaq-nilm.timer
```

**No** habilitar el service (`systemctl enable datamaq-nilm.service`): lo dispara el timer.

Verificar la seguridad de la unidad: `systemd-analyze security datamaq-nilm.service`. El puntaje de hardening
no tiene que empeorar frente a las demás unidades de `datamaq`.

## 7. Probar en seco antes de la primera corrida real

`NILM_DRY_RUN=1` imprime el plan de los cuatro pasos por medidor, sin ejecutar nada, sin consultar la base y sin
tocar archivos. Como `datamaq`, con el mismo entorno que el service:

```bash
sudo -u datamaq bash -c 'set -a; . /etc/datamaq-nilm/nilm.env; set +a; NILM_DRY_RUN=1 /var/www/datamaq-telemetry/scripts/nilm_diario.sh 2026-11-21'
```

Para validar un JSON de desagregación sin escribir en la base:

```bash
sudo -u datamaq /var/www/datamaq-telemetry/.venv/bin/python /var/www/datamaq-telemetry/scripts/importar_intervalos_nilm.py \
  --archivo <RUTA_DEL_JSON> --validar-solo
```

La primera corrida real no se hace a mano sin el dueño: se espera el disparo de las 03:30 UTC del día siguiente, o
un `systemctl start datamaq-nilm.service` que el dueño confirme.

## 8. Dónde quedan los logs

- Todo sale por el **journal**: `journalctl -u datamaq-nilm` (por fecha, `--since "2026-11-21 03:00"`).
- El código 4 (importado con colisiones de ventana omitidas) queda como advertencia del identificador
  `datamaq-nilm` (`logger -p user.warning`). Se busca con `journalctl -t datamaq-nilm -p warning`.
- Los CSV diarios, las firmas exportadas y las salidas JSON quedan en `/var/lib/datamaq-nilm/`
  (`mediciones/`, `firmas_<device>.json`, `salida/`). Son datos de medidores: no se copian fuera de la VPS.
- Un fallo de listado de dispositivos deja su detalle en `/var/lib/datamaq-nilm/listado_dispositivos.err`.

## 9. Desactivar

```bash
sudo systemctl disable --now datamaq-nilm.timer
```

Con eso no vuelve a disparar. El service no queda activo.

## 10. Revertir por completo

1. Desactivar el timer (§9).
2. `sudo rm /etc/systemd/system/datamaq-nilm.service /etc/systemd/system/datamaq-nilm.timer` y
   `sudo systemctl daemon-reload`.
3. Quitar la configuración y los datos de trabajo, si el dueño lo aprueba: `/etc/datamaq-nilm/` y
   `/var/lib/datamaq-nilm/`.
4. Quitar el clon de ML si ya no se usa: `/var/www/datamaq-ml`. La deploy key se revoca en GitHub.
5. Revocar la base: `DROP USER 'datamaq_nilm'@'localhost';`.
6. **Datos ya importados:** las filas `INFERIDA` de `load_activity_intervals` se borran solo si el dueño lo decide,
   por medidor y por rango de fechas, con un `SELECT` de conteo antes del `DELETE`. El importador nunca toca las
   `CORRECCION_HUMANA`, así que una corrección humana sobrevive a cualquier reversión.

## 11. Qué no cubre este runbook

- La validación de un día real de punta a punta (extracción → ML → importación) sigue pendiente; la hace el dueño
  con su configuración local y con datos que él elige.
- La cadencia de muestreo y los armónicos no cambian con este timer.
- Ninguno de los comandos de este documento se ejecutó al escribirlo.
