#!/usr/bin/env bash
# scripts/controles_rapidos.sh — Lo que se controla en la máquina antes de cada push. Meta: menos de un minuto.
#
# Corre las etapas 0, 1, 2, 6 y 3 de gauntlet.sh, la política de PR, el DCO y los tests de los archivos tocados. La suite
# completa, con cobertura e integración, corre en el CI del PR, que es obligatorio para mergear (decisión
# 2026-12-24_suite-completa-en-github, repo padre).
#
# Va en serie, con prioridad baja y 2 procesos de tests como máximo: la CPU de la estación se comparte entre repos.
# PR_CUERPO=<archivo.md> controla también el tamaño contra el cuerpo del PR; sin él, eso queda para el CI.
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.." || exit 2
# Un hook exporta GIT_DIR y compañía: heredadas por un test, su `git` escribiría en el repo real (#413).
# shellcheck disable=SC2046
unset $(git rev-parse --local-env-vars)

BASE="${BASE_CONTROLES:-origin/develop}"
export APP_ENV="${APP_ENV:-test}" PYTHONPATH=. PYTEST_XDIST_AUTO_NUM_WORKERS=2
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
[ -x .venv/bin/python ] || { echo "ERROR: falta .venv. Crearlo con Python 3.12 (ver README §1)."; exit 2; }
git rev-parse --verify --quiet "$BASE" >/dev/null || { echo "ERROR: falta $BASE. Correr git fetch."; exit 2; }
renice -n 15 $$ >/dev/null 2>&1 || true

# Muestra la salida solo si falla.
control() {
    local nombre=$1 inicio=$SECONDS
    shift
    if "$@" > "$TMP/salida" 2>&1; then
        echo "✓ $nombre ($((SECONDS - inicio))s)"
    else
        echo "✗ $nombre ($((SECONDS - inicio))s)"
        tail -n 60 "$TMP/salida"
        exit 1
    fi
}

cuerpo="${PR_CUERPO:-$TMP/cuerpo.md}"
[ -n "${PR_CUERPO:-}" ] || echo "Tamaño justificado: sin cuerpo de PR; lo controla el CI" > "$cuerpo"
git diff --name-only --diff-filter=d "$BASE...HEAD" > "$TMP/archivos"

SECONDS=0
control "Política de PR" .venv/bin/python scripts/verificar_politica_pr.py --base "$BASE" --head HEAD --cuerpo-archivo "$cuerpo"
control "DCO" .venv/bin/python scripts/verify_dco.py --base "$BASE" --head HEAD
if git diff --name-only "$BASE...HEAD" | .venv/bin/python scripts/es_solo_documentacion.py; then
    control "Documentación" bash scripts/gauntlet.sh --fast
else
    control "Secretos, integridad, estilo y arquitectura" bash scripts/gauntlet.sh --etapas=0,1,2,6
    mapfile -t tests < <(.venv/bin/python scripts/tests_de_archivos.py < "$TMP/archivos")
    if [ ${#tests[@]} -gt 0 ]; then
        control "Tests de los archivos tocados (${#tests[@]} archivos)" .venv/bin/python -m pytest "${tests[@]}" -n 2 -q --no-header --tb=short
    fi
    control "Tipos" bash scripts/gauntlet.sh --etapas=3
fi
echo "✓ Controles rápidos en ${SECONDS}s. La suite completa corre en el CI del PR."
