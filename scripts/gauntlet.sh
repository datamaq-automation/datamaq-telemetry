#!/usr/bin/env bash
# scripts/gauntlet.sh — Definición única del Gauntlet para local, CI y hooks (#378).
# Decisión 1 y 5 (2026-11-27, contrato de calidad transversal, repo padre).
set -eo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "$DIR/.." && pwd)"
cd "$ROOT_DIR"

# Flags de ejecución
FORCE_FAST=false
FORCE_FULL=false
REPORT_JSON="gauntlet_report.json"

for arg in "$@"; do
    case "$arg" in
        --fast|--rapido)
            FORCE_FAST=true
            ;;
        --full|--completo)
            FORCE_FULL=true
            ;;
        --json)
            shift
            REPORT_JSON="$1"
            ;;
    esac
done

if [ -d ".venv" ]; then
    .venv/bin/python -c 'import sys; sys.exit(sys.version_info[:2] != (3, 12))' \
        || { echo "ERROR: .venv no es Python 3.12. Recrearlo (ver README §1)."; exit 1; }
    source .venv/bin/activate
    export PATH="$ROOT_DIR/.venv/bin:$PATH"
elif [ -n "$CI" ]; then
    python3 -c 'import sys; sys.exit(sys.version_info[:2] != (3, 12))' \
        || { echo "ERROR: Python en CI no es 3.12."; exit 1; }
else
    echo "ERROR: falta .venv. Crearlo con Python 3.12 (ver README §1)."
    exit 1
fi

PYTEST="python3 -m pytest"
PYRIGHT="python3 -m pyright"

export PYTHONPATH=.
export APP_ENV="${APP_ENV:-test}"

# Paleta ANSI
BOLD='\033[1m'
GREEN='\033[0;32m'
CYAN='\033[0;36m'
YELLOW='\033[0;33m'
RED='\033[0;31m'
RESET='\033[0m'

_time_now() {
    python3 -c "import time; print(f'{time.time():.2f}')"
}

_calc_duration() {
    python3 -c "t0=$1; t1=$2; diff=t1-t0; mins=int(diff//60); secs=diff%60; print(f'{mins}m {secs:.1f}s' if mins>0 else (f'{secs:.1f}s' if secs>=1 else f'{secs*1000:.0f}ms'))"
}

START_ALL=$(_time_now)

echo -e "${BOLD}${CYAN}======================================================================${RESET}"
echo -e "${BOLD}${CYAN}  ⚡ DATAMAQ TELEMETRY — GAUNTLET UNIFICADO (LOCAL / CI / HOOK)       ${RESET}"
echo -e "${BOLD}${CYAN}======================================================================${RESET}"

# Detección de cambios de documentación vs código de producto
ES_MODO_DOCS=false

if [ "$FORCE_FAST" = true ]; then
    ES_MODO_DOCS=true
elif [ "$FORCE_FULL" = false ]; then
    if [ -n "$GITHUB_BASE_REF" ]; then
        UPSTREAM="origin/$GITHUB_BASE_REF"
    else
        UPSTREAM=$(git rev-parse --abbrev-ref --symbolic-full-name @{u} 2>/dev/null || echo "origin/develop")
    fi

    CHANGED_FILES=$(git diff --name-only "$UPSTREAM"...HEAD 2>/dev/null || true)
    if [ -z "$CHANGED_FILES" ]; then
        CHANGED_FILES=$(git diff --name-only --cached 2>/dev/null || true)
    fi
    if [ -z "$CHANGED_FILES" ]; then
        CHANGED_FILES=$(git diff --name-only 2>/dev/null || true)
    fi
    if [ -z "$CHANGED_FILES" ]; then
        CHANGED_FILES=$(git diff --name-only HEAD~1 HEAD 2>/dev/null || true)
    fi

    if [ -n "$CHANGED_FILES" ]; then
        if echo "$CHANGED_FILES" | python3 scripts/es_solo_documentacion.py 2>/dev/null; then
            ES_MODO_DOCS=true
        fi
    fi
fi

# Registro de etapas para reporte
STAGE_RESULTS=()

_record_stage() {
    local num="$1"
    local title="$2"
    local status="$3"
    local dur_s="$4"
    STAGE_RESULTS+=("{\"stage\": \"${num}\", \"title\": \"${title}\", \"status\": \"${status}\", \"duration_s\": ${dur_s}}")
}

_emit_json_report() {
    local overall_status="$1"
    local total_dur="$2"
    local mode="$3"
    local stages_json="["
    local first=true
    for item in "${STAGE_RESULTS[@]}"; do
        if [ "$first" = true ]; then
            stages_json+="$item"
            first=false
        else
            stages_json+=",$item"
        fi
    done
    stages_json+="]"

    cat <<EOF > "$REPORT_JSON"
{
  "repo": "datamaq-telemetry",
  "status": "${overall_status}",
  "mode": "${mode}",
  "duration_s": ${total_dur},
  "stages": ${stages_json}
}
EOF
}

if [ "$ES_MODO_DOCS" = true ]; then
    echo -e "${BOLD}${YELLOW}ℹ Modo documentación detectado (solo docs / specs / markdown, #379). Verificación rápida...${RESET}"

    # Stage 0: Guard de secretos
    T0=$(_time_now)
    echo -e "\n${BOLD}${CYAN}==> [0/2] Guard: sin .env reales trackeados${RESET}"
    if bash scripts/guard_secrets.sh; then
        T1=$(_time_now)
        _record_stage "0" "Guard secretos" "PASS" "$(python3 -c "print(f'{$T1-$T0:.2f}')")"
    else
        T1=$(_time_now)
        _record_stage "0" "Guard secretos" "FAIL" "$(python3 -c "print(f'{$T1-$T0:.2f}')")"
        _emit_json_report "FAIL" "$(python3 -c "print(f'{$T1-$START_ALL:.2f}')")" "fast"
        exit 1
    fi

    # Stage 1: Integridad inits y tests de detección de modo rápido
    T0=$(_time_now)
    echo -e "\n${BOLD}${CYAN}==> [1/2] Integridad de inits y test de detección modo rápido${RESET}"
    if $PYTEST tests/test_empty_inits.py tests/unit/test_deteccion_modo_rapido.py -q --no-header; then
        T1=$(_time_now)
        _record_stage "1" "Integridad inits y modo rapido" "PASS" "$(python3 -c "print(f'{$T1-$T0:.2f}')")"
    else
        T1=$(_time_now)
        _record_stage "1" "Integridad inits y modo rapido" "FAIL" "$(python3 -c "print(f'{$T1-$T0:.2f}')")"
        _emit_json_report "FAIL" "$(python3 -c "print(f'{$T1-$START_ALL:.2f}')")" "fast"
        exit 1
    fi

    END_ALL=$(_time_now)
    TOTAL_DUR_HUMAN=$(_calc_duration "$START_ALL" "$END_ALL")
    TOTAL_DUR_SEC=$(python3 -c "print(f'{$END_ALL-$START_ALL:.2f}')")
    _emit_json_report "PASS" "$TOTAL_DUR_SEC" "fast"

    echo -e "\n${BOLD}${GREEN}======================================================================${RESET}"
    echo -e "${BOLD}${GREEN}  ✓ GAUNTLET RÁPIDO (DOCUMENTACIÓN) SUPERADO — Tiempo: ${TOTAL_DUR_HUMAN}  ${RESET}"
    echo -e "${BOLD}${GREEN}======================================================================${RESET}\n"
    exit 0
fi

TOTAL_STAGES=7

run_stage() {
    local num="$1"
    local title="$2"
    local cmd="$3"

    echo -e "\n${BOLD}${CYAN}==> [${num}/${TOTAL_STAGES}] ${title}${RESET}"
    local t_start=$(_time_now)

    if eval "$cmd"; then
        local t_end=$(_time_now)
        local dur=$(_calc_duration "$t_start" "$t_end")
        local dur_sec=$(python3 -c "print(f'{$t_end-$t_start:.2f}')")
        _record_stage "$num" "$title" "PASS" "$dur_sec"
        echo -e "${GREEN}✓ [PASS] Stage ${num}/${TOTAL_STAGES} (${title}) superado en ${dur}${RESET}"
    else
        local t_end=$(_time_now)
        local dur=$(_calc_duration "$t_start" "$t_end")
        local dur_sec=$(python3 -c "print(f'{$t_end-$t_start:.2f}')")
        _record_stage "$num" "$title" "FAIL" "$dur_sec"
        echo -e "${RED}✗ [FAIL] Stage ${num}/${TOTAL_STAGES} (${title}) falló tras ${dur}${RESET}"
        local total_sec=$(python3 -c "print(f'{$t_end-$START_ALL:.2f}')")
        _emit_json_report "FAIL" "$total_sec" "full"
        return 1
    fi
}

# Stage 0: Secretos (D-2)
run_stage "0" "Guard: sin .env reales trackeados" "bash scripts/guard_secrets.sh"

# Stage 1: Integridad (__init__.py de 0 bytes)
run_stage "1" "Integridad: __init__.py de 0 bytes" "$PYTEST tests/test_empty_inits.py -q --no-header"

# Stage 2: Estilo y Formato
run_stage "2" "Estilo & Formato: ruff check + format" "ruff check . && ruff format --check ."

# Stage 3: Tipado Estricto
run_stage "3" "Tipado Estricto: pyright" "$PYRIGHT"

# Stage 4: Tests Unitarios con Cobertura
run_unit_tests_with_coverage() {
    local cov_file=".coverage_report.txt"
    local status=0

    $PYTEST tests/unit tests/domain tests/application tests/infrastructure -n auto --cov=src --cov-report=term-missing:skip-covered --cov-fail-under=88 --tb=short > "$cov_file" 2>&1 || status=$?

    if [ $status -ne 0 ]; then
        if grep -q "FAILED" "$cov_file"; then
            echo -e "${RED}Fallos detectados en tests unitarios:${RESET}"
            grep -A 8 -E "(FAILED|FAILURES|ERROR:)" "$cov_file" | head -n 35
        else
            tail -n 20 "$cov_file"
        fi
        return $status
    fi

    grep -E "(Required test coverage|TOTAL\s+[0-9]+|===+ [0-9]+ passed)" "$cov_file" | while read -r line; do
        echo -e "  ${CYAN}${line}${RESET}"
    done

    return 0
}

run_stage "4" "Tests Unitarios & Cobertura (>=88%)" "run_unit_tests_with_coverage"

# Stage 5: Tests de Integración
run_stage "5" "Tests de Integración" "$PYTEST tests/integration -n auto -q --no-header --tb=short"

# Stage 6: Reglas de Arquitectura y Tamaño
run_stage "6" "Clean Architecture & Tamaño de Código" "$PYTEST tests/test_architecture.py -q --no-header && python3 scripts/verify_architecture.py && python3 scripts/verify_code_size.py"

END_ALL=$(_time_now)
TOTAL_DUR_HUMAN=$(_calc_duration "$START_ALL" "$END_ALL")
TOTAL_DUR_SEC=$(python3 -c "print(f'{$END_ALL-$START_ALL:.2f}')")
_emit_json_report "PASS" "$TOTAL_DUR_SEC" "full"

echo -e "\n${BOLD}${GREEN}======================================================================${RESET}"
echo -e "${BOLD}${GREEN}  ✓ GAUNTLET SUPERADO — Tiempo total: ${TOTAL_DUR_HUMAN}  ${RESET}"
echo -e "${BOLD}${GREEN}======================================================================${RESET}\n"
