#!/usr/bin/env bash
# scripts/publicar_pr.sh — Sube la rama actual, abre su PR a develop y espera el CI. No mergea.
#
# Uso: scripts/publicar_pr.sh --titulo "<título>" --cuerpo <archivo.md>
#
# El merge queda afuera a propósito: se hace con un comando aparte, para que pase por el gate de checks (CI-7).
# Nunca apunta a main: ese PR lo decide el dueño (AGENTS.md §1 del repo padre).
# El push corre los controles rápidos del hook; la suite completa corre en el CI del PR.
# Salida: 0 CI en verde · 2 uso o estado inválido · 3 falló el push · 4 check en rojo · 5 falló gh o se agotó la espera.
set -uo pipefail

REPO="${PUBLICAR_REPO:-datamaq-automation/datamaq-telemetry}"
INTERVALO="${PUBLICAR_INTERVALO_S:-15}"
INTENTOS="${PUBLICAR_INTENTOS:-120}"
readonly BASE=develop

fallar() { local codigo=$1; shift; echo "❌ $*" >&2; exit "$codigo"; }
# La red de la estación se corta seguido: cada lectura se reintenta antes de darse por fallida.
reintentar() { local _; for _ in 1 2 3 4; do timeout 60 "$@" && return 0; sleep "${PUBLICAR_PAUSA_S:-5}"; done; return 1; }

titulo="" cuerpo=""
while [ $# -gt 0 ]; do
    case "$1" in
        --titulo) titulo="${2:-}"; shift 2 || fallar 2 "Falta el valor de --titulo" ;;
        --cuerpo) cuerpo="${2:-}"; shift 2 || fallar 2 "Falta el valor de --cuerpo" ;;
        *) fallar 2 "Opción desconocida: $1" ;;
    esac
done
[ -n "$titulo" ] && [ -r "$cuerpo" ] || fallar 2 'Uso: publicar_pr.sh --titulo "<título>" --cuerpo <archivo.md>'

rama=$(git symbolic-ref --quiet --short HEAD) || fallar 2 "No hay una rama activa"
case "$rama" in main | develop) fallar 2 "No se publica desde $rama: usar una rama temática" ;; esac
[ -z "$(git status --porcelain --untracked-files=no)" ] || fallar 2 "Hay cambios sin commitear"
sha=$(git rev-parse HEAD)

echo "→ Subiendo $rama (${sha:0:8})"
GIT_SSH_COMMAND="${GIT_SSH_COMMAND:-ssh -o ServerAliveInterval=30}" APP_ENV="${APP_ENV:-test}" \
    PR_CUERPO="$(realpath "$cuerpo")" git push -u origin "$rama" || fallar 3 "Falló el push (controles del hook o red)"
remoto=$(reintentar git ls-remote --heads origin "refs/heads/$rama" | cut -f1)
[ "$remoto" = "$sha" ] || fallar 3 "El remoto quedó en '${remoto:0:8}' y no en ${sha:0:8}"

buscar_pr() {
    reintentar gh pr list -R "$REPO" --head "$rama" --base "$BASE" --state open --json number --jq '.[0].number // empty'
}
pr=$(buscar_pr) || fallar 5 "No se pudieron consultar los PR"
if [ -z "$pr" ]; then
    timeout 60 gh pr create -R "$REPO" --base "$BASE" --head "$rama" --title "$titulo" --body-file "$cuerpo" ||
        echo "⚠ La creación del PR falló; se verifica si igual quedó abierto"
    pr=$(buscar_pr) || fallar 5 "No se pudieron consultar los PR"
    [ -n "$pr" ] || fallar 5 "No se pudo abrir el PR"
fi
echo "→ PR #$pr abierto; esperando el CI"

# Una línea con el commit del PR y otra por check, con su conclusión (vacía si no terminó).
consultar() {
    reintentar gh pr view "$pr" -R "$REPO" --json headRefOid,statusCheckRollup \
        --jq '.headRefOid, (.statusCheckRollup[] | "check:" + (.conclusion // .state // ""))'
}
evaluar() {
    local salida checks
    salida=$(consultar) || { echo espera; return; }
    [ "$(head -n 1 <<<"$salida")" = "$sha" ] || { echo otro-commit; return; }
    checks=$(grep '^check:' <<<"$salida")
    if grep -qE ':(FAILURE|ERROR|CANCELLED|TIMED_OUT|ACTION_REQUIRED|STARTUP_FAILURE|STALE)$' <<<"$checks"; then echo rojo
    elif [ -n "$checks" ] && ! grep -qvE ':(SUCCESS|SKIPPED|NEUTRAL)$' <<<"$checks"; then echo verde
    else echo espera; fi
}
estado=espera
for _ in $(seq 1 "$INTENTOS"); do
    estado=$(evaluar)
    [ "$estado" = rojo ] && fallar 4 "PR #$pr con checks en rojo: no se puede mergear"
    [ "$estado" = verde ] && { echo "✓ PR #$pr con el CI en verde (${sha:0:8})"; exit 0; }
    sleep "$INTERVALO"
done
fallar 5 "PR #$pr: se agotó la espera del CI (último estado: $estado)"
