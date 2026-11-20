"""tests/unit/test_archivar_particiones_frias.py

Pruebas unitarias para el script de archivo frío secundario y rotación segura
de particiones MySQL (Issue #240, Pipeline de Archivo Frío).
"""

from datetime import date
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from scripts.archivar_particiones_frias import (
    ErrorIntegridadArchivo,
    archivar_particion,
    calcular_mes_limite,
    contar_filas_particion,
    ejecutar_archivo_frio,
    es_particion_elegible,
    exportar_particion_a_csv_gz,
    filtrar_particiones_archivables,
    main,
)


def test_calcular_mes_limite_mismo_anio():
    assert calcular_mes_limite(date(2026, 11, 20), meses_antiguedad=6) == (2026, 5)
    assert calcular_mes_limite(date(2026, 7, 1), meses_antiguedad=6) == (2026, 1)


def test_calcular_mes_limite_cruzando_anio():
    assert calcular_mes_limite(date(2026, 3, 15), meses_antiguedad=6) == (2025, 9)
    assert calcular_mes_limite(date(2026, 1, 10), meses_antiguedad=6) == (2025, 7)
    assert calcular_mes_limite(date(2026, 6, 1), meses_antiguedad=12) == (2025, 6)


def test_es_particion_elegible():
    # p_futuro nunca es elegible
    assert es_particion_elegible("p_futuro", 2026, 5) is False

    # p_historico siempre es elegible
    assert es_particion_elegible("p_historico", 2026, 5) is True

    # Meses anteriores o iguales al límite son elegibles
    assert es_particion_elegible("p_2026_01", 2026, 5) is True
    assert es_particion_elegible("p_2026_05", 2026, 5) is True
    assert es_particion_elegible("p_2025_12", 2026, 5) is True

    # Meses posteriores al límite están protegidos
    assert es_particion_elegible("p_2026_06", 2026, 5) is False
    assert es_particion_elegible("p_2026_11", 2026, 5) is False
    assert es_particion_elegible("p_2027_01", 2026, 5) is False

    # Nombres que no siguen la convención
    assert es_particion_elegible("tabla_backup", 2026, 5) is False


def test_filtrar_particiones_archivables():
    particiones = [
        {"name": "p_historico", "ordinal_position": 1},
        {"name": "p_2026_01", "ordinal_position": 2},
        {"name": "p_2026_05", "ordinal_position": 3},
        {"name": "p_2026_06", "ordinal_position": 4},
        {"name": "p_2026_11", "ordinal_position": 5},
        {"name": "p_futuro", "ordinal_position": 6},
    ]

    fecha_ref = date(2026, 11, 20)
    elegibles = filtrar_particiones_archivables(particiones, fecha_ref, meses_antiguedad=6)

    nombres = [p["name"] for p in elegibles]
    assert nombres == ["p_historico", "p_2026_01", "p_2026_05"]


def test_contar_filas_particion():
    session = MagicMock()
    session.execute.return_value.scalar.return_value = 42

    filas = contar_filas_particion(session, "telemetry_instantaneous", "p_2026_01")
    assert filas == 42


def test_exportar_particion_a_csv_gz(tmp_path: Path):
    session = MagicMock()
    result_mock = MagicMock()
    result_mock.keys.return_value = ["id", "device_id", "p_activa_W"]
    # Dos chunks de datos y luego fin
    result_mock.fetchmany.side_effect = [
        [(1, "DEV1", 100.5), (2, "DEV1", 102.0)],
        [(3, "DEV2", 205.1)],
        [],
    ]
    session.execute.return_value = result_mock

    ruta_salida = tmp_path / "test_p_2026_01.csv.gz"
    metadatos = exportar_particion_a_csv_gz(session, "telemetry", "p_2026_01", ruta_salida, chunk_size=2)

    assert metadatos["filas_exportadas"] == 3
    assert len(metadatos["sha256"]) == 64
    assert metadatos["tamano_bytes"] > 0
    assert ruta_salida.exists()


def test_archivar_particion_modo_simulacion(tmp_path: Path):
    session = MagicMock()
    with patch("scripts.archivar_particiones_frias.contar_filas_particion", return_value=150):
        res = archivar_particion(
            session=session,
            tabla="telemetry",
            particion="p_2026_01",
            directorio_destino=tmp_path,
            aplicar=False,
        )

    assert res["accion"] == "SIMULACION_EXPORT_Y_DROP"
    assert res["ejecutado"] is False
    assert res["filas"] == 150
    session.execute.assert_not_called()


def test_archivar_particion_exito(tmp_path: Path):
    session = MagicMock()
    with (
        patch("scripts.archivar_particiones_frias.contar_filas_particion", return_value=5),
        patch(
            "scripts.archivar_particiones_frias.exportar_particion_a_csv_gz",
            return_value={"filas_exportadas": 5, "sha256": "abcdef123456", "tamano_bytes": 1024},
        ),
    ):
        res = archivar_particion(
            session=session,
            tabla="telemetry",
            particion="p_2026_01",
            directorio_destino=tmp_path,
            aplicar=True,
        )

    assert res["accion"] == "EXPORTADO_Y_DESMONTADO"
    assert res["ejecutado"] is True
    assert res["filas"] == 5
    manifest = Path(res["manifest"])
    assert manifest.exists()

    # Confirma que se ejecutó el DROP PARTITION y commit
    session.execute.assert_called_once()
    sql_ejecutado = str(session.execute.call_args[0][0])
    assert "DROP PARTITION `p_2026_01`" in sql_ejecutado
    session.commit.assert_called_once()


def test_archivar_particion_falla_integridad_aborta(tmp_path: Path):
    session = MagicMock()
    archivo_falso = tmp_path / "telemetry_p_2026_01.csv.gz"
    archivo_falso.write_text("corrupto")

    with (
        patch("scripts.archivar_particiones_frias.contar_filas_particion", return_value=100),
        patch(
            "scripts.archivar_particiones_frias.exportar_particion_a_csv_gz",
            return_value={"filas_exportadas": 95, "sha256": "badhash", "tamano_bytes": 500},
        ),
    ):
        with pytest.raises(ErrorIntegridadArchivo, match="Fallo de integridad"):
            archivar_particion(
                session=session,
                tabla="telemetry",
                particion="p_2026_01",
                directorio_destino=tmp_path,
                aplicar=True,
            )

    # Nunca se debió ejecutar el DROP
    session.execute.assert_not_called()
    session.commit.assert_not_called()
    # El archivo corrupto debió ser eliminado
    assert not archivo_falso.exists()


def test_ejecutar_archivo_frio_sin_elegibles():
    session = MagicMock()
    with patch("scripts.archivar_particiones_frias.obtener_info_particiones", return_value=[]):
        factory = MagicMock()
        factory.return_value.__enter__.return_value = session

        res = ejecutar_archivo_frio(session_factory=factory, fecha_referencia=date(2026, 11, 20))
        assert res["exito"] is True
        assert len(res["particiones_procesadas"]) == 0
        assert "No se detectaron" in res["mensaje"]


def test_ejecutar_archivo_frio_particion_protegida():
    session = MagicMock()
    factory = MagicMock()
    factory.return_value.__enter__.return_value = session

    # p_2026_10 es reciente al 20 de noviembre de 2026
    res = ejecutar_archivo_frio(
        session_factory=factory,
        particion_especifica="p_2026_10",
        fecha_referencia=date(2026, 11, 20),
        meses_antiguedad=6,
    )
    assert res["exito"] is False
    assert "no es elegible" in res["mensaje"]


def test_main_cli_simulacion():
    factory = MagicMock()
    with patch("scripts.archivar_particiones_frias.ejecutar_archivo_frio") as mock_ejecutar:
        mock_ejecutar.return_value = {
            "exito": True,
            "mensaje": "Simulación exitosa",
            "particiones_procesadas": [{"particion": "p_2026_01", "filas": 10, "accion": "SIMULACION_EXPORT_Y_DROP"}],
        }
        codigo = main(["--dry-run", "--tabla", "telemetry"], session_factory=factory)
        assert codigo == 0
        mock_ejecutar.assert_called_once()
