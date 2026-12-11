"""tests/unit/test_guard_create_all.py — Ningún test arma el esquema desde el ORM (#387)."""

import ast
from pathlib import Path

_TESTS = Path(__file__).resolve().parents[1]


def _lineas_con_create_all(codigo: str) -> list[int]:
    """Líneas que usan `<algo>.create_all`, se llame ahí o se pase como referencia."""
    return [n.lineno for n in ast.walk(ast.parse(codigo)) if isinstance(n, ast.Attribute) and n.attr == "create_all"]


def test_detecta_llamada_y_referencia_pero_no_menciones_en_texto() -> None:
    assert _lineas_con_create_all("Base.metadata.create_all(engine)") == [1]
    assert _lineas_con_create_all("conn.run_sync(Base.metadata.create_all)") == [1]
    assert _lineas_con_create_all('"""reemplaza a Base.metadata.create_all"""  # create_all') == []


def test_ningun_test_usa_create_all() -> None:
    """El SQLite de test se arma con las migraciones: `tests.helpers.esquema.crear_esquema`."""
    usos = [
        f"{ruta.relative_to(_TESTS.parent)}:{linea}"
        for ruta in sorted(_TESTS.rglob("*.py"))
        for linea in _lineas_con_create_all(ruta.read_text(encoding="utf-8"))
    ]
    assert usos == [], f"Usar crear_esquema(engine) de tests/helpers/esquema.py en lugar de create_all: {usos}"
