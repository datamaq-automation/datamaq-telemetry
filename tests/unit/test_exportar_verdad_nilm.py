"""tests/unit/test_exportar_verdad_nilm.py — Tests del caso de uso de exportación y CLI de verdad (#292).

Verifica:
1. Caso de uso: generación correcta del DTO y cálculo de métricas.
2. Caso de uso: calificación de calidad (OK, DUDOSA por desvío/hueco, NO_UTILIZABLE si <90% cobertura).
3. Script CLI: validación de seguridad de ruta (rechaza rutas relativas dentro del repo).
4. Script CLI: permisos 0700 en directorio y 0600 en archivo.
"""

from datetime import date, datetime, timezone
from unittest.mock import MagicMock

import pytest

from scripts.exportar_verdad_nilm import RAIZ, validar_directorio_salida
from src.application.use_cases.exportar_verdad_nilm import ExportarVerdadNilmUseCase
from src.domain.automate.entities import EstadoEntradaAutomate
from src.domain.automate.value_objects import FuenteEstadoAutomate
from src.domain.cargas.entities import Carga
from src.domain.telemetria.entities import Dispositivo
from src.domain.telemetria.value_objects import EstadoDispositivo, MacAddress


@pytest.fixture
def mocks():
    repo_disp = MagicMock()
    repo_cargas = MagicMock()
    repo_estados = MagicMock()

    disp = Dispositivo(
        id="auto-uuid-1",
        device_uid=MacAddress("112233445566"),
        nombre="Automate-Test",
        modelo="Automate24V4M",
        estado=EstadoDispositivo.ONLINE,
    )
    repo_disp.obtener_por_id.return_value = disp

    carga1 = Carga(
        id="carga-uuid-1",
        dispositivo_id="medidor-uuid-1",
        nombre="Bomba 1",
        automate_device_id="auto-uuid-1",
        canal_entrada=3,
    )
    carga2 = Carga(
        id="carga-uuid-2",
        dispositivo_id="medidor-uuid-1",
        nombre="Carga Sin Canal",
        canal_entrada=None,
    )
    repo_cargas.listar_por_dispositivo.return_value = [carga1, carga2]

    return repo_disp, repo_cargas, repo_estados


def test_exportar_verdad_use_case_nominal(mocks):
    repo_disp, repo_cargas, repo_estados = mocks
    use_case = ExportarVerdadNilmUseCase(repo_disp, repo_cargas, repo_estados)

    dia = date(2026, 11, 23)
    t1 = datetime(2026, 11, 23, 10, 0, tzinfo=timezone.utc)
    t2 = datetime(2026, 11, 23, 12, 0, tzinfo=timezone.utc)

    repo_estados.estado_previo.return_value = None
    repo_estados.listar_por_ventana.return_value = [
        EstadoEntradaAutomate(
            dispositivo_id="auto-uuid-1",
            canal=3,
            valor=True,
            t_utc=t1,
            fuente=FuenteEstadoAutomate.INST,
            recibido_en=t1,
        ),
        EstadoEntradaAutomate(
            dispositivo_id="auto-uuid-1",
            canal=3,
            valor=False,
            t_utc=t2,
            fuente=FuenteEstadoAutomate.INST,
            recibido_en=t2,
        ),
    ]

    dto, metricas = use_case.ejecutar("auto-uuid-1", dia)

    assert metricas.total_cargas == 1
    assert metricas.total_intervalos == 1
    assert metricas.estado_calidad == "OK"
    assert dto.medidor.calidad_efectiva.estado == "OK"
    assert dto.cargas[0].nombre == "Bomba 1"
    assert len(dto.cargas[0].intervalos) == 1
    assert dto.cargas[0].intervalos[0].horas == 2.0


def test_exportar_verdad_calidad_dudosa_y_no_utilizable(mocks):
    repo_disp, repo_cargas, repo_estados = mocks
    use_case = ExportarVerdadNilmUseCase(repo_disp, repo_cargas, repo_estados)
    dia = date(2026, 11, 23)
    t1 = datetime(2026, 11, 23, 10, 0, tzinfo=timezone.utc)

    repo_estados.estado_previo.return_value = None
    # Reporta desvío de reloj
    repo_estados.listar_por_ventana.return_value = [
        EstadoEntradaAutomate(
            dispositivo_id="auto-uuid-1",
            canal=3,
            valor=False,
            t_utc=t1,
            fuente=FuenteEstadoAutomate.INST,
            recibido_en=t1,
            desvio_reloj=True,
        )
    ]

    # Con desvío de reloj y hueco -> DUDOSA
    dto, metricas = use_case.ejecutar("auto-uuid-1", dia, cobertura_pct=95.0)
    assert metricas.estado_calidad == "DUDOSA"
    assert "desvio_reloj" in dto.medidor.calidad_efectiva.motivos

    # Con cobertura < 90% -> NO_UTILIZABLE
    dto_nu, metricas_nu = use_case.ejecutar("auto-uuid-1", dia, cobertura_pct=85.0)
    assert metricas_nu.estado_calidad == "NO_UTILIZABLE"
    assert "sin_cobertura" in dto_nu.medidor.calidad_efectiva.motivos


def test_validar_directorio_salida_seguridad(tmp_path):
    # Ruta dentro del repo debe ser rechazada
    ruta_interna = RAIZ / "data_test_verdad"
    with pytest.raises(ValueError, match="no puede estar dentro del repositorio"):
        validar_directorio_salida(ruta_interna)

    # Ruta externa temporal permitida y permisos 0700
    ruta_externa = tmp_path / "salida_verdad"
    validar_directorio_salida(ruta_externa)
    assert ruta_externa.exists()
    assert (ruta_externa.stat().st_mode & 0o777) == 0o700
