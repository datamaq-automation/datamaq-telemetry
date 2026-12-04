#!/usr/bin/env bash
# scripts/deploy-local.sh — Deploy manual en la VPS por DevOps (#400, DEV-1).
# Uso: ./scripts/deploy-local.sh <tag> --entorno <staging|produccion> [--emergencia --incidente <id>] [--restaurar-dump] [--salida <path>]

set -euo pipefail
# El código que escribe git tiene que quedar legible por el usuario del servicio: con un umask 077 heredado del
# operador el servicio no arranca (#15). Lo sensible se protege archivo por archivo (install -m 600), no con umask.
umask 022

# 1. Guardia de usuario: nunca ejecutar como root (ISO/IEC 27001 A.8.32, principio de mínimo privilegio)
if [ "$(id -u)" -eq 0 ]; then
    echo "ERROR: deploy-local.sh no debe ejecutarse como root. Use el usuario operativo de deploy." >&2
    exit 1
fi

TAG=""
ENTORNO="produccion"
EMERGENCIA=false
RESTAURAR_DUMP=false
SALIDA_REPORTE=""
AUTORIZADO_POR=""
MOTIVO_EMERGENCIA=""
INCIDENTE=""

# Procesar argumentos
while [ $# -gt 0 ]; do
    case "$1" in
        --entorno)
            ENTORNO="${2:-}"
            shift 2
            ;;
        --emergencia)
            EMERGENCIA=true
            shift
            ;;
        --restaurar-dump)
            RESTAURAR_DUMP=true
            shift
            ;;
        --salida)
            SALIDA_REPORTE="${2:-}"
            shift 2
            ;;
        --autorizado-por)
            AUTORIZADO_POR="${2:-}"
            shift 2
            ;;
        --incidente)
            if [ -z "${2:-}" ] || [[ "${2:-}" == -* ]]; then
                echo "ERROR: --incidente requiere el identificador o archivo del incidente." >&2
                exit 1
            fi
            INCIDENTE="$2"
            shift 2
            ;;
        --motivo-emergencia)
            MOTIVO_EMERGENCIA="${2:-}"
            shift 2
            ;;
        -*)
            echo "ERROR: Opción desconocida: $1" >&2
            exit 1
            ;;
        *)
            if [ -z "$TAG" ]; then
                TAG="$1"
                shift
            else
                echo "ERROR: Argumento inesperado: $1" >&2
                exit 1
            fi
            ;;
    esac
done

if [ -z "$TAG" ]; then
    echo "Uso: $0 <tag> --entorno <staging|produccion> [--emergencia --incidente <id>] [--restaurar-dump] [--salida <path>]" >&2
    exit 1
fi

if [ "$ENTORNO" != "produccion" ] && [ "$ENTORNO" != "staging" ]; then
    echo "ERROR: --entorno debe ser 'produccion' o 'staging' (recibido: '$ENTORNO')." >&2
    exit 1
fi

if [ "$EMERGENCIA" = true ] && [ -z "$INCIDENTE" ]; then
    echo "ERROR: --emergencia exige --incidente <id o archivo de incidentes/>." >&2
    exit 1
fi

# 2. Configuración según entorno
if [ "$ENTORNO" = "produccion" ]; then
    DEFAULT_DIR="/var/www/datamaq-telemetry"
    DEFAULT_SERVICE="datamaq-telemetry.service"
    PORT=8885
    RAMA_BASE="main"
else
    DEFAULT_DIR="/var/www/datamaq-telemetry-dev"
    DEFAULT_SERVICE="datamaq-telemetry-dev.service"
    PORT=8886
    RAMA_BASE="develop"
fi

DEPLOY_DIR="${DEPLOY_REMOTE_DIR:-$DEFAULT_DIR}"
SERVICE_NAME="${DEPLOY_SERVICE_NAME:-$DEFAULT_SERVICE}"
BACKUP_DIR="${DEPLOY_BACKUP_DIR:-$DEPLOY_DIR/backups}"
HEALTH_URL="http://127.0.0.1:$PORT/health/ready"

cd "$DEPLOY_DIR"

INICIO_DEPLOY=$(date +%s)
FECHA_ISO=$(date -u +"%Y-%m-%dT%H:%M:%SZ")
# Los backups no son para otros. Un directorio nuevo nace 750; a uno que ya existe solo se le quita "otros", para no
# cambiar el acceso de grupo que haya configurado DevOps.
if [ -d "$BACKUP_DIR" ]; then
    chmod o-rwx "$BACKUP_DIR" || echo "ADVERTENCIA: no se pudo quitar el acceso de otros a $BACKUP_DIR." >&2
else
    mkdir -p "$(dirname "$BACKUP_DIR")"
    mkdir -m 750 "$BACKUP_DIR"
fi

echo "======================================================================"
echo "🚀 Despliegue Local Datamaq Telemetry — Entorno: $ENTORNO"
echo "Tag objetivo: $TAG | Servicio: $SERVICE_NAME | Puerto: $PORT"
echo "======================================================================"

# 3. Traer tags y verificar existencia
git fetch --tags origin 2>/dev/null || git fetch --tags 2>/dev/null || true

TAG_COMMIT=$(git rev-parse -q --verify "refs/tags/$TAG^{commit}" 2>/dev/null || echo "")
if [ -z "$TAG_COMMIT" ]; then
    echo "ERROR: El tag '$TAG' no existe en el repositorio." >&2
    exit 1
fi

# 4. Validar que el tag pertenezca a la rama base permitida
if git rev-parse --verify "origin/$RAMA_BASE" >/dev/null 2>&1; then
    OBJETIVO_RAMA="origin/$RAMA_BASE"
else
    OBJETIVO_RAMA="$RAMA_BASE"
fi

if ! git merge-base --is-ancestor "$TAG_COMMIT" "$OBJETIVO_RAMA" 2>/dev/null; then
    echo "ERROR: El tag '$TAG' ($TAG_COMMIT) no pertenece a la rama base autorizada '$RAMA_BASE'." >&2
    exit 1
fi

# El checkout -f del paso 7 descarta sin avisar los cambios locales y pisa los archivos sin seguimiento que choquen
# con el tag. Con cualquiera de los dos, se aborta antes de tocar nada (también en emergencia).
CAMBIOS=$(git status --porcelain --untracked-files=no)
CHOQUES=$(comm -12 <(git ls-files --others --exclude-standard | sort) <(git ls-tree -r --name-only "$TAG_COMMIT" | sort))
if [ -n "$CAMBIOS$CHOQUES" ]; then
    echo "ERROR: el árbol de $DEPLOY_DIR tiene cambios que el despliegue descartaría:" >&2
    printf '%s\n' "$CAMBIOS" "$CHOQUES" | sed '/^$/d' >&2
    exit 1
fi

# 5. Gate de CI (DEV-5) — salvo camino de emergencia (DEV-8)
# El CI (ci.yml) corre solo en pull_request: el commit que queda en develop o main no tiene run propio. Se exige
# el run verde del head del PR que lo generó, y que su árbol sea idéntico al del tag (se probó ese contenido).
# Todo lo que no se pueda comprobar aborta el despliegue.
REPO_GH="datamaq-automation/datamaq-telemetry"
GH_BIN="${DEPLOY_GH_BIN:-gh}"

# Tres intentos: un timeout aislado contra api.github.com no debe empujar a usar --emergencia.
consultar_gh() {
    local intento respuesta
    for intento in 1 2 3; do
        if respuesta=$("$GH_BIN" api "repos/$REPO_GH/$1" -q "$2" 2>/dev/null); then
            echo "$respuesta"
            return 0
        fi
        [ "$intento" -eq 3 ] || sleep 2
    done
    return 1
}

abortar_gate() {
    echo "ERROR: CI no verificado para el tag '$TAG' ($TAG_COMMIT): $1" >&2
    echo "Use --emergencia únicamente ante incidentes críticos con autorización del dueño." >&2
    exit 1
}

verificar_ci() {
    local head_pr arbol_head arbol_tag conclusion
    command -v "$GH_BIN" >/dev/null 2>&1 || abortar_gate "gh no está disponible."
    head_pr=$(consultar_gh "commits/$TAG_COMMIT/pulls" \
        "[.[] | select(.merge_commit_sha == \"$TAG_COMMIT\" and .merged_at != null)] | .[0].head.sha // \"\"") ||
        abortar_gate "falló la consulta del PR a GitHub."
    [ -n "$head_pr" ] || abortar_gate "el commit no es el resultado del merge de ningún PR."
    arbol_head=$(consultar_gh "git/commits/$head_pr" ".tree.sha") || abortar_gate "falló la consulta del árbol del PR."
    arbol_tag=$(git rev-parse "$TAG_COMMIT^{tree}")
    [ "$arbol_head" = "$arbol_tag" ] || abortar_gate "el árbol del head del PR ($head_pr) difiere del árbol del tag."
    conclusion=$(consultar_gh "actions/runs?head_sha=$head_pr&per_page=100" \
        '[.workflow_runs[] | select(.path == ".github/workflows/ci.yml" and .event == "pull_request")] | .[0].conclusion // ""') ||
        abortar_gate "falló la consulta de los runs de CI."
    [ "$conclusion" = "success" ] || abortar_gate "el último run de ci.yml del head $head_pr no es verde (estado: '$conclusion')."
    echo "✓ CI verificado: run verde de ci.yml en el head $head_pr, con árbol idéntico al del tag."
}

if [ "$EMERGENCIA" = false ]; then
    echo "==> Verificando estado de CI en GitHub para el commit $TAG_COMMIT..."
    verificar_ci
else
    echo "⚠️ MODO EMERGENCIA ACTIVO: Omitiendo gate de CI bajo responsabilidad del operador."
fi

# El token de GitHub solo sirve al gate: no tiene que llegar a pip, a las migraciones ni a la aplicación.
unset GH_TOKEN GITHUB_TOKEN

# Registrar estado anterior para rollback
PREVIOUS_COMMIT=$(git rev-parse HEAD)
PREVIOUS_TAG=$(git describe --tags --exact-match 2>/dev/null || echo "$PREVIOUS_COMMIT")
DEPS_ANTERIORES="$BACKUP_DIR/deps_freeze_pre_deploy.txt"
install -m 600 /dev/null "$DEPS_ANTERIORES"
./.venv/bin/pip freeze > "$DEPS_ANTERIORES" 2>/dev/null || true

# Configurar credenciales DB desde .env si existe
DB_NAME=""
MYCNF=""
if [ -f ".env" ]; then
    DB_NAME=$(grep -E '^DB_NAME=' .env | cut -d= -f2- | tr -d ' "\r' || echo "")
    DB_USER=$(grep -E '^DB_USER=' .env | cut -d= -f2- | tr -d ' "\r' || echo "")
    DB_PASS=$(grep -E '^DB_PASSWORD=' .env | cut -d= -f2- | tr -d ' "\r' || echo "")
    DB_HOST=$(grep -E '^DB_HOST=' .env | cut -d= -f2- | tr -d ' "\r' || echo "127.0.0.1")

    if [ -n "$DB_NAME" ] && [ -n "$DB_USER" ]; then
        MYCNF=$(mktemp "$DEPLOY_DIR/.my.cnf.XXXXXX")
        chmod 600 "$MYCNF"
        printf '[client]\nuser="%s"\npassword="%s"\nhost="%s"\n' "$DB_USER" "$DB_PASS" "$DB_HOST" > "$MYCNF"
    fi
fi

TIMESTAMP=$(date +%Y%m%d_%H%M%S)
BACKUP_FILE="$BACKUP_DIR/pre_deploy_${ENTORNO}_${TIMESTAMP}.sql.gz"
BACKUP_EPOCH="$INICIO_DEPLOY"
MIGRACION_EJECUTADA=false
SERVICIO_MODIFICADO=false

limpiar_mycnf() {
    if [ -n "$MYCNF" ] && [ -f "$MYCNF" ]; then
        rm -f "$MYCNF"
    fi
}

ejecutar_rollback() {
    local motivo="$1"
    echo "======================================================================" >&2
    echo "❌ ERROR EN DESPLIEGUE: $motivo" >&2
    echo "Iniciando rollback..." >&2
    echo "======================================================================" >&2

    # 1. Rollback de código
    git checkout -f --detach "$PREVIOUS_COMMIT" 2>/dev/null || true

    # 2. Rollback de dependencias
    if [ -x "./.venv/bin/pip-sync" ] && [ -f "requirements.lock" ]; then
        ./.venv/bin/pip-sync requirements.lock 2>/dev/null || true
    elif [ -f "$DEPS_ANTERIORES" ]; then
        ./.venv/bin/pip install -r "$DEPS_ANTERIORES" 2>/dev/null || true
    fi

    # 3. Rollback de base de datos (DEV-3/#402: nunca automático; solo si se solicitó --restaurar-dump)
    local tipo_rollback="codigo"
    local ventana_perdida_min=0
    if [ "$MIGRACION_EJECUTADA" = true ] && [ "$RESTAURAR_DUMP" = true ] && [ -f "$BACKUP_FILE" ] && [ -n "$MYCNF" ]; then
        tipo_rollback="dump"
        ventana_perdida_min=$(( ($(date +%s) - BACKUP_EPOCH) / 60 ))
        echo "==> Restaurando dump de base de datos (--restaurar-dump explícito; ventana afectada ~${ventana_perdida_min} min)..." >&2
        gunzip -c "$BACKUP_FILE" | mysql --defaults-file="$MYCNF" "$DB_NAME" 2>/dev/null || true
    fi

    # 4. Reinicio de servicio solo si fue detenido o reiniciado durante el deploy
    if [ "$SERVICIO_MODIFICADO" = true ]; then
        echo "==> Reiniciando servicio para recuperar versión anterior..." >&2
        sudo systemctl restart "$SERVICE_NAME" 2>/dev/null || true
    fi

    local duracion_rb=$(( $(date +%s) - INICIO_DEPLOY ))
    local destino_rb="${SALIDA_REPORTE:-$BACKUP_DIR/informe_deploy_${ENTORNO}_${TIMESTAMP}.json}"
    local motivo_escapado="${motivo//\"/\\\"}"
    cat <<EOF > "$destino_rb" 2>/dev/null || true
{
  "resultado": "rollback",
  "tipo_rollback": "$tipo_rollback",
  "ventana_datos_perdidos_minutos": $ventana_perdida_min,
  "motivo": "$motivo_escapado",
  "tag": "$TAG",
  "commit_anterior": "$PREVIOUS_COMMIT",
  "entorno": "$ENTORNO",
  "servicio": "$SERVICE_NAME",
  "fecha": "$FECHA_ISO",
  "duracion_segundos": $duracion_rb,
  "emergencia": $EMERGENCIA,
  "incidente": "${INCIDENTE//\"/\\\"}"
}
EOF

    limpiar_mycnf
    exit 1
}

# 6. Backup de base de datos
if [ -n "$MYCNF" ] && [ -n "$DB_NAME" ] && command -v mysqldump >/dev/null 2>&1; then
    echo "==> Generando backup preventivo de base de datos..."
    # El dump nace 600: la redirección conserva el modo de un archivo que ya existe.
    install -m 600 /dev/null "$BACKUP_FILE"
    # --no-tablespaces: el usuario de la aplicación no tiene PROCESS y no hace falta volcar tablespaces.
    if ! mysqldump --defaults-file="$MYCNF" --single-transaction --quick --no-tablespaces "$DB_NAME" | gzip > "$BACKUP_FILE"; then
        ejecutar_rollback "Fallo al generar el backup de base de datos."
    fi
    BACKUP_EPOCH=$(date +%s)
fi

# 7. Cambiar código al tag
echo "==> Pasando código al tag $TAG ($TAG_COMMIT)..."
if ! git checkout -f --detach "$TAG"; then
    ejecutar_rollback "Fallo al realizar checkout del tag $TAG."
fi

# 8. Sincronizar dependencias (DEV-4)
echo "==> Sincronizando dependencias del entorno virtual..."
if [ -x "./.venv/bin/pip-sync" ] && [ -f "requirements.lock" ]; then
    ./.venv/bin/pip-sync requirements.lock || ejecutar_rollback "Fallo al sincronizar dependencias con pip-sync."
else
    ./.venv/bin/pip install -r requirements.lock || ejecutar_rollback "Fallo al instalar dependencias con pip."
fi

# 9. Verificación de importación pre-reinicio (DEV-4)
echo "==> Verificando importación de la aplicación (pre-reinicio)..."
if ! ./.venv/bin/python -c "import src.main"; then
    ejecutar_rollback "La verificación de importación falló ('import src.main' devolvió error); el servicio no se reinició."
fi

# 10. Evaluar y aplicar migraciones
PENDING_COUNT=0
REQUIRES_DDL=false
if [ -f "scripts/check_pending_migrations.py" ]; then
    MIG_INFO=$(./.venv/bin/python scripts/check_pending_migrations.py 2>/dev/null || echo "")
    if [ -n "$MIG_INFO" ]; then
        PENDING_COUNT=$(python3 -c "import json, sys; print(json.loads(sys.argv[1]).get('pending_count', 0))" "$MIG_INFO" 2>/dev/null || echo 0)
        REQUIRES_DDL=$(python3 -c "import json, sys; print(str(json.loads(sys.argv[1]).get('requires_exclusive_ddl', False)).lower())" "$MIG_INFO" 2>/dev/null || echo "false")
    fi
fi

if [ "$PENDING_COUNT" -gt 0 ]; then
    echo "==> Aplicando $PENDING_COUNT migración(es) Alembic..."
    MIGRACION_EJECUTADA=true
    if [ "$REQUIRES_DDL" = "true" ]; then
        echo "--> Deteniendo servicio para migración con exclusividad DDL..."
        SERVICIO_MODIFICADO=true
        sudo systemctl stop "$SERVICE_NAME" || true
        ./.venv/bin/alembic upgrade head || ejecutar_rollback "La migración Alembic DDL falló."
        sudo systemctl start "$SERVICE_NAME"
    else
        ./.venv/bin/alembic upgrade head || ejecutar_rollback "La migración Alembic en caliente falló."
        echo "==> Reiniciando servicio tras migración en caliente..."
        SERVICIO_MODIFICADO=true
        sudo systemctl restart "$SERVICE_NAME"
    fi
else
    echo "==> Sin migraciones pendientes. Reiniciando servicio de manera atómica..."
    SERVICIO_MODIFICADO=true
    sudo systemctl restart "$SERVICE_NAME"
fi

# 11. Certificación post-deploy (DEV-2)
echo "==> Ejecutando certificación post-deploy de solo lectura..."
CERTIFICACION_OK=true
if [ -f "scripts/certificar_deploy.py" ]; then
    CERT_SALIDA="$BACKUP_DIR/certificacion_${ENTORNO}_${TIMESTAMP}.json"
    # /health/build y /health/ready solo informan commit a quien envía el token de observabilidad.
    if [ -z "${OBSERVABILITY_TOKEN:-}" ] && [ -f ".env" ]; then
        OBSERVABILITY_TOKEN=$(grep -E '^OBSERVABILITY_TOKEN=' .env | cut -d= -f2- | tr -d ' "\r' || echo "")
        export OBSERVABILITY_TOKEN
    fi
    if ! ./.venv/bin/python scripts/certificar_deploy.py --entorno "$ENTORNO" --commit "$TAG_COMMIT" --puerto "$PORT" --servicio "$SERVICE_NAME" --rapido --salida "$CERT_SALIDA"; then
        CERTIFICACION_OK=false
        ejecutar_rollback "La certificación post-deploy falló (/health o consistencia no validada)."
    fi
    echo "✓ Certificación exitosa: servicio sano y verificado en 127.0.0.1:$PORT."
fi

# 12. Actualizar build_info.json
printf '{"commit": "%s", "rama": "%s", "tag": "%s"}\n' "${TAG_COMMIT:0:7}" "$RAMA_BASE" "$TAG" > "$DEPLOY_DIR/build_info.json" 2>/dev/null || true
chmod 644 "$DEPLOY_DIR/build_info.json" 2>/dev/null || true

DURACION=$(( $(date +%s) - INICIO_DEPLOY ))

# 13. Informe JSON persistente
AUTORIZADO_POR_JSON="${AUTORIZADO_POR//\"/\\\"}"
MOTIVO_EMERGENCIA_JSON="${MOTIVO_EMERGENCIA//\"/\\\"}"
INCIDENTE_JSON="${INCIDENTE//\"/\\\"}"
REPORTE_JSON=$(cat <<EOF
{
  "resultado": "ok",
  "tag": "$TAG",
  "commit": "$TAG_COMMIT",
  "entorno": "$ENTORNO",
  "servicio": "$SERVICE_NAME",
  "fecha": "$FECHA_ISO",
  "duracion_segundos": $DURACION,
  "emergencia": $EMERGENCIA,
  "autorizado_por": "$AUTORIZADO_POR_JSON",
  "motivo_emergencia": "$MOTIVO_EMERGENCIA_JSON",
  "incidente": "$INCIDENTE_JSON",
  "migraciones_aplicadas": $PENDING_COUNT,
  "certificacion_ok": $CERTIFICACION_OK
}
EOF
)

DESTINO_REPORTE="${SALIDA_REPORTE:-$BACKUP_DIR/informe_deploy_${ENTORNO}_${TIMESTAMP}.json}"
echo "$REPORTE_JSON" > "$DESTINO_REPORTE" 2>/dev/null || true

limpiar_mycnf

echo "======================================================================"
echo "✅ Despliegue de $TAG en $ENTORNO completado exitosamente en ${DURACION}s."
echo "Informe persistido en: $DESTINO_REPORTE"
echo "======================================================================"
exit 0
