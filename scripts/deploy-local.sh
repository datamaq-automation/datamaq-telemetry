#!/usr/bin/env bash
# scripts/deploy-local.sh — Deploy manual en la VPS por DevOps (#400, DEV-1).
# Uso: ./scripts/deploy-local.sh <tag> --entorno <staging|produccion> --confirmado-por <quién> [--emergencia --incidente <id>] [--restaurar-dump] [--salida <path>]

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
CONFIRMADO_POR=""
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
        --confirmado-por | --autorizado-por) # --autorizado-por: alias anterior
            CONFIRMADO_POR="${2:-}"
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
    echo "Uso: $0 <tag> --entorno <staging|produccion> --confirmado-por <quién> [--emergencia --incidente <id>] [--restaurar-dump] [--salida <path>]" >&2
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

if [ -z "$CONFIRMADO_POR" ] || [[ "$CONFIRMADO_POR" == -* ]]; then
    echo "ERROR: falta --confirmado-por <quién confirmó el despliegue>." >&2
    exit 1
fi

# 2. Configuración según entorno
if [ "$ENTORNO" = "produccion" ]; then
    DEFAULT_DIR="/var/www/datamaq-telemetry"
    DEFAULT_SERVICE="datamaq-telemetry.service"
    PORT=8885
    RAMA_BASE="main"
    DEFAULT_PUBLIC_URL="https://api.datamaq.com.ar/health/ready"
else
    DEFAULT_DIR="/var/www/datamaq-telemetry-dev"
    DEFAULT_SERVICE="datamaq-telemetry-dev.service"
    PORT=8886
    RAMA_BASE="develop"
    DEFAULT_PUBLIC_URL="https://api-dev.datamaq.com.ar/health/ready"
fi
PORT="${DEPLOY_PORT:-$PORT}"

DEPLOY_DIR="${DEPLOY_REMOTE_DIR:-$DEFAULT_DIR}"
SERVICE_NAME="${DEPLOY_SERVICE_NAME:-$DEFAULT_SERVICE}"
BACKUP_DIR="${DEPLOY_BACKUP_DIR:-$DEPLOY_DIR/backups}"
HEALTH_URL="http://127.0.0.1:$PORT/health/ready"
# Prueba de humo por Cloudflare. Definida y vacía, no se corre.
PUBLIC_HEALTH_URL="${DEPLOY_PUBLIC_HEALTH_URL-$DEFAULT_PUBLIC_URL}"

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

CI_VERDE=false
if [ "$EMERGENCIA" = false ]; then
    echo "==> Verificando estado de CI en GitHub para el commit $TAG_COMMIT..."
    verificar_ci
    CI_VERDE=true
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
# Lee el valor como lo lee la aplicación (python-dotenv), sin recortar caracteres: comillas externas y sus escapes,
# o, sin comillas, todo salvo los bordes en blanco y un comentario ` #...`. $1: clave.
leer_env() {
    local valor dobles simples
    dobles='^"(([^"\\]|\\.)*)"'
    simples="^'(([^'\\\\]|\\\\.)*)'"
    valor=$(grep -E "^$1=" .env | tail -n 1 | cut -d= -f2-) || true
    valor=${valor%$'\r'}
    valor=${valor#"${valor%%[![:space:]]*}"}
    if [[ $valor =~ $dobles ]]; then
        printf '%s' "${BASH_REMATCH[1]}" | sed -E 's/\\([\\"])/\1/g'
    elif [[ $valor =~ $simples ]]; then
        printf '%s' "${BASH_REMATCH[1]}" | sed -E "s/\\\\([\\\\'])/\\1/g"
    else
        printf '%s' "$valor" | sed -E 's/[[:space:]]+#.*$//; s/[[:space:]]+$//'
    fi
}

# Valor entre comillas para un archivo de opciones de MySQL (igual que deploy-server.sh).
escapar_cnf() {
    local v=${1//\\/\\\\}
    printf '"%s"' "${v//\"/\\\"}"
}

DB_NAME=""
MYCNF=""
if [ -f ".env" ]; then
    DB_NAME=$(leer_env DB_NAME)
    DB_USER=$(leer_env DB_USER)
    DB_PASS=$(leer_env DB_PASSWORD)
    DB_HOST=$(leer_env DB_HOST)

    if [ -n "$DB_NAME" ] && [ -n "$DB_USER" ]; then
        MYCNF=$(mktemp "$DEPLOY_DIR/.my.cnf.XXXXXX")
        chmod 600 "$MYCNF"
        printf '[client]\nuser=%s\npassword=%s\nhost=%s\n' \
            "$(escapar_cnf "$DB_USER")" "$(escapar_cnf "$DB_PASS")" "$(escapar_cnf "${DB_HOST:-127.0.0.1}")" >"$MYCNF"
    fi
fi

TIMESTAMP=$(date +%Y%m%d_%H%M%S)
BACKUP_FILE="$BACKUP_DIR/pre_deploy_${ENTORNO}_${TIMESTAMP}.sql.gz"
BACKUP_EPOCH="$INICIO_DEPLOY"
MIGRACION_EJECUTADA=false
SERVICIO_MODIFICADO=false
BACKUP_TAMANO=0
MIG_PENDIENTES=""
MIG_APLICADAS_TODAS=false
ALEMBIC_ESTADO=""
CERT_SALIDA=""
SMOKE_PUBLICO=""
METODO_DEPS=""
SOBRANTES=""
SOBRANTES_CONOCIDOS=false
RESTAURACION_BASE="" # ok | fallida; vacío si no se intentó.
ROLLBACK_ERRORES="" # Un paso fallido de la vuelta atrás por línea.
ROLLBACK_CODIGO_OK=true
BUILD_INFO="$DEPLOY_DIR/build_info.json"
BUILD_INFO_ANTERIOR="$BACKUP_DIR/build_info_pre_deploy.json"
BUILD_INFO_MODIFICADO=false
DESTINO_REPORTE="${SALIDA_REPORTE:-$BACKUP_DIR/informe_deploy_${ENTORNO}_${TIMESTAMP}.json}"

# Estado de las migraciones según la base. Falla si no se puede saber: no equivale a "nada pendiente".
consultar_migraciones() {
    ./.venv/bin/python scripts/check_pending_migrations.py 2>/dev/null
}

# Informe persistente CON-2 (specs/schemas/deploy_informe.schema.json). El generador va dentro del script porque en un
# rollback el árbol vuelve a un commit que puede no traerlo. $1: ok|rollback; $2: tipo de rollback; $3: motivo.
emitir_informe() {
    INF_RESULTADO="$1" INF_ROLLBACK_TIPO="${2:-}" INF_ROLLBACK_MOTIVO="${3:-}" \
        INF_ENTORNO="$ENTORNO" INF_TAG="$TAG" INF_COMMIT="$TAG_COMMIT" INF_COMMIT_ANTERIOR="$PREVIOUS_COMMIT" \
        INF_SERVICIO="$SERVICE_NAME" INF_EMERGENCIA="$EMERGENCIA" INF_CI_VERDE="$CI_VERDE" \
        INF_BACKUP="$BACKUP_FILE" INF_BACKUP_TAMANO="$BACKUP_TAMANO" \
        INF_MIG_PENDIENTES="$MIG_PENDIENTES" INF_MIG_TODAS="$MIG_APLICADAS_TODAS" INF_ALEMBIC="$ALEMBIC_ESTADO" \
        INF_CERT="$CERT_SALIDA" INF_CONFIRMADO_POR="$CONFIRMADO_POR" INF_INCIDENTE="$INCIDENTE" \
        INF_SMOKE="$SMOKE_PUBLICO" INF_RESTAURACION="$RESTAURACION_BASE" INF_METODO_DEPS="$METODO_DEPS" INF_SOBRANTES="$SOBRANTES" \
        INF_SOBRANTES_CONOCIDOS="$SOBRANTES_CONOCIDOS" INF_ERRORES="$ROLLBACK_ERRORES" INF_MOTIVO_EMERGENCIA="$MOTIVO_EMERGENCIA" INF_INICIO="$INICIO_DEPLOY" INF_VENTANA="${4:-0}" \
        python3 - "$DESTINO_REPORTE" <<'PY' || echo "ADVERTENCIA: no se pudo escribir el informe $DESTINO_REPORTE." >&2
import datetime
import json
import os
import sys
import time

e = os.environ


def leer(texto):
    try:
        return json.loads(texto)
    except ValueError:
        return {}


def revisiones(estado):
    return [r["revision"] for r in estado.get("pending_revisions", [])]


antes, despues = leer(e["INF_MIG_PENDIENTES"]), leer(e["INF_ALEMBIC"])
pendientes = list(reversed(revisiones(antes)))  # Alembic las lista de la más nueva a la más vieja.
if e["INF_MIG_TODAS"] == "true":
    aplicadas = pendientes
elif despues:
    aplicadas = [r for r in pendientes if r not in revisiones(despues)]
else:
    aplicadas = []
try:
    with open(e["INF_CERT"], encoding="utf-8") as f:
        comprobaciones = json.load(f).get("comprobaciones", {})
except (OSError, ValueError):
    comprobaciones = {}
es_rollback = e["INF_RESULTADO"] == "rollback"
emergencia = e["INF_EMERGENCIA"] == "true"
informe = {
    "repo": "datamaq-telemetry",
    "entorno": e["INF_ENTORNO"],
    "tag": e["INF_TAG"],
    "commit": e["INF_COMMIT"],
    "modo": "emergencia" if emergencia else "normal",
    "ci_verde": e["INF_CI_VERDE"] == "true",
    "backup": {"ruta": os.path.abspath(e["INF_BACKUP"]), "tamano_bytes": int(e["INF_BACKUP_TAMANO"]), "integro": True},
    "migraciones_aplicadas": aplicadas,
    "alembic_current": despues.get("current_revision") or "desconocida",
    "alembic_head": ",".join(despues.get("head_revisions", [])) or "desconocida",
    "health_ready": bool(comprobaciones.get("health_ready", {}).get("ok")),
    "health_build_commit": comprobaciones.get("health_build", {}).get("commit"),
    "mqtt_conectado": comprobaciones.get("mqtt", {}).get("conectado"),
    "lag_s": comprobaciones.get("telemetria", {}).get("lag_s"),
    "rollback": {
        "ejecutado": es_rollback,
        "tipo": e["INF_ROLLBACK_TIPO"] or None,
        "motivo": e["INF_ROLLBACK_MOTIVO"] or None,
    },
    "duracion_s": max(0, int(time.time()) - int(e["INF_INICIO"])),
    "confirmado_por": e["INF_CONFIRMADO_POR"],
    "timestamp_utc": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    # Campos propios, fuera del contrato.
    "resultado": e["INF_RESULTADO"],
    "restauracion_base": e["INF_RESTAURACION"] or None,
    "smoke_publico": e["INF_SMOKE"] or None,
    "sincronizacion_dependencias": e["INF_METODO_DEPS"] or None,
    # null: no se pudo comparar (no equivale a "no sobra nada").
    "paquetes_fuera_del_lock": e["INF_SOBRANTES"].split() if e["INF_SOBRANTES_CONOCIDOS"] == "true" else None,
    "rollback_errores": e["INF_ERRORES"].splitlines(),
    "servicio": e["INF_SERVICIO"],
    "commit_anterior": e["INF_COMMIT_ANTERIOR"],
    "emergencia": emergencia,
    "incidente": e["INF_INCIDENTE"],
    "motivo_emergencia": e["INF_MOTIVO_EMERGENCIA"],
}
if es_rollback:
    informe["tipo_rollback"] = {"ambos": "dump", "base": "dump", "codigo": "codigo"}.get(e["INF_ROLLBACK_TIPO"])
    informe["ventana_datos_perdidos_minutos"] = int(e["INF_VENTANA"])
with open(sys.argv[1], "w", encoding="utf-8") as f:
    json.dump(informe, f, indent=2, ensure_ascii=False)
    f.write("\n")
PY
}

# Paquetes instalados que requirements.lock no pide. pip install no desinstala: se informan, no se borran.
paquetes_fuera_del_lock() {
    local instalados
    instalados=$(./.venv/bin/pip freeze 2>/dev/null) || return 1
    INSTALADOS="$instalados" python3 - requirements.lock <<'PY'
import os
import re
import sys


def nombres(texto):
    encontrados = re.findall(r"^([A-Za-z0-9][A-Za-z0-9._-]*)[ \t]*(?:\[[^\]]*\])?[ \t]*(?:==|@)", texto, re.M)
    return {re.sub(r"[-_.]+", "-", n).lower() for n in encontrados}


with open(sys.argv[1], encoding="utf-8") as f:
    pedidos = nombres(f.read())
print(" ".join(sorted(nombres(os.environ["INSTALADOS"]) - pedidos - {"pip", "setuptools", "wheel"})))
PY
}

limpiar_mycnf() {
    if [ -n "$MYCNF" ] && [ -f "$MYCNF" ]; then
        rm -f "$MYCNF"
    fi
}

# Anota un paso fallido de la vuelta atrás; los pasos siguientes se intentan igual.
registrar_error_rollback() {
    ROLLBACK_ERRORES+="$1"$'\n'
    echo "❌ $1" >&2
}

# Escritura atómica y legible por el usuario del servicio (mktemp crea con 600). $1: contenido JSON.
escribir_build_info() {
    local tmp
    tmp=$(mktemp "$DEPLOY_DIR/.build_info.json.XXXXXX") || return 1
    if printf '%s\n' "$1" >"$tmp" && chmod 644 "$tmp" && mv -f "$tmp" "$BUILD_INFO"; then
        return 0
    fi
    rm -f "$tmp"
    return 1
}

restaurar_build_info() {
    if [ -f "$BUILD_INFO_ANTERIOR" ]; then
        escribir_build_info "$(cat "$BUILD_INFO_ANTERIOR")"
    else
        escribir_build_info "$(printf '{"commit": "%s", "rama": "%s"}' "${PREVIOUS_COMMIT:0:7}" "$RAMA_BASE")"
    fi
}

ejecutar_rollback() {
    local motivo="$1"
    echo "======================================================================" >&2
    echo "❌ ERROR EN DESPLIEGUE: $motivo" >&2
    echo "Iniciando rollback..." >&2
    echo "======================================================================" >&2

    # Antes de volver atrás, mientras el árbol todavía conoce las migraciones del tag.
    if [ -z "$ALEMBIC_ESTADO" ] && [ -f "scripts/check_pending_migrations.py" ]; then
        ALEMBIC_ESTADO=$(consultar_migraciones || echo "")
    fi

    # 1. Rollback de código
    if ! git checkout -f --detach "$PREVIOUS_COMMIT"; then
        ROLLBACK_CODIGO_OK=false
        registrar_error_rollback "Falló git checkout a $PREVIOUS_COMMIT: el código no volvió a la versión anterior."
    fi

    # 2. Rollback de dependencias
    if [ -x "./.venv/bin/pip-sync" ] && [ -f "requirements.lock" ]; then
        ./.venv/bin/pip-sync requirements.lock ||
            registrar_error_rollback "Falló pip-sync: las dependencias no volvieron a la versión anterior."
    elif [ -f "$DEPS_ANTERIORES" ]; then
        ./.venv/bin/pip install -r "$DEPS_ANTERIORES" ||
            registrar_error_rollback "Falló pip install: las dependencias no volvieron a la versión anterior."
    fi

    # Antes de reiniciar: /health/build tiene que informar la versión que quedó.
    if [ "$BUILD_INFO_MODIFICADO" = true ] && ! restaurar_build_info; then
        registrar_error_rollback "Falló la restauración de build_info.json: /health/build informa el commit del tag."
    fi

    # 3. Rollback de base de datos (DEV-3/#402: nunca automático; solo si se solicitó --restaurar-dump)
    local tipo_rollback="codigo"
    local ventana_perdida_min=0
    if [ "$MIGRACION_EJECUTADA" = true ] && [ "$RESTAURAR_DUMP" = true ]; then
        ventana_perdida_min=$(( ($(date +%s) - BACKUP_EPOCH) / 60 ))
        echo "==> Restaurando dump de base de datos (--restaurar-dump explícito; ventana afectada ~${ventana_perdida_min} min)..." >&2
        # pipefail: falla tanto si no se puede leer el dump como si mysql lo rechaza.
        if gunzip -c "$BACKUP_FILE" | mysql --defaults-file="$MYCNF" "$DB_NAME"; then
            RESTAURACION_BASE="ok"
            tipo_rollback="dump"
        else
            RESTAURACION_BASE="fallida"
            motivo="$motivo FALLÓ la restauración del dump $BACKUP_FILE: la base puede haber quedado a medio restaurar."
            echo "❌ Falló la restauración del dump: revisar la base a mano. Dump: $BACKUP_FILE" >&2
        fi
    fi

    # 4. Reinicio de servicio solo si fue detenido o reiniciado durante el deploy.
    # Si falló la restauración del dump, el servicio queda detenido para intervención manual.
    if [ "$SERVICIO_MODIFICADO" = true ]; then
        if [ "$RESTAURACION_BASE" = "fallida" ]; then
            echo "⏹️ Servicio $SERVICE_NAME detenido: no se reinicia porque falló la restauración del dump." >&2
            sudo systemctl stop "$SERVICE_NAME" ||
                registrar_error_rollback "Falló systemctl stop de $SERVICE_NAME: el servicio debe permanecer detenido tras fallo de restauración."
            motivo="$motivo El servicio $SERVICE_NAME quedó detenido para intervención manual."
        else
            echo "==> Reiniciando servicio para recuperar versión anterior..." >&2
            sudo systemctl restart "$SERVICE_NAME" ||
                registrar_error_rollback "Falló systemctl restart de $SERVICE_NAME: revisar el estado del servicio."
        fi
    fi

    # Tipo CON-2 según lo que efectivamente volvió atrás; vacío si nada.
    local tipo_informe=""
    if [ "$ROLLBACK_CODIGO_OK" = true ]; then
        tipo_informe="codigo"
        [ "$tipo_rollback" = "dump" ] && tipo_informe="ambos"
    elif [ "$tipo_rollback" = "dump" ]; then
        tipo_informe="base"
    fi
    if [ -n "$ROLLBACK_ERRORES" ]; then
        motivo="$motivo ${ROLLBACK_ERRORES//$'\n'/ }"
    fi
    emitir_informe rollback "$tipo_informe" "$motivo" "$ventana_perdida_min"

    limpiar_mycnf
    # 3: la vuelta atrás quedó incompleta y requiere intervención manual.
    if [ -n "$ROLLBACK_ERRORES" ] || [ "$RESTAURACION_BASE" = "fallida" ]; then
        exit 3
    fi
    exit 1
}

# 6. Backup de base de datos. Sin un dump válido no se despliega: se aborta antes de tocar el código o el servicio.
abortar_sin_backup() {
    echo "ERROR: $1 No se modificó nada." >&2
    rm -f "$BACKUP_FILE"
    limpiar_mycnf
    exit 1
}

if [ -z "$MYCNF" ] || ! command -v mysqldump >/dev/null 2>&1; then
    abortar_sin_backup "No se puede generar el backup: faltan las credenciales DB_* en .env o mysqldump."
fi
echo "==> Generando backup preventivo de base de datos..."
# El dump nace 600: la redirección conserva el modo de un archivo que ya existe.
install -m 600 /dev/null "$BACKUP_FILE"
# --no-tablespaces: el usuario de la aplicación no tiene PROCESS y no hace falta volcar tablespaces.
if ! mysqldump --defaults-file="$MYCNF" --single-transaction --quick --no-tablespaces "$DB_NAME" | gzip > "$BACKUP_FILE"; then
    abortar_sin_backup "Fallo al generar el backup de base de datos."
fi
gzip -t "$BACKUP_FILE" || abortar_sin_backup "El backup está corrupto (gzip -t)."
# Un gzip sin contenido pesa unos bytes: se mide el volcado descomprimido.
[ "$(gzip -dc "$BACKUP_FILE" 2>/dev/null | head -c 1 | wc -c)" -gt 0 ] || abortar_sin_backup "El backup está vacío."
BACKUP_TAMANO=$(stat -c %s "$BACKUP_FILE")
BACKUP_EPOCH=$(date +%s)

# 7. Cambiar código al tag
echo "==> Pasando código al tag $TAG ($TAG_COMMIT)..."
if ! git checkout -f --detach "$TAG"; then
    ejecutar_rollback "Fallo al realizar checkout del tag $TAG."
fi

# 8. Sincronizar dependencias (DEV-4)
echo "==> Sincronizando dependencias del entorno virtual..."
if [ -x "./.venv/bin/pip-sync" ] && [ -f "requirements.lock" ]; then
    METODO_DEPS="pip-sync"
    ./.venv/bin/pip-sync requirements.lock || ejecutar_rollback "Fallo al sincronizar dependencias con pip-sync."
    SOBRANTES_CONOCIDOS=true
else
    METODO_DEPS="pip-install"
    ./.venv/bin/pip install -r requirements.lock || ejecutar_rollback "Fallo al instalar dependencias con pip."
    if SOBRANTES=$(paquetes_fuera_del_lock); then
        SOBRANTES_CONOCIDOS=true
        [ -z "$SOBRANTES" ] ||
            echo "⚠️ Sin pip-sync no se desinstala nada. Instalado fuera de requirements.lock: $SOBRANTES" >&2
    else
        echo "⚠️ No se pudo comparar el venv con requirements.lock." >&2
    fi
fi

# 9. Verificación de importación pre-reinicio (DEV-4)
echo "==> Verificando importación de la aplicación (pre-reinicio)..."
if ! ./.venv/bin/python -c "import src.main"; then
    ejecutar_rollback "La verificación de importación falló ('import src.main' devolvió error); el servicio no se reinició."
fi

# La aplicación lee build_info.json en cada pedido: se escribe antes de reiniciar y de certificar.
rm -f "$BUILD_INFO_ANTERIOR"
if [ -f "$BUILD_INFO" ]; then
    install -m 600 "$BUILD_INFO" "$BUILD_INFO_ANTERIOR" || ejecutar_rollback "No se pudo guardar el build_info.json anterior."
fi
escribir_build_info "$(printf '{"commit": "%s", "rama": "%s", "tag": "%s"}' "${TAG_COMMIT:0:7}" "$RAMA_BASE" "$TAG")" ||
    ejecutar_rollback "No se pudo escribir build_info.json."
BUILD_INFO_MODIFICADO=true

# 10. Evaluar y aplicar migraciones
PENDING_COUNT=0
REQUIRES_DDL=false
if [ -f "scripts/check_pending_migrations.py" ]; then
    MIG_PENDIENTES=$(consultar_migraciones) || ejecutar_rollback "No se pudo consultar el estado de las migraciones."
    MIG_DATOS=$(python3 -c "import json, sys; d = json.loads(sys.argv[1]); print(d['pending_count'], str(d['requires_exclusive_ddl']).lower())" "$MIG_PENDIENTES") ||
        ejecutar_rollback "La consulta de migraciones devolvió una respuesta ilegible."
    read -r PENDING_COUNT REQUIRES_DDL <<<"$MIG_DATOS"
fi

if [ "$PENDING_COUNT" -gt 0 ]; then
    echo "==> Aplicando $PENDING_COUNT migración(es) Alembic..."
    MIGRACION_EJECUTADA=true
    if [ "$REQUIRES_DDL" = "true" ]; then
        echo "--> Deteniendo servicio para migración con exclusividad DDL..."
        SERVICIO_MODIFICADO=true
        sudo systemctl stop "$SERVICE_NAME" || true
        ./.venv/bin/alembic upgrade head || ejecutar_rollback "La migración Alembic DDL falló."
        sudo systemctl start "$SERVICE_NAME" || ejecutar_rollback "Falló systemctl start tras la migración DDL."
    else
        ./.venv/bin/alembic upgrade head || ejecutar_rollback "La migración Alembic en caliente falló."
        echo "==> Reiniciando servicio tras migración en caliente..."
        SERVICIO_MODIFICADO=true
        sudo systemctl restart "$SERVICE_NAME" || ejecutar_rollback "Falló systemctl restart tras la migración."
    fi
else
    echo "==> Sin migraciones pendientes. Reiniciando servicio de manera atómica..."
    SERVICIO_MODIFICADO=true
    sudo systemctl restart "$SERVICE_NAME" || ejecutar_rollback "Falló systemctl restart del servicio."
fi

MIG_APLICADAS_TODAS=true
if [ -f "scripts/check_pending_migrations.py" ]; then
    ALEMBIC_ESTADO=$(consultar_migraciones || echo "")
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
    if ! ./.venv/bin/python scripts/certificar_deploy.py --entorno "$ENTORNO" --commit "$TAG_COMMIT" --puerto "$PORT" --servicio "$SERVICE_NAME" --salida "$CERT_SALIDA"; then
        CERTIFICACION_OK=false
        ejecutar_rollback "La certificación post-deploy falló (/health o consistencia no validada)."
    fi
    echo "✓ Certificación exitosa: servicio sano y verificado en 127.0.0.1:$PORT."
fi

# Prueba de humo pública (#401): lo certificado es 127.0.0.1; una falla acá avisa y no revierte.
if [ -n "$PUBLIC_HEALTH_URL" ] && [ -f "scripts/smoke_post_deploy.py" ]; then
    if ./.venv/bin/python scripts/smoke_post_deploy.py "$PUBLIC_HEALTH_URL" 3 5; then
        SMOKE_PUBLICO="ok"
    else
        SMOKE_PUBLICO="fallido"
        echo "⚠️ La prueba de humo pública falló ($PUBLIC_HEALTH_URL). No se revierte: revisar Cloudflare y el proxy." >&2
    fi
fi

DURACION=$(( $(date +%s) - INICIO_DEPLOY ))

# 12. Informe JSON persistente (CON-2)
emitir_informe ok

limpiar_mycnf

echo "======================================================================"
echo "✅ Despliegue de $TAG en $ENTORNO completado exitosamente en ${DURACION}s."
echo "Informe persistido en: $DESTINO_REPORTE"
echo "======================================================================"
exit 0
