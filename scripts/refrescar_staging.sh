#!/usr/bin/env bash
# scripts/refrescar_staging.sh — Refresco de staging con copia anonimizada de producción (#407, Opción A).
# Uso:
#   ./scripts/refrescar_staging.sh --db-staging <db> [--db-prod <db>] [--dump <ruta.sql.gz>]
#                                  [--backup-dir <dir>] [--salida <informe.json>] [--salt <hex>]

set -euo pipefail

if [ "${EUID:-$(id -u)}" -eq 0 ]; then
    echo "ERROR: No ejecutar como root." >&2
    exit 1
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
cd "$REPO_DIR"

SQL_ANON="${STAGING_SQL_ANON:-$REPO_DIR/scripts/sql/anonimizar_staging.sql}"
SQL_ANON_ASISTENCIA="$REPO_DIR/scripts/sql/anonimizar_staging_asistencia.sql"
SQL_ANON_ASISTENCIA_MENSAJES="$REPO_DIR/scripts/sql/anonimizar_staging_asistencia_mensajes.sql"
SQL_VERIF="${STAGING_SQL_VERIF:-$REPO_DIR/scripts/sql/verificar_anonimizacion_staging.sql}"

DUMP_FILE=""
STAGING_DB="${STAGING_DB_NAME:-}"
PROD_DB="${PROD_DB_NAME:-}"
BACKUP_DIR="${BACKUP_DIR:-$REPO_DIR/backups}"
SALIDA_INFORME=""
ANON_SALT="${STAGING_ANON_SALT:-}"

while [ $# -gt 0 ]; do
    case "$1" in
        --dump) DUMP_FILE="$2"; shift 2 ;;
        --db-staging) STAGING_DB="$2"; shift 2 ;;
        --db-prod) PROD_DB="$2"; shift 2 ;;
        --backup-dir) BACKUP_DIR="$2"; shift 2 ;;
        --salida) SALIDA_INFORME="$2"; shift 2 ;;
        --salt) ANON_SALT="$2"; shift 2 ;;
        -h|--help)
            sed -n '2,5p' "$0"
            exit 0
            ;;
        *)
            echo "ERROR: Argumento desconocido: $1" >&2
            exit 1
            ;;
    esac
done

[ -n "$STAGING_DB" ] || { echo "ERROR: Debe indicar --db-staging o STAGING_DB_NAME." >&2; exit 1; }
[ -f "$SQL_ANON" ] || { echo "ERROR: No existe $SQL_ANON" >&2; exit 1; }
[ -f "$SQL_VERIF" ] || { echo "ERROR: No existe $SQL_VERIF" >&2; exit 1; }

if [[ ! "$STAGING_DB" =~ ^[A-Za-z0-9_]+$ ]]; then
    echo "ERROR: Nombre de base staging inválido: $STAGING_DB" >&2
    exit 1
fi

mkdir -p "$BACKUP_DIR"
INICIO_EPOCH=$(date +%s)
TIMESTAMP=$(date +%Y%m%d_%H%M%S)
SALIDA_INFORME="${SALIDA_INFORME:-$BACKUP_DIR/informe_refresco_staging_${TIMESTAMP}.json}"
TEMP_DB="staging_tmp_${TIMESTAMP}_$$"
REUTILIZO_DUMP=false
TAMANO_RESTAURADO=0
VERIFICACION_OK=false
RESULTADO="error"
MOTIVO=""
MYCNF=""
TMP_ANON_DUMP=""

# Prefijo de baja prioridad I/O y CPU para no competir con producción (#407).
con_baja_prioridad() {
    local prefix=()
    if command -v ionice >/dev/null 2>&1; then
        prefix+=(ionice -c 3)
    fi
    if command -v nice >/dev/null 2>&1; then
        prefix+=(nice -n 19)
    fi
    "${prefix[@]}" "$@"
}

escapar_cnf() {
    local v=${1//\\/\\\\}
    printf '"%s"' "${v//\"/\\\"}"
}

configurar_mycnf() {
    local user="${DB_USER:-}" pass="${DB_PASSWORD:-}" host="${DB_HOST:-127.0.0.1}"
    if [ -z "$user" ] && [ -f ".env" ]; then
        user=$(grep -E '^DB_USER=' .env | tail -n 1 | cut -d= -f2- | tr -d '"\r' || true)
        pass=$(grep -E '^DB_PASSWORD=' .env | tail -n 1 | cut -d= -f2- | tr -d '"\r' || true)
        host=$(grep -E '^DB_HOST=' .env | tail -n 1 | cut -d= -f2- | tr -d '"\r' || true)
    fi
    if [ -n "$user" ]; then
        MYCNF=$(mktemp "$BACKUP_DIR/.my.cnf.staging.XXXXXX")
        chmod 600 "$MYCNF"
        printf '[client]\nuser=%s\npassword=%s\nhost=%s\n' \
            "$(escapar_cnf "$user")" "$(escapar_cnf "$pass")" "$(escapar_cnf "${host:-127.0.0.1}")" >"$MYCNF"
    fi
}

mysql_cmd() {
    if [ -n "$MYCNF" ]; then
        con_baja_prioridad mysql --defaults-file="$MYCNF" "$@"
    else
        con_baja_prioridad mysql "$@"
    fi
}

mysqldump_cmd() {
    if [ -n "$MYCNF" ]; then
        con_baja_prioridad mysqldump --defaults-file="$MYCNF" "$@"
    else
        con_baja_prioridad mysqldump "$@"
    fi
}

emitir_evidencia() {
    local fin duracion
    fin=$(date +%s)
    duracion=$((fin - INICIO_EPOCH))
    mkdir -p "$(dirname "$SALIDA_INFORME")"
    INF_RESULTADO="$RESULTADO" \
    INF_DURACION="$duracion" \
    INF_TAMANO="$TAMANO_RESTAURADO" \
    INF_DUMP="$DUMP_FILE" \
    INF_REUTILIZO="$REUTILIZO_DUMP" \
    INF_VERIF="$VERIFICACION_OK" \
    INF_DB="$STAGING_DB" \
    INF_MOTIVO="$MOTIVO" \
    INF_SALIDA="$SALIDA_INFORME" \
    python3 - <<'PY'
import json, os
from datetime import datetime, timezone
data = {
    "timestamp": datetime.now(timezone.utc).isoformat(),
    "resultado": os.environ["INF_RESULTADO"],
    "duracion_s": int(os.environ["INF_DURACION"]),
    "tamano_restaurado_bytes": int(os.environ["INF_TAMANO"]),
    "dump_usado": os.environ["INF_DUMP"],
    "reutilizo_dump_24h": os.environ["INF_REUTILIZO"] == "true",
    "verificacion_anonimizacion_ok": os.environ["INF_VERIF"] == "true",
    "pdfs_copiados": False,
    "db_staging": os.environ["INF_DB"],
    "motivo": os.environ["INF_MOTIVO"] or None,
}
with open(os.environ["INF_SALIDA"], "w", encoding="utf-8") as f:
    json.dump(data, f, ensure_ascii=False, indent=2)
PY
}

limpiar() {
    local rc=$?
    set +e
    if [ -n "${TEMP_DB:-}" ]; then
        mysql_cmd -e "DROP DATABASE IF EXISTS \`$TEMP_DB\`;" >/dev/null 2>&1 || true
    fi
    [ -n "${TMP_ANON_DUMP:-}" ] && rm -f "$TMP_ANON_DUMP"
    [ -n "${MYCNF:-}" ] && rm -f "$MYCNF"
    if [ "$rc" -ne 0 ] && [ "$RESULTADO" != "ok" ]; then
        [ -n "$MOTIVO" ] || MOTIVO="Refresco abortado con código $rc."
        emitir_evidencia || true
    fi
}
trap limpiar EXIT

configurar_mycnf

# 1. Localizar último dump verificado (<24h) o generar uno nuevo con baja prioridad I/O.
if [ -n "$DUMP_FILE" ]; then
    [ -f "$DUMP_FILE" ] || { MOTIVO="No existe el dump especificado: $DUMP_FILE"; echo "ERROR: $MOTIVO" >&2; exit 1; }
    REUTILIZO_DUMP=true
else
    DUMP_RECIENTE=$(find "$BACKUP_DIR" -maxdepth 1 -type f -name '*.sql.gz' -mtime -1 -printf '%T@ %p\n' 2>/dev/null | sort -nr | head -n 1 | cut -d' ' -f2- || true)
    if [ -n "$DUMP_RECIENTE" ]; then
        DUMP_FILE="$DUMP_RECIENTE"
        REUTILIZO_DUMP=true
        echo "==> Reutilizando dump verificado (<24h): $DUMP_FILE"
    else
        [ -n "$PROD_DB" ] || { MOTIVO="No hay dump <24h en $BACKUP_DIR y no se indicó --db-prod."; echo "ERROR: $MOTIVO" >&2; exit 1; }
        DUMP_FILE="$BACKUP_DIR/prod_refresco_${TIMESTAMP}.sql.gz"
        echo "==> Generando dump de producción ($PROD_DB) con baja prioridad I/O..."
        mysqldump_cmd --single-transaction --routines --triggers "$PROD_DB" \
            | con_baja_prioridad gzip -c >"$DUMP_FILE"
    fi
fi

echo "==> Verificando integridad de $DUMP_FILE..."
if ! gzip -t "$DUMP_FILE"; then
    MOTIVO="El dump $DUMP_FILE está corrupto (falló gzip -t)."
    echo "ERROR: $MOTIVO" >&2
    exit 1
fi
TAMANO_RESTAURADO=$(wc -c <"$DUMP_FILE" | tr -d ' ')

# Salt efímero por corrida si no se proveyó uno explícito (no se persiste en disco ni en BD).
if [ -z "$ANON_SALT" ]; then
    if command -v openssl >/dev/null 2>&1; then
        ANON_SALT=$(openssl rand -hex 32)
    else
        ANON_SALT=$(head -c 32 /dev/urandom | od -An -tx1 | tr -d ' \n')
    fi
fi
if [[ ! "$ANON_SALT" =~ ^[A-Za-z0-9_.-]+$ ]]; then
    MOTIVO="Formato de salt inválido."
    echo "ERROR: $MOTIVO" >&2
    exit 1
fi

# 2. Restaurar en base temporal.
echo "==> Restaurando dump en base temporal $TEMP_DB..."
mysql_cmd -e "CREATE DATABASE \`$TEMP_DB\` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;"
con_baja_prioridad gunzip -c "$DUMP_FILE" | mysql_cmd "$TEMP_DB"

# 3. Aplicar anonimización determinista y no reversible en base temporal.
echo "==> Aplicando SQL de anonimización en $TEMP_DB..."
{
    printf "SET @anon_salt = '%s';\n" "$ANON_SALT"
    cat "$SQL_ANON"
} | mysql_cmd "$TEMP_DB"
# Los dumps anteriores a la migración de asistencia (#321) no tienen la tabla.
TIENE_ASISTENCIA=$(mysql_cmd -N "$TEMP_DB" -e "SHOW TABLES LIKE 'asistencia_casos';")
if [ "$TIENE_ASISTENCIA" = "asistencia_casos" ]; then
    mysql_cmd --default-character-set=utf8mb4 "$TEMP_DB" <"$SQL_ANON_ASISTENCIA"
fi
TIENE_MENSAJES=$(mysql_cmd -N "$TEMP_DB" -e "SHOW TABLES LIKE 'asistencia_mensajes';")
if [ "$TIENE_MENSAJES" = "asistencia_mensajes" ]; then
    mysql_cmd --default-character-set=utf8mb4 "$TEMP_DB" <"$SQL_ANON_ASISTENCIA_MENSAJES"
fi

# 4. Verificación automática post-anonimización antes de tocar staging.
echo "==> Verificando ausencia de datos sensibles en $TEMP_DB..."
VIOLACIONES=$(mysql_cmd -N -B "$TEMP_DB" <"$SQL_VERIF" | tail -n 1 | tr -d '[:space:]')
if ! [[ "$VIOLACIONES" =~ ^[0-9]+$ ]] || [ "$VIOLACIONES" -gt 0 ]; then
    MOTIVO="Verificación post-anonimización fallida en $TEMP_DB (violaciones=$VIOLACIONES). Staging intacto."
    echo "ERROR: $MOTIVO" >&2
    exit 1
fi
VERIFICACION_OK=true

# 5. Reemplazar base de staging desde base temporal anonimizada (sin copiar PDFs).
echo "==> Reemplazando base de staging $STAGING_DB..."
TMP_ANON_DUMP=$(mktemp "$BACKUP_DIR/.staging_anon_${TIMESTAMP}_XXXXXX.sql")
chmod 600 "$TMP_ANON_DUMP"
mysqldump_cmd --single-transaction --routines --triggers "$TEMP_DB" >"$TMP_ANON_DUMP"
mysql_cmd -e "DROP DATABASE IF EXISTS \`$STAGING_DB\`; CREATE DATABASE \`$STAGING_DB\` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;"
mysql_cmd "$STAGING_DB" <"$TMP_ANON_DUMP"

# 6. Verificación final sobre staging.
VIOLACIONES_STAGING=$(mysql_cmd -N -B "$STAGING_DB" <"$SQL_VERIF" | tail -n 1 | tr -d '[:space:]')
if ! [[ "$VIOLACIONES_STAGING" =~ ^[0-9]+$ ]] || [ "$VIOLACIONES_STAGING" -gt 0 ]; then
    VERIFICACION_OK=false
    MOTIVO="Verificación final en $STAGING_DB fallida (violaciones=$VIOLACIONES_STAGING)."
    echo "ERROR: $MOTIVO" >&2
    exit 1
fi

RESULTADO="ok"
emitir_evidencia
echo "✅ Staging $STAGING_DB refrescado y anonimizado correctamente. Evidencia: $SALIDA_INFORME"
