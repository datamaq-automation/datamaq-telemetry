"""tests/unit/test_mantenimiento_particiones.py

Pruebas unitarias para el script de mantenimiento preventivo de particiones
mensuales en MySQL (Issue #240, Etapa 3).
"""

from datetime import date
from unittest.mock import MagicMock

from scripts.mantenimiento_particiones import (
    ejecutar_mantenimiento,
    evaluar_necesidad_particiones,
    main,
    siguiente_mes,
)


def test_siguiente_mes_transiciones():
    assert siguiente_mes(2026, 1) == (2026, 2)
    assert siguiente_mes(2026, 11) == (2026, 12)
    assert siguiente_mes(2026, 12) == (2027, 1)


def test_evaluar_necesidad_particiones_requiere_reorganizacion():
    # Particiones configuradas hasta 2026_12 (corte: 2027-01-01)
    particiones = [
        {"name": "p_historico", "description": "739982", "ordinal_position": 1},
        {"name": "p_2026_11", "description": "740316", "ordinal_position": 2},
        {"name": "p_2026_12", "description": "740347", "ordinal_position": 3},
        {"name": "p_futuro", "description": "MAXVALUE", "ordinal_position": 4},
    ]

    # Al 15 de Noviembre de 2026, restan 47 días para alcanzar 2027-01-01 (< 60 días umbral)
    fecha_ref = date(2026, 11, 15)
    necesita, dias_restantes, nuevas, sql_ddl = evaluar_necesidad_particiones(
        particiones, fecha_referencia=fecha_ref, dias_umbral=60, meses_crear=3
    )

    assert necesita is True
    assert dias_restantes == 47
    assert len(nuevas) == 3
    assert nuevas[0] == ("p_2027_01", "2027-02-01")
    assert nuevas[1] == ("p_2027_02", "2027-03-01")
    assert nuevas[2] == ("p_2027_03", "2027-04-01")

    assert sql_ddl is not None
    assert "ALTER TABLE telemetry_instantaneous REORGANIZE PARTITION p_futuro INTO (" in sql_ddl
    assert "PARTITION p_2027_01 VALUES LESS THAN (TO_DAYS('2027-02-01'))" in sql_ddl
    assert "PARTITION p_2027_02 VALUES LESS THAN (TO_DAYS('2027-03-01'))" in sql_ddl
    assert "PARTITION p_2027_03 VALUES LESS THAN (TO_DAYS('2027-04-01'))" in sql_ddl
    assert "PARTITION p_futuro VALUES LESS THAN MAXVALUE" in sql_ddl


def test_evaluar_necesidad_particiones_al_dia():
    # Particiones configuradas hasta 2027_06 (corte: 2027-07-01)
    particiones = [
        {"name": "p_2026_12", "description": "740347", "ordinal_position": 1},
        {"name": "p_2027_06", "description": None, "ordinal_position": 2},  # Parsed from name
        {"name": "p_futuro", "description": "MAXVALUE", "ordinal_position": 3},
    ]

    # Al 15 de Noviembre de 2026, restan más de 200 días para alcanzar 2027-07-01 (>= 60)
    fecha_ref = date(2026, 11, 15)
    necesita, dias_restantes, nuevas, sql_ddl = evaluar_necesidad_particiones(
        particiones, fecha_referencia=fecha_ref, dias_umbral=60
    )

    assert necesita is False
    assert dias_restantes > 60
    assert nuevas == []
    assert sql_ddl is None


def test_evaluar_necesidad_particiones_sin_particiones_regulares():
    necesita, dias_restantes, nuevas, sql_ddl = evaluar_necesidad_particiones([])
    assert necesita is False
    assert dias_restantes == 0
    assert nuevas == []
    assert sql_ddl is None


def test_ejecutar_mantenimiento_dialecto_no_mysql():
    session_mock = MagicMock()
    session_mock.__enter__.return_value = session_mock
    session_mock.get_bind().dialect.name = "sqlite"

    resultado = ejecutar_mantenimiento(session_factory=lambda: session_mock)
    assert resultado["dialecto"] == "sqlite"
    assert resultado["ejecutado"] is False
    assert "no requiere particionamiento" in resultado["mensaje"]
    session_mock.execute.assert_not_called()


def test_ejecutar_mantenimiento_dry_run_y_aplicar():
    # 1. Simulación (dry-run): no debe ejecutar DDL en BD
    session_mock = MagicMock()
    session_mock.__enter__.return_value = session_mock
    session_mock.get_bind().dialect.name = "mysql"
    # Mocking information_schema query
    session_mock.execute.return_value.fetchall.return_value = [
        ("p_2026_12", "740347", 1),
        ("p_futuro", "MAXVALUE", 2),
    ]

    res_dry = ejecutar_mantenimiento(
        session_factory=lambda: session_mock,
        aplicar=False,
        fecha_referencia=date(2026, 11, 15),
    )
    assert res_dry["necesita_reorganizacion"] is True
    assert res_dry["ejecutado"] is False
    assert "[SIMULACIÓN]" in res_dry["mensaje"]
    # Verify commit was not called
    session_mock.commit.assert_not_called()

    # 2. Aplicar: debe ejecutar DDL y commitear
    session_mock_aplicar = MagicMock()
    session_mock_aplicar.__enter__.return_value = session_mock_aplicar
    session_mock_aplicar.get_bind().dialect.name = "mysql"
    session_mock_aplicar.execute.return_value.fetchall.return_value = [
        ("p_2026_12", "740347", 1),
        ("p_futuro", "MAXVALUE", 2),
    ]

    res_aplico = ejecutar_mantenimiento(
        session_factory=lambda: session_mock_aplicar,
        aplicar=True,
        fecha_referencia=date(2026, 11, 15),
    )
    assert res_aplico["necesita_reorganizacion"] is True
    assert res_aplico["ejecutado"] is True
    assert "reorganizada con éxito" in res_aplico["mensaje"]
    session_mock_aplicar.commit.assert_called_once()


def test_cli_main_dry_run(capsys):
    session_mock = MagicMock()
    session_mock.__enter__.return_value = session_mock
    session_mock.get_bind().dialect.name = "mysql"
    session_mock.execute.return_value.fetchall.return_value = [
        ("p_2026_12", "740347", 1),
        ("p_futuro", "MAXVALUE", 2),
    ]

    ret = main(["--dry-run", "--dias-umbral", "60"], session_factory=lambda: session_mock)
    assert ret == 0
    captured = capsys.readouterr()
    assert "[SIMULACIÓN]" in captured.out
    assert "ALTER TABLE telemetry_instantaneous REORGANIZE PARTITION" in captured.out


def test_cli_main_con_archivar_frias(capsys):
    session_mock = MagicMock()
    session_mock.__enter__.return_value = session_mock
    session_mock.get_bind().dialect.name = "mysql"
    session_mock.execute.return_value.fetchall.return_value = [
        ("p_2026_12", "740347", 1),
        ("p_futuro", "MAXVALUE", 2),
    ]

    from unittest.mock import patch

    with patch("scripts.archivar_particiones_frias.ejecutar_archivo_frio") as mock_archivo:
        mock_archivo.return_value = {
            "exito": True,
            "mensaje": "1 partición procesada",
            "particiones_procesadas": [{"particion": "p_2026_01", "filas": 50, "accion": "SIMULACION_EXPORT_Y_DROP"}],
        }
        ret = main(["--dry-run", "--archivar-frias"], session_factory=lambda: session_mock)
        assert ret == 0
        mock_archivo.assert_called_once()
        captured = capsys.readouterr()
        assert "[Archivo Frío]" in captured.out
        assert "p_2026_01" in captured.out
