#!/usr/bin/env bash
# scripts/gauntlet.sh — Definición única del Gauntlet para local, CI y hooks (#378).
# Salida estructurada y códigos de salida por etapa (#381 / CON-1).
# Decisión 1 y 5 (2026-11-27, contrato de calidad transversal, repo padre).
set -eo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "$DIR/.." && pwd)"
cd "$ROOT_DIR"

# Un hook (pre-push) exporta GIT_DIR y compañía: heredadas por un test, su `git init/config/commit` escribe en el
# repo real y no en su temporal (#413). Desde la raíz, git vuelve a descubrir el repo sin ellas.
# shellcheck disable=SC2046
unset $(git rev-parse --local-env-vars)

# Flags de ejecución
FORCE_FAST=false
FORCE_FULL=false
NO_COLOR_FLAG=false
ETAPAS=""  # --etapas=0,1,2 corre solo esas; vacío, todas.
PARTE=""  # --parte=2/4 corre esa parte de los tests unitarios; la cobertura se mide después, sobre la unión.
UNIR=""  # --unir-cobertura=4 une las 4 partes y aplica los umbrales. No corre etapas.
REPORTS_DIR="$ROOT_DIR/reports"
REPORT_JSON="$REPORTS_DIR/gauntlet-resumen.json"

for arg in "$@"; do
    case "$arg" in
        --fast|--rapido)
            FORCE_FAST=true
            ;;
        --full|--completo)
            FORCE_FULL=true
            ;;
        --no-color)
            NO_COLOR_FLAG=true
            ;;
        --etapas=*)
            ETAPAS="${arg#--etapas=}"
            [[ "$ETAPAS" =~ ^[0-6](,[0-6])*$ ]] || { echo "ERROR: --etapas espera números de 0 a 6 separados por comas."; exit 2; }
            ;;
        --parte=*)
            PARTE="${arg#--parte=}"
            ETAPAS=4
            [[ "$PARTE" =~ ^[1-9]/[1-9]$ ]] || { echo "ERROR: --parte espera K/N, por ejemplo 2/4."; exit 2; }
            ;;
        --unir-cobertura=*)
            UNIR="${arg#--unir-cobertura=}"
            [[ "$UNIR" =~ ^[1-9]$ ]] || { echo "ERROR: --unir-cobertura espera la cantidad de partes."; exit 2; }
            ;;
        --json)
            shift
            REPORT_JSON="$1"
            ;;
    esac
done

# Crear directorio de reportes
mkdir -p "$REPORTS_DIR"

# Modo sin color cuando no hay TTY o flag --no-color o variable NO_COLOR (#381)
if [ ! -t 1 ] || [ -n "$NO_COLOR" ] || [ "$NO_COLOR_FLAG" = true ]; then
    BOLD=""
    GREEN=""
    CYAN=""
    YELLOW=""
    RED=""
    RESET=""
else
    BOLD='\033[1m'
    GREEN='\033[0;32m'
    CYAN='\033[0;36m'
    YELLOW='\033[0;33m'
    RED='\033[0;31m'
    RESET='\033[0m'
fi

# Verificación de entorno Python 3.12
if [ -d ".venv" ]; then
    .venv/bin/python -c 'import sys; sys.exit(sys.version_info[:2] != (3, 12))' \
        || { echo "ERROR: .venv no es Python 3.12. Recrearlo (ver README §1)."; exit 2; }
    source .venv/bin/activate
    export PATH="$ROOT_DIR/.venv/bin:$PATH"
elif [ -n "$CI" ]; then
    python3 -c 'import sys; sys.exit(sys.version_info[:2] != (3, 12))' \
        || { echo "ERROR: Python en CI no es 3.12."; exit 2; }
else
    echo "ERROR: falta .venv. Crearlo con Python 3.12 (ver README §1)."
    exit 2
fi

PYTEST="python3 -m pytest"
PYRIGHT="python3 -m pyright"

export PYTHONPATH=.
export APP_ENV="${APP_ENV:-test}"

# Cargar credenciales de test CI si existen y no están seteadas (#399)
if [ -z "${MYSQL_TEST_URL:-}" ]; then
    for env_file in "/home/gh-runner/.env.test" "$HOME/.env.test"; do
        if [ -r "$env_file" ]; then
            val=$(grep -E "^(MYSQL_TEST_URL|TEST_MYSQL_URL)=" "$env_file" | head -n 1 | cut -d '=' -f2- | tr -d '"' | tr -d "'" || true)
            if [ -n "$val" ]; then
                export MYSQL_TEST_URL="$val"
                break
            fi
        fi
    done
fi

_time_now() {
    python3 -c "import time; print(f'{time.time():.2f}')"
}

_time_iso() {
    python3 -c "import datetime; print(datetime.datetime.now(datetime.timezone.utc).isoformat())"
}

_get_load_avg() {
    python3 -c "import os; print(' '.join(f'{x:.2f}' for x in os.getloadavg()))" 2>/dev/null || awk '{print $1" "$2" "$3}' /proc/loadavg 2>/dev/null || echo "0.00 0.00 0.00"
}

_calc_duration() {
    python3 -c "t0=$1; t1=$2; diff=t1-t0; mins=int(diff//60); secs=diff%60; print(f'{mins}m {secs:.1f}s' if mins>0 else (f'{secs:.1f}s' if secs>=1 else f'{secs*1000:.0f}ms'))"
}

# Une la cobertura de todas las partes y aplica sobre el total los mismos umbrales que la corrida completa.
unir_cobertura() {
    local -a datos=()
    local k total
    for k in $(seq 1 "$UNIR"); do
        [ -s "$REPORTS_DIR/cobertura.$k" ] || { echo "ERROR: falta la cobertura de la parte $k de $UNIR."; return 1; }
        datos+=("$REPORTS_DIR/cobertura.$k")
    done
    export COVERAGE_FILE="$REPORTS_DIR/cobertura.unida"
    python3 -m coverage combine --keep "${datos[@]}" || return 1
    python3 -m coverage report --precision=2 > .coverage_report.txt || { tail -n 5 .coverage_report.txt; return 1; }
    total=$(python3 -m coverage report --format=total --precision=2) || return 1
    echo "Total coverage: ${total}%" >> .coverage_report.txt
    python3 scripts/verificar_cobertura_umbrales.py --cov-file .coverage_report.txt
}
if [ -n "$UNIR" ]; then
    if unir_cobertura; then exit 0; else exit 14; fi
fi

START_ALL=$(_time_now)
START_ISO=$(_time_iso)
LOAD_INICIAL=$(_get_load_avg)

echo -e "${BOLD}${CYAN}======================================================================${RESET}"
echo -e "${BOLD}${CYAN}  ⚡ DATAMAQ TELEMETRY — GAUNTLET UNIFICADO (LOCAL / CI / HOOK)       ${RESET}"
echo -e "${BOLD}${CYAN}======================================================================${RESET}"

# Detección de cambios de documentación vs código de producto
ES_MODO_DOCS=false

if [ "$FORCE_FAST" = true ]; then
    ES_MODO_DOCS=true
elif [ "$FORCE_FULL" = false ] && [ -z "$ETAPAS" ]; then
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

# Registro de etapas
# Con --etapas pueden correr varias a la vez: cada una lleva su propio archivo.
STAGE_RESULTS_JSON="$REPORTS_DIR/.stages${ETAPAS:+-$ETAPAS}.json"
echo "[]" > "$STAGE_RESULTS_JSON"

_record_stage() {
    local num="$1"
    local name="$2"
    local status="$3"
    local dur_s="$4"
    local exit_c="$5"
    local load_etapa="${6:-}"

    python3 - <<PY
import json
with open("$STAGE_RESULTS_JSON", "r") as f:
    stages = json.load(f)
entry = {
    "etapa": int("$num"),
    "nombre": "$name",
    "estado": "$status",
    "duracion_s": float("$dur_s"),
    "codigo_salida": int("$exit_c")
}
load_val = "$load_etapa".strip()
if load_val:
    entry["load_al_inicio"] = load_val
stages.append(entry)
with open("$STAGE_RESULTS_JSON", "w") as f:
    json.dump(stages, f)
PY
}

_finalize_report() {
    local overall_status="$1"
    local final_exit_code="$2"
    local mode="$3"
    # Una corrida parcial no escribe el resumen: diría que pasó el gauntlet completo.
    [ -z "$ETAPAS" ] || return 0
    local end_all=$(_time_now)
    local end_iso=$(_time_iso)
    local dur_sec=$(python3 -c "print(f'{$end_all-$START_ALL:.2f}')")

    python3 scripts/gauntlet_reporter.py generar \
        --inicio "$START_ISO" \
        --fin "$end_iso" \
        --duracion "$dur_sec" \
        --estado "$overall_status" \
        --codigo-salida "$final_exit_code" \
        --modo "$mode" \
        --load-inicial "$LOAD_INICIAL" \
        --etapas-json "$STAGE_RESULTS_JSON" \
        --junit-xml "$REPORTS_DIR/junit-unit.xml" \
        --cov-txt ".coverage_report.txt" \
        --salida "$REPORT_JSON" 2>/dev/null || true
}

# Código de salida distinto por etapa (#381)
# Stage 0 -> 10, Stage 1 -> 11, Stage 2 -> 12, Stage 3 -> 13, Stage 4 -> 14, Stage 5 -> 15, Stage 6 -> 16
EXIT_BASE=10

if [ "$ES_MODO_DOCS" = true ]; then
    echo -e "${BOLD}${YELLOW}ℹ Modo documentación detectado (solo docs / specs / markdown, #379). Verificación rápida...${RESET}"

    # Stage 0: Guard de secretos
    T0=$(_time_now)
    LOAD_S0=$(_get_load_avg)
    echo -e "\n${BOLD}${CYAN}==> [0/2] Guard: sin .env reales trackeados (load: ${LOAD_S0})${RESET}"
    if bash scripts/guard_secrets.sh; then
        T1=$(_time_now)
        dur=$(python3 -c "print(f'{$T1-$T0:.2f}')")
        _record_stage "0" "guard_secrets" "pass" "$dur" "0" "$LOAD_S0"
    else
        T1=$(_time_now)
        dur=$(python3 -c "print(f'{$T1-$T0:.2f}')")
        _record_stage "0" "guard_secrets" "fail" "$dur" "10" "$LOAD_S0"
        _finalize_report "fail" 10 "fast"
        exit 10
    fi

    # Stage 1: Integridad inits, tests de detección de modo rápido y enlaces y estados de la documentación
    T0=$(_time_now)
    LOAD_S1=$(_get_load_avg)
    echo -e "\n${BOLD}${CYAN}==> [1/2] Integridad de inits y test de detección modo rápido (load: ${LOAD_S1})${RESET}"
    if $PYTEST tests/test_empty_inits.py tests/unit/test_deteccion_modo_rapido.py -q --no-header --junitxml="$REPORTS_DIR/junit-unit.xml" && python3 scripts/verificar_markdown.py; then
        T1=$(_time_now)
        dur=$(python3 -c "print(f'{$T1-$T0:.2f}')")
        _record_stage "1" "integridad_y_modo_rapido" "pass" "$dur" "0" "$LOAD_S1"
    else
        T1=$(_time_now)
        dur=$(python3 -c "print(f'{$T1-$T0:.2f}')")
        _record_stage "1" "integridad_y_modo_rapido" "fail" "$dur" "11" "$LOAD_S1"
        _finalize_report "fail" 11 "fast"
        exit 11
    fi

    END_ALL=$(_time_now)
    TOTAL_DUR_HUMAN=$(_calc_duration "$START_ALL" "$END_ALL")
    _finalize_report "pass" 0 "fast"

    echo -e "\n${BOLD}${GREEN}======================================================================${RESET}"
    echo -e "${BOLD}${GREEN}  ✓ GAUNTLET RÁPIDO (DOCUMENTACIÓN) SUPERADO — Tiempo: ${TOTAL_DUR_HUMAN}  ${RESET}"
    echo -e "${BOLD}${GREEN}======================================================================${RESET}\n"
    exit 0
fi

TOTAL_STAGES=7

run_stage() {
    local num="$1"
    local name="$2"
    local title="$3"
    local cmd="$4"
    [ -z "$ETAPAS" ] || [[ ",$ETAPAS," == *",$num,"* ]] || return 0
    local expected_fail_code=$((EXIT_BASE + num))
    local load_etapa=$(_get_load_avg)

    echo -e "\n${BOLD}${CYAN}==> [${num}/${TOTAL_STAGES}] ${title} (load: ${load_etapa})${RESET}"
    local t_start=$(_time_now)

    if eval "$cmd"; then
        local t_end=$(_time_now)
        local dur=$(_calc_duration "$t_start" "$t_end")
        local dur_sec=$(python3 -c "print(f'{$t_end-$t_start:.2f}')")
        _record_stage "$num" "$name" "pass" "$dur_sec" "0" "$load_etapa"
        echo -e "${GREEN}✓ [PASS] Stage ${num}/${TOTAL_STAGES} (${title}) superado en ${dur}${RESET}"
    else
        local t_end=$(_time_now)
        local dur=$(_calc_duration "$t_start" "$t_end")
        local dur_sec=$(python3 -c "print(f'{$t_end-$t_start:.2f}')")
        _record_stage "$num" "$name" "fail" "$dur_sec" "$expected_fail_code" "$load_etapa"
        echo -e "${RED}✗ [FAIL] Stage ${num}/${TOTAL_STAGES} (${title}) falló tras ${dur}${RESET}"
        _finalize_report "fail" "$expected_fail_code" "full"
        exit "$expected_fail_code"
    fi
}

# Stage 0: Secretos (D-2) -> exit 10 ante fallo
run_stage "0" "guard_secrets" "Guard: sin .env reales trackeados" "bash scripts/guard_secrets.sh"

# Stage 1: Integridad (__init__.py de 0 bytes) y documentación (enlaces y estado de las specs) -> exit 11 ante fallo
run_stage "1" "integridad_inits" "Integridad: __init__.py de 0 bytes y documentación" "$PYTEST tests/test_empty_inits.py -q --no-header && python3 scripts/verificar_markdown.py"

# Stage 2: Estilo y Formato -> exit 12 ante fallo
run_stage "2" "estilo_formato" "Estilo & Formato: ruff check + format" "ruff check . && ruff format --check ."

# Stage 3: Tipado Estricto -> exit 13 ante fallo
run_stage "3" "tipado_pyright" "Tipado Estricto: pyright" "$PYRIGHT"

# Stage 4: Tests Unitarios con Cobertura -> exit 14 ante fallo
run_unit_tests_with_coverage() {
    local cov_file=".coverage_report.txt"
    local status=0
    local -a seleccion=(tests/unit tests/domain tests/application tests/infrastructure)
    local -a umbral=(--cov-fail-under=90)

    if [ -n "$PARTE" ]; then
        mapfile -t seleccion < <(python3 scripts/partes_de_tests.py "$PARTE" "${seleccion[@]}")
        [ ${#seleccion[@]} -gt 0 ] || { echo "ERROR: la parte $PARTE no tiene tests."; return 1; }
        umbral=(--cov-fail-under=0)
        export COVERAGE_FILE="$REPORTS_DIR/cobertura.${PARTE%/*}"
    fi

    $PYTEST "${seleccion[@]}" -n auto \
        --durations=25 \
        --cov=src --cov-branch --cov-report=term-missing:skip-covered "${umbral[@]}" --tb=short \
        --junitxml="$REPORTS_DIR/junit-unit.xml" > "$cov_file" 2>&1 || status=$?

    # Guardar los 25 tests más lentos en reports/durations.txt (#380)
    python3 -c "
import re
from pathlib import Path
cov = Path('$cov_file').read_text(encoding='utf-8', errors='ignore')
durations_file = Path('$REPORTS_DIR/durations.txt')
m = re.search(r'(=+\s*slowest \d+ durations\s*=+\n.*?)(?=\n=+\s*(?:[0-9]+|\w+)|\Z)', cov, re.DOTALL)
if m:
    durations_file.parent.mkdir(parents=True, exist_ok=True)
    durations_file.write_text(m.group(1).strip() + '\n', encoding='utf-8')
" 2>/dev/null || true

    if [ $status -ne 0 ]; then
        echo -e "${RED}Fallos detectados en tests unitarios:${RESET}"
        if [ -f "$REPORTS_DIR/junit-unit.xml" ]; then
            python3 -c "
from pathlib import Path
from scripts.gauntlet_reporter import extraer_tests_desde_junit
try:
    _, fallidos, _ = extraer_tests_desde_junit(Path('reports/junit-unit.xml'))
    for f in fallidos:
        print('❌ ' + f.get('nodeid', 'test') + ': ' + f.get('mensaje', 'fallo'))
except Exception as e:
    print('Error leyendo fallos de junit:', e)
" || true
        fi
        if grep -q "FAILED" "$cov_file"; then
            grep -A 8 -E "(FAILED|FAILURES|ERROR:)" "$cov_file" | head -n 35
        else
            tail -n 20 "$cov_file"
        fi
        return $status
    fi

    if [ -n "$PARTE" ]; then
        grep -E "===+ [0-9]+ passed" "$cov_file"
        head -n 12 "$REPORTS_DIR/durations.txt" 2>/dev/null || true
        return 0
    fi

    # Verificación de umbrales específicos (#391 / TST-5: global >= 90% y src/domain >= 90%)
    if ! python3 scripts/verificar_cobertura_umbrales.py --cov-file "$cov_file"; then
        return 1
    fi

    grep -E "(Required test coverage|TOTAL\s+[0-9]+|===+ [0-9]+ passed)" "$cov_file" | while read -r line; do
        echo -e "  ${CYAN}${line}${RESET}"
    done

    return 0
}

run_stage "4" "tests_unitarios" "Tests Unitarios & Cobertura con Ramas (>=90%)" "run_unit_tests_with_coverage"

# Stage 5: Tests de Integración -> exit 15 ante fallo
run_stage "5" "tests_integracion" "Tests de Integración" "$PYTEST tests/integration -n auto -q --no-header --tb=short --junitxml=\"$REPORTS_DIR/junit-integration.xml\""

# Stage 6: Reglas de Arquitectura, Diseño, Tamaño y Migraciones -> exit 16 ante fallo
run_stage "6" "arquitectura_y_tamano" "Clean Architecture, Diseño, Migraciones & Licencias" "$PYTEST tests/test_architecture.py tests/test_clean_design.py tests/test_god_components.py -q --no-header && python3 scripts/verify_architecture.py && python3 scripts/verify_code_size.py && python3 scripts/vigilar_migraciones.py && python3 scripts/verify_licenses.py"

END_ALL=$(_time_now)
TOTAL_DUR_HUMAN=$(_calc_duration "$START_ALL" "$END_ALL")
_finalize_report "pass" 0 "full"

echo -e "\n${BOLD}${GREEN}======================================================================${RESET}"
echo -e "${BOLD}${GREEN}  ✓ GAUNTLET SUPERADO${ETAPAS:+ (solo etapas $ETAPAS${PARTE:+, parte $PARTE})} — Tiempo total: ${TOTAL_DUR_HUMAN}  ${RESET}"
echo -e "${BOLD}${GREEN}======================================================================${RESET}\n"
exit 0
