"""tests/unit/test_calcular_sec_hibrido.py — Tests del caso de uso de cálculo de SEC híbrido."""

from datetime import datetime, timezone
from unittest.mock import MagicMock

import pytest

from src.application.use_cases.calcular_sec_hibrido import CalcularSecHibridoUseCase
from src.domain.produccion.entities import (
    ConfiguracionMedicionMaquina,
    ModoMedicion,
)
from src.domain.produccion.ports import RepositorioVariablesProcesoPort


@pytest.fixture
def repo_proceso() -> MagicMock:
    return MagicMock(spec=RepositorioVariablesProcesoPort)


@pytest.fixture
def use_case(repo_proceso: MagicMock) -> CalcularSecHibridoUseCase:
    return CalcularSecHibridoUseCase(repo_proceso)


def test_calcular_sec_hibrido_con_config_dedicada_en_repo(use_case: CalcularSecHibridoUseCase, repo_proceso: MagicMock):
    config = ConfiguracionMedicionMaquina(
        maquina_id="iny-01",
        nombre="Inyectora 1",
        potencia_nominal_kw=45.0,
        nodo_alimentacion="CCM-01",
        dispositivo_medidor_id="dev-medidor-1",
    )
    repo_proceso.obtener_configuracion.return_value = config

    t0 = datetime(2026, 11, 1, 0, 0, tzinfo=timezone.utc)
    t1 = datetime(2026, 11, 2, 0, 0, tzinfo=timezone.utc)

    resultado = use_case.ejecutar(
        maquina_id="iny-01",
        periodo_inicio=t0,
        periodo_fin=t1,
        energia_kwh=100.0,
        unidades_produccion=200.0,
        horas_activas_proceso=10.0,
        potencia_media_kw=8.0,
    )

    assert resultado.modo_medicion == ModoMedicion.DEDICADA_SECCIONAL
    assert resultado.sec_kwh_por_unidad == 0.5
    assert resultado.energia_productiva_kwh == 80.0
    assert resultado.energia_no_productiva_kwh == 20.0
    assert resultado.ratio_desperdicio_pct == 20.0


def test_calcular_sec_hibrido_sin_config_repo_usa_fallback(
    use_case: CalcularSecHibridoUseCase, repo_proceso: MagicMock
):
    repo_proceso.obtener_configuracion.return_value = None

    fallback = ConfiguracionMedicionMaquina(
        maquina_id="horno-02",
        nombre="Horno 2",
        potencia_nominal_kw=30.0,
        nodo_alimentacion="TGBT-1",
        dispositivo_medidor_id=None,
    )

    t0 = datetime(2026, 11, 1, 0, 0, tzinfo=timezone.utc)
    t1 = datetime(2026, 11, 2, 0, 0, tzinfo=timezone.utc)

    resultado = use_case.ejecutar(
        maquina_id="horno-02",
        periodo_inicio=t0,
        periodo_fin=t1,
        energia_kwh=150.0,
        unidades_produccion=50.0,
        horas_activas_proceso=5.0,
        config_fallback=fallback,
    )

    assert resultado.modo_medicion == ModoMedicion.AGREGADA_TGBT
    assert resultado.sec_kwh_por_unidad == 2.25  # (30 kW * 0.75 * 5h) / 50 un = 112.5 / 50 = 2.25
    assert resultado.energia_productiva_kwh == 112.5


def test_calcular_sec_hibrido_sin_config_repo_ni_fallback_usa_default(
    use_case: CalcularSecHibridoUseCase, repo_proceso: MagicMock
):
    repo_proceso.obtener_configuracion.return_value = None

    t0 = datetime(2026, 11, 1, 0, 0, tzinfo=timezone.utc)
    t1 = datetime(2026, 11, 2, 0, 0, tzinfo=timezone.utc)

    resultado = use_case.ejecutar(
        maquina_id="maquina-x",
        periodo_inicio=t0,
        periodo_fin=t1,
        energia_kwh=80.0,
        unidades_produccion=40.0,
        horas_activas_proceso=4.0,
    )

    assert resultado.modo_medicion == ModoMedicion.AGREGADA_TGBT
    assert resultado.sec_kwh_por_unidad == 1.125  # (15 kW nominal default * 0.75 * 4h) / 40 un = 45 / 40 = 1.125
    assert resultado.energia_productiva_kwh == 45.0


def test_calcular_sec_hibrido_division_por_cero_unidades(use_case: CalcularSecHibridoUseCase, repo_proceso: MagicMock):
    repo_proceso.obtener_configuracion.return_value = None

    t0 = datetime(2026, 11, 1, 0, 0, tzinfo=timezone.utc)
    t1 = datetime(2026, 11, 2, 0, 0, tzinfo=timezone.utc)

    resultado = use_case.ejecutar(
        maquina_id="maquina-zero",
        periodo_inicio=t0,
        periodo_fin=t1,
        energia_kwh=50.0,
        unidades_produccion=0.0,
        horas_activas_proceso=3.0,
    )

    assert resultado.sec_kwh_por_unidad is None


def test_calcular_sec_hibrido_horas_proceso_cero_dedicada_sin_potencia_media(
    use_case: CalcularSecHibridoUseCase, repo_proceso: MagicMock
):
    config = ConfiguracionMedicionMaquina(
        maquina_id="maquina-ded",
        nombre="Dedicada Parada",
        potencia_nominal_kw=20.0,
        nodo_alimentacion="CCM",
        dispositivo_medidor_id="dev-1",
    )
    repo_proceso.obtener_configuracion.return_value = config

    t0 = datetime(2026, 11, 1, 0, 0, tzinfo=timezone.utc)
    t1 = datetime(2026, 11, 2, 0, 0, tzinfo=timezone.utc)

    resultado = use_case.ejecutar(
        maquina_id="maquina-ded",
        periodo_inicio=t0,
        periodo_fin=t1,
        energia_kwh=10.0,
        unidades_produccion=10.0,
        horas_activas_proceso=0.0,
        potencia_media_kw=None,
    )

    assert resultado.energia_productiva_kwh == 0.0
    assert resultado.energia_no_productiva_kwh == 10.0
    assert resultado.ratio_desperdicio_pct == 100.0


def test_calcular_sec_hibrido_energia_cero(use_case: CalcularSecHibridoUseCase, repo_proceso: MagicMock):
    repo_proceso.obtener_configuracion.return_value = None

    t0 = datetime(2026, 11, 1, 0, 0, tzinfo=timezone.utc)
    t1 = datetime(2026, 11, 2, 0, 0, tzinfo=timezone.utc)

    resultado = use_case.ejecutar(
        maquina_id="maquina-idle",
        periodo_inicio=t0,
        periodo_fin=t1,
        energia_kwh=0.0,
        unidades_produccion=0.0,
        horas_activas_proceso=0.0,
    )

    assert resultado.sec_kwh_por_unidad is None
    assert resultado.ratio_desperdicio_pct == 0.0
    assert resultado.energia_total_kwh == 0.0
