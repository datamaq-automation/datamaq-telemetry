"""tests/unit/test_guard_mysql_dialecto.py — Compilación de dialecto MySQL y guard de cobertura (#387)."""

import re
from pathlib import Path

from sqlalchemy import BigInteger, Integer
from sqlalchemy.dialects import mysql, sqlite

from src.infrastructure.sqlalchemy.types import UtcDateTime, UtcDateTimeMs

_RAIZ = Path(__file__).resolve().parents[2]
_PATRON_SQL_MYSQL = re.compile(
    r"\b(CONVERT_TZ|UNIX_TIMESTAMP|mysql_insert|PARTITION)\b|dialects\.mysql|mysql\.DATETIME"
)


def test_with_variant_y_utc_datetime_compilan_para_mysql_y_sqlite() -> None:
    pk_tipo = BigInteger().with_variant(Integer, "sqlite")
    assert pk_tipo.compile(dialect=mysql.dialect()) == "BIGINT"
    assert pk_tipo.compile(dialect=sqlite.dialect()) == "INTEGER"

    dt_tipo = UtcDateTime()
    assert str(dt_tipo.compile(dialect=mysql.dialect())).upper() == "DATETIME"
    dt_ms_tipo = UtcDateTimeMs()
    assert "DATETIME(3)" in str(dt_ms_tipo.compile(dialect=mysql.dialect())).upper()


def test_modulos_con_sql_mysql_tienen_suite_mysql_en_integracion() -> None:
    """Todo módulo en src/ con SQL específico de MySQL debe estar cubierto por tests @pytest.mark.mysql (#387)."""
    modulos_mysql: list[str] = []
    for ruta in sorted((_RAIZ / "src").rglob("*.py")):
        texto = ruta.read_text(encoding="utf-8")
        if _PATRON_SQL_MYSQL.search(texto):
            modulos_mysql.append(ruta.stem)

    assert modulos_mysql, "Se esperaba detectar al menos telemetria_repository y types"

    tests_mysql = [
        p.read_text(encoding="utf-8")
        for p in (_RAIZ / "tests" / "integration").rglob("test_*.py")
        if "@pytest.mark.mysql" in p.read_text(encoding="utf-8")
    ]
    assert tests_mysql, "Debe existir al menos una suite marcada con @pytest.mark.mysql"

    contenido_mysql = "\n".join(tests_mysql)
    sin_cobertura = [m for m in modulos_mysql if m != "types" and m not in contenido_mysql]
    assert sin_cobertura == [], f"Módulos con SQL MySQL sin suite @pytest.mark.mysql: {sin_cobertura}"
