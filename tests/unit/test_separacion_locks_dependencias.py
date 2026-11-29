"""tests/unit/test_separacion_locks_dependencias.py — Validación de lockfiles segregados (#384)."""

from __future__ import annotations

import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]


def _extraer_paquetes_y_versiones(ruta_lock: Path) -> dict[str, str]:
    """Parsea un archivo lock generado por pip-compile extrayendo nombre y versión."""
    paquetes: dict[str, str] = {}
    patron = re.compile(r"^([a-zA-Z0-9_\-\[\]]+)==([a-zA-Z0-9_\.\+]+)")

    for linea in ruta_lock.read_text(encoding="utf-8").splitlines():
        linea = linea.strip()
        if not linea or linea.startswith("#"):
            continue
        coincidencia = patron.match(linea)
        if coincidencia:
            nombre = coincidencia.group(1).lower().split("[")[0].replace("_", "-")
            version = coincidencia.group(2)
            paquetes[nombre] = version
    return paquetes


def test_requirements_lock_no_contiene_herramientas_de_testing_ni_linters():
    """Criterio 1 (#384): requirements.lock no contiene pytest, coverage, ruff, pyright ni reportlab."""
    lock_prod = RAIZ / "requirements.lock"
    assert lock_prod.exists(), "Falta requirements.lock"
    paquetes_prod = _extraer_paquetes_y_versiones(lock_prod)

    herramientas_prohibidas_en_prod = {
        "pytest",
        "pytest-asyncio",
        "pytest-cov",
        "pytest-xdist",
        "coverage",
        "ruff",
        "pyright",
        "reportlab",
    }

    encontradas = herramientas_prohibidas_en_prod.intersection(paquetes_prod.keys())
    assert not encontradas, (
        f"requirements.lock no debe incluir herramientas de test/dev (ISO 27001 A.8.19): {encontradas}"
    )


def test_requirements_dev_lock_contiene_herramientas_de_testing():
    """Valida que requirements-dev.lock contenga las herramientas necesarias para la suite."""
    lock_dev = RAIZ / "requirements-dev.lock"
    assert lock_dev.exists(), "Falta requirements-dev.lock"
    paquetes_dev = _extraer_paquetes_y_versiones(lock_dev)

    herramientas_requeridas = {
        "pytest",
        "pytest-asyncio",
        "pytest-cov",
        "pytest-xdist",
        "coverage",
        "ruff",
        "pyright",
        "reportlab",
    }

    for herr in herramientas_requeridas:
        assert herr in paquetes_dev, f"Falta {herr} en requirements-dev.lock"


def test_versiones_compartidas_identicas_entre_ambos_locks():
    """Criterio 2 (#384): las versiones compartidas son idénticas en los dos locks."""
    paquetes_prod = _extraer_paquetes_y_versiones(RAIZ / "requirements.lock")
    paquetes_dev = _extraer_paquetes_y_versiones(RAIZ / "requirements-dev.lock")

    comunes = set(paquetes_prod.keys()).intersection(paquetes_dev.keys())
    assert comunes, "Debe haber dependencias compartidas ancladas por -c requirements.lock"

    discrepancias: list[str] = []
    for pkg in comunes:
        if paquetes_prod[pkg] != paquetes_dev[pkg]:
            discrepancias.append(f"{pkg}: prod={paquetes_prod[pkg]} vs dev={paquetes_dev[pkg]}")

    assert not discrepancias, "Discrepancias en versiones compartidas (#384):\n" + "\n".join(discrepancias)
