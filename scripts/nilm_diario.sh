#!/usr/bin/env bash
# Pipeline NILM diario (decisión 2026-11-21, repo padre). Punto de entrada del timer de DevOps.
#
# Por cada dispositivo, en orden:
#   1. Exportar firmas CONFIRMADA de telemetry     -> $NILM_WORK_DIR/firmas_<device>.json
#   2. Extraer lecturas del día (P, Q, energía)    -> $NILM_WORK_DIR/mediciones/<device>_<fecha>.csv
#   3. Desagregar en datamaq-ml                    -> $NILM_WORK_DIR/salida/nilm_<device>_<fecha>.json
#   4. Importar intervalos a telemetry (idempotente) -> load_activity_intervals
#
# Qué dispositivos se procesan:
#   - NILM_DEVICE_ID definido: solo ese.
#   - NILM_DISPOSITIVOS definido (ids separados por espacio, coma o salto de línea): esa lista.
#   - Si no: todos los que tengan al menos una carga activa con firma CONFIRMADA, según
#     scripts/listar_dispositivos_nilm.py. Sin ninguno, sale con 2 y lo dice.
#
# Un dispositivo con error no frena a los demás: se procesa todo y al final se resume.
#
# Configuración por variables de entorno (no se lee ningún .env):
#   NILM_WORK_DIR    (obligatoria) directorio de trabajo; se crea si no existe.
#   NILM_ML_DIR      (obligatoria) clon de datamaq-ml, con su run.sh.
#   NILM_DEVICE_ID   (opcional) procesa solo este dispositivo.
#   NILM_DISPOSITIVOS (opcional) lista explícita; no consulta la base para armarla.
#   NILM_ETIQUETA    etiqueta humana para datamaq-ml (default: "Trafo arriba").
#   NILM_PYTHON      intérprete de telemetry (default: el .venv de este repo).
#   NILM_DRY_RUN=1   imprime los comandos sin ejecutarlos: no consulta la base ni toca archivos.
#
# Uso: scripts/nilm_diario.sh [FECHA_AAAA-MM-DD]     (sin fecha: D-1 en Argentina)
#
# Código de salida:
#   - Si algún dispositivo falló: el código del primer dispositivo que falló (1, 2, 3 o 4 del
#     paso que corresponda; el 4 de importación con omisiones no cuenta como falla).
#   - Si ninguno falló pero alguno importó con colisiones omitidas: 4.
#   - Si todo salió bien: 0.
#   - 2 si no hay dispositivos para procesar (con mensaje).
set -uo pipefail

TELEMETRY_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PY="${NILM_PYTHON:-$TELEMETRY_DIR/.venv/bin/python}"
WORK="${NILM_WORK_DIR:?definí NILM_WORK_DIR}"
ML_DIR="${NILM_ML_DIR:?definí NILM_ML_DIR (clon de datamaq-ml)}"
ETIQUETA="${NILM_ETIQUETA:-Trafo arriba}"
DRY="${NILM_DRY_RUN:-0}"
FECHA="${1:-$(TZ=America/Argentina/Buenos_Aires date -d yesterday +%F)}"

if ! [[ "$FECHA" =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}$ ]]; then
  echo "[nilm_diario] fecha inválida: '$FECHA' (se espera AAAA-MM-DD)" >&2
  exit 2
fi

MEDICIONES="$WORK/mediciones"
SALIDA_DIR="$WORK/salida"
ERR_LISTADO="$WORK/listado_dispositivos.err"
UUID_RE='^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$'

paso() { echo "[nilm_diario] $*"; }

# Ejecuta un comando; en dry run solo lo imprime.
ejecutar() {
  paso "+ $*"
  if [ "$DRY" = "1" ]; then return 0; fi
  "$@"
}

# Como `ejecutar`, pero desde otro directorio (el run.sh de datamaq-ml asume su propia carpeta).
ejecutar_en() {
  local dir="$1"
  shift
  paso "+ (en $dir) $*"
  if [ "$DRY" = "1" ]; then return 0; fi
  (cd "$dir" && "$@")
}

# Procesa un dispositivo en los cuatro pasos. Devuelve 0 (ok), 4 (importado con colisiones
# omitidas) o el código del paso que falló; en ese caso deja PASO_FALLO con el número del paso.
procesar_dispositivo() {
  local dev="$1"
  local firmas="$WORK/firmas_${dev}.json"
  local csv="$MEDICIONES/${dev}_${FECHA}.csv"
  local salida="$SALIDA_DIR/nilm_${dev}_${FECHA}.json"
  local c=0
  PASO_FALLO=""

  paso "[$dev] 1/4 exportar firmas confirmadas"
  ejecutar "$PY" "$TELEMETRY_DIR/scripts/exportar_firmas_confirmadas.py" --dispositivo "$dev" --salida "$firmas"
  c=$?
  if [ "$c" -ne 0 ]; then PASO_FALLO=1; paso "[$dev] falló la exportación de firmas (código $c)"; return "$c"; fi

  paso "[$dev] 2/4 extraer lecturas de $FECHA"
  ejecutar "$PY" "$TELEMETRY_DIR/scripts/extraer_lecturas_nilm.py" \
    --dispositivo "$dev" --fecha "$FECHA" --salida-dir "$MEDICIONES"
  c=$?
  if [ "$c" -ne 0 ]; then PASO_FALLO=2; paso "[$dev] falló la extracción de lecturas (código $c)"; return "$c"; fi

  paso "[$dev] 3/4 desagregar en datamaq-ml"
  ejecutar_en "$ML_DIR" ./run.sh disaggregate "$ETIQUETA" \
    --device-id "$dev" --fecha "$FECHA" --archivo "$csv" \
    --firmas "$firmas" --salida-json "$salida"
  c=$?
  if [ "$c" -ne 0 ]; then PASO_FALLO=3; paso "[$dev] falló la desagregación en datamaq-ml (código $c)"; return "$c"; fi

  paso "[$dev] 4/4 importar intervalos a telemetry"
  ejecutar "$PY" "$TELEMETRY_DIR/scripts/importar_intervalos_nilm.py" --archivo "$salida"
  c=$?
  case "$c" in
    0) paso "[$dev] importación completa" ;;
    4) paso "[$dev] importado con colisiones de ventana omitidas (código 4): revisar los WARNING del log" ;;
    *) PASO_FALLO=4; paso "[$dev] falló la importación (código $c)"; return "$c" ;;
  esac
  return "$c"
}

# Filtra líneas que no son un uuid y avisa de cada una: un log mezclado en la lista no debe
# procesarse como si fuera un dispositivo.
filtrar_uuids() {
  local linea
  while IFS= read -r linea; do
    linea="${linea//[[:space:]]/}"
    [ -z "$linea" ] && continue
    if [[ "$linea" =~ $UUID_RE ]]; then
      echo "$linea"
    else
      paso "línea descartada de la lista (no es un uuid): $linea" >&2
    fi
  done
}

if [ "$DRY" != "1" ]; then
  mkdir -p "$MEDICIONES" "$SALIDA_DIR"
fi

# Armado de la lista de dispositivos.
ORIGEN_LISTA=""
DISPOSITIVOS=()
if [ -n "${NILM_DEVICE_ID:-}" ]; then
  ORIGEN_LISTA="NILM_DEVICE_ID"
  DISPOSITIVOS=("$NILM_DEVICE_ID")
elif [ -n "${NILM_DISPOSITIVOS:-}" ]; then
  ORIGEN_LISTA="NILM_DISPOSITIVOS"
  mapfile -t DISPOSITIVOS < <(printf '%s\n' "$NILM_DISPOSITIVOS" | tr ', ' '\n\n' | filtrar_uuids)
elif [ "$DRY" = "1" ]; then
  paso "[dry-run] sin NILM_DEVICE_ID ni NILM_DISPOSITIVOS: la lista saldría de: $PY $TELEMETRY_DIR/scripts/listar_dispositivos_nilm.py"
  paso "[dry-run] no se consulta la base en dry run; defina NILM_DISPOSITIVOS para ver los pasos de cada dispositivo"
  exit 0
else
  ORIGEN_LISTA="firmas CONFIRMADA"
  salida_listado="$("$PY" "$TELEMETRY_DIR/scripts/listar_dispositivos_nilm.py" 2>"$ERR_LISTADO")"
  c=$?
  if [ "$c" -ne 0 ]; then
    paso "falló el listado de dispositivos con firmas CONFIRMADA (código $c); detalle en $ERR_LISTADO"
    exit "$c"
  fi
  mapfile -t DISPOSITIVOS < <(printf '%s\n' "$salida_listado" | filtrar_uuids)
fi

if [ "${#DISPOSITIVOS[@]}" -eq 0 ]; then
  paso "no hay dispositivos para procesar: ninguna carga activa tiene firma CONFIRMADA."
  paso "Confirmar firmas con POST /api/v1/cargas/{carga_id}/firma/confirmar antes de correr el NILM."
  exit 2
fi

paso "dispositivos=${#DISPOSITIVOS[@]} origen=$ORIGEN_LISTA fecha=$FECHA trabajo=$WORK dry_run=$DRY"

RESUMEN=()
PEOR=0
PRIMER_FALLO=0
for dev in "${DISPOSITIVOS[@]}"; do
  procesar_dispositivo "$dev"
  c=$?
  case "$c" in
    0) RESUMEN+=("$dev resultado=ok") ;;
    4)
      RESUMEN+=("$dev resultado=importado_con_omisiones codigo=4")
      PEOR=4
      ;;
    *)
      RESUMEN+=("$dev resultado=fallo paso=$PASO_FALLO codigo=$c")
      if [ "$PRIMER_FALLO" -eq 0 ]; then PRIMER_FALLO=$c; fi
      ;;
  esac
done

paso "resumen por dispositivo (fecha $FECHA):"
for linea in "${RESUMEN[@]}"; do
  paso "  $linea"
done

if [ "$PRIMER_FALLO" -ne 0 ]; then
  paso "terminó con fallos; código de salida $PRIMER_FALLO (el del primer dispositivo que falló)"
  exit "$PRIMER_FALLO"
fi
if [ "$PEOR" -eq 4 ]; then
  paso "terminó con importaciones con colisiones omitidas (código 4)"
  exit 4
fi
if [ "$DRY" = "1" ]; then
  paso "dry run: ningún comando se ejecutó; los 'ok' del resumen son del plan, no de una corrida"
  exit 0
fi
paso "todos los dispositivos procesados sin omisiones"
exit 0
