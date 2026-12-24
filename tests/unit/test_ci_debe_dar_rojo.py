"""tests/unit/test_ci_debe_dar_rojo.py — Prueba del CI en paralelo: falla a propósito. No se mergea."""

import os


def test_falla_a_proposito_en_github() -> None:
    assert os.environ.get("GITHUB_ACTIONS") != "true", "falla a propósito: el check obligatorio tiene que dar rojo"
