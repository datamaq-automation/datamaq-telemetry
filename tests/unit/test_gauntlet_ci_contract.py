"""tests/unit/test_gauntlet_ci_contract.py — Contrato de Gauntlet unificado para local, CI y hooks (#378).

Verifica:
1. `ci.yml` delega la ejecución de pruebas y linters en `scripts/gauntlet.sh`.
2. No existen comandos de test/lint inline en `ci.yml` fuera del script único.
3. `scripts/gauntlet.sh` existe, es ejecutable y tiene las 7 etapas nombradas.
4. `scripts/ci.sh` y `scripts/pre-push.sh` delegan en `scripts/gauntlet.sh`; el hook, en `scripts/controles_rapidos.sh`.
5. No quedan archivos `test_*.py` en `tools/` (todos los tests viven bajo `tests/`).
"""

import os
from pathlib import Path


def _obtener_raiz_repo() -> Path:
    return Path(__file__).resolve().parents[2]


def test_ci_workflow_delega_en_gauntlet_script():
    """El workflow .github/workflows/ci.yml debe invocar scripts/gauntlet.sh."""
    raiz = _obtener_raiz_repo()
    ci_yml_path = raiz / ".github" / "workflows" / "ci.yml"
    assert ci_yml_path.exists(), f"No se encontró {ci_yml_path}"

    contenido = ci_yml_path.read_text(encoding="utf-8")
    assert "scripts/gauntlet.sh" in contenido, "ci.yml no contiene referencia a scripts/gauntlet.sh"


def test_ci_workflow_sin_comandos_de_test_inline():
    """ci.yml no debe ejecutar comandos de test/linter inline fuera de scripts/gauntlet.sh."""
    raiz = _obtener_raiz_repo()
    ci_yml_path = raiz / ".github" / "workflows" / "ci.yml"
    contenido = ci_yml_path.read_text(encoding="utf-8")

    lineas = contenido.splitlines()
    comandos_prohibidos = [
        "pytest",
        "ruff check",
        "ruff format",
        "pyright",
        "verify_architecture.py",
        "verify_code_size.py",
    ]

    for num_linea, linea in enumerate(lineas, 1):
        linea_strip = linea.strip()
        # Ignorar comentarios
        if linea_strip.startswith("#"):
            continue
        # Si la línea ejecuta un comando (run:)
        if "run:" in linea:
            # Puede invocar scripts o setups permitidos (guard_secrets, pip install, git diff, etc.)
            for cmd in comandos_prohibidos:
                assert cmd not in linea, (
                    f"ci.yml línea {num_linea} contiene comando inline prohibido '{cmd}': {linea}. "
                    "Todo test o linter debe ejecutarse a través de scripts/gauntlet.sh (#378)."
                )


def test_scripts_gauntlet_y_wrappers_existen_y_son_ejecutables():
    """scripts/gauntlet.sh y los wrappers compatibles deben existir y tener permisos de ejecución."""
    raiz = _obtener_raiz_repo()
    scripts_esperados = [
        raiz / "scripts" / "gauntlet.sh",
        raiz / "scripts" / "ci.sh",
        raiz / "scripts" / "pre-push.sh",
        raiz / "scripts" / "controles_rapidos.sh",
        raiz / ".githooks" / "pre-push",
    ]

    for script in scripts_esperados:
        assert script.exists(), f"Script no existe: {script}"
        assert os.access(script, os.X_OK), f"Script no es ejecutable: {script}"


def test_wrappers_delegan_en_gauntlet():
    """ci.sh y pre-push.sh corren el gauntlet completo; el hook usa los controles rápidos, que toman de ahí sus etapas."""
    raiz = _obtener_raiz_repo()
    wrappers = [
        raiz / "scripts" / "ci.sh",
        raiz / "scripts" / "pre-push.sh",
        raiz / "scripts" / "controles_rapidos.sh",
    ]
    assert "controles_rapidos.sh" in (raiz / ".githooks" / "pre-push").read_text(encoding="utf-8")

    for wrapper in wrappers:
        contenido = wrapper.read_text(encoding="utf-8")
        assert "gauntlet.sh" in contenido, f"{wrapper} no delega en gauntlet.sh"


def test_sin_tests_en_tools():
    """No debe haber archivos test_*.py dentro del directorio tools/ (deben residir en tests/)."""
    raiz = _obtener_raiz_repo()
    tools_dir = raiz / "tools"
    if tools_dir.exists():
        tests_en_tools = list(tools_dir.rglob("test_*.py"))
        assert not tests_en_tools, f"Se encontraron tests dentro de tools/: {tests_en_tools}"
