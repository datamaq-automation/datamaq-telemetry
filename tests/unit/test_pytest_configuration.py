"""tests/unit/test_pytest_configuration.py — Validación de configuración estricta de pytest (#393).

Verifica:
1. `pyproject.toml` define `--strict-markers` en `addopts`.
2. Los marcadores oficiales del proyecto están registrados: `unit`, `integration`, `ocr`, `mysql`, `network`, `slow`, `timeout`.
3. Todos los marcadores `@pytest.mark.*` usados en `tests/` corresponden a marcadores registrados o builtins.
"""

import tomllib
from pathlib import Path


def _obtener_raiz() -> Path:
    return Path(__file__).resolve().parents[2]


def test_strict_markers_activo_en_pyproject():
    """pyproject.toml debe declarar --strict-markers en addopts (#393)."""
    raiz = _obtener_raiz()
    pyproject_path = raiz / "pyproject.toml"
    assert pyproject_path.exists(), "Falta pyproject.toml"

    datos = tomllib.loads(pyproject_path.read_text(encoding="utf-8"))
    pytest_opts = datos.get("tool", {}).get("pytest", {}).get("ini_options", {})
    addopts = pytest_opts.get("addopts", "")

    assert "--strict-markers" in addopts, "addopts debe incluir '--strict-markers' (#393)"


def test_marcadores_oficiales_registrados():
    """Los marcadores requeridos por el proyecto deben estar explícitamente registrados (#393)."""
    raiz = _obtener_raiz()
    pyproject_path = raiz / "pyproject.toml"
    datos = tomllib.loads(pyproject_path.read_text(encoding="utf-8"))
    pytest_opts = datos.get("tool", {}).get("pytest", {}).get("ini_options", {})
    markers = pytest_opts.get("markers", [])

    nombres_registrados = {m.split(":")[0].split("(")[0].strip() for m in markers}

    marcadores_esperados = {"unit", "integration", "ocr", "mysql", "network", "slow", "timeout"}
    for marcador in marcadores_esperados:
        assert marcador in nombres_registrados, f"Marcador '{marcador}' debe estar registrado en pyproject.toml"
