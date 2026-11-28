"""tests/unit/test_recomendar_capacidad_convenida.py — Tests del caso de uso RecomendarCapacidadConvenidaUseCase."""

from pathlib import Path
from unittest.mock import MagicMock

import pytest

from scripts.migrar_facturas_yaml_a_sql import (
    _migrar_facturas_edelap_upp,
    _migrar_liquidaciones_edesur_durax,
)
from src.application.use_cases.recomendar_capacidad_convenida import (
    RecomendarCapacidadConvenidaUseCase,
)
from src.domain.telemetria.entities import NodoUnifilar, Planta
from src.domain.telemetria.exceptions import PlantaNoEncontradaError
from src.domain.telemetria.value_objects import TipoNodoUnifilar


@pytest.fixture
def base_dir():
    return Path(__file__).resolve().parents[2]


def test_recomendar_csc_durax_edesur_t3(base_dir):
    ruta_durax = base_dir / "data" / "Cristal Avellaneda - EDESUR" / "transcripcion.yml"
    if not ruta_durax.exists():
        pytest.skip("#390: data/Cristal Avellaneda - EDESUR/transcripcion.yml no disponible (transicion GitOps)")

    facturas_durax = _migrar_liquidaciones_edesur_durax(ruta_durax)

    mock_repo_facturas = MagicMock()
    mock_repo_facturas.listar_por_planta.return_value = facturas_durax

    mock_repo_org = MagicMock()
    mock_repo_org.obtener_planta_por_id.return_value = Planta(
        id="durax_avellaneda",
        organizacion_id="durax",
        nombre="Durax Avellaneda",
    )
    mock_repo_org.obtener_nodos_unifilar.return_value = [
        NodoUnifilar(
            id="node-acometida-durax",
            planta_id="durax_avellaneda",
            nombre="Acometida MT",
            tipo=TipoNodoUnifilar.ACOMETIDA,
            tension_nominal_v=13200.0,
            distribuidora="edesur",
            esquema_potencia="capacidad_unica",
            capacidad_convenida_kw=848.4,
        )
    ]

    use_case = RecomendarCapacidadConvenidaUseCase(mock_repo_facturas, mock_repo_org)
    resultado = use_case.ejecutar("durax_avellaneda")

    assert resultado.planta_id == "durax_avellaneda"
    assert resultado.distribuidora == "edesur"
    assert resultado.esquema_potencia == "capacidad_unica"
    assert resultado.csc_actual_kw == 848.4
    # Conforme al spec y la solución cerrada (cuantil 1/3), el óptimo cae en ~930 kW
    assert 925.0 <= resultado.csc_recomendada_kw <= 940.0
    assert resultado.ahorro_anual_estimado_ars >= 0.0
    assert resultado.meses_analizados == 12
    assert "Escenario Técnico Sugerido" in resultado.descargo_legal


def test_recomendar_csc_upp_edelap_por_franja(base_dir):
    ruta_upp = base_dir / "data" / "facturas_distribuidora.yml"
    if not ruta_upp.exists():
        pytest.skip("#390: data/facturas_distribuidora.yml no disponible (transicion GitOps)")

    facturas_upp = _migrar_facturas_edelap_upp(ruta_upp)

    mock_repo_facturas = MagicMock()
    mock_repo_facturas.listar_por_planta.return_value = facturas_upp

    mock_repo_org = MagicMock()
    mock_repo_org.obtener_planta_por_id.return_value = Planta(
        id="upp_la_plata",
        organizacion_id="upp",
        nombre="UPP La Plata",
    )
    mock_repo_org.obtener_nodos_unifilar.return_value = [
        NodoUnifilar(
            id="node-acometida-upp",
            planta_id="upp_la_plata",
            nombre="Acometida MT",
            tipo=TipoNodoUnifilar.ACOMETIDA,
            tension_nominal_v=13200.0,
            distribuidora="edelap",
            esquema_potencia="por_franja",
            potencia_contratada_punta_kw=800.0,
            potencia_contratada_fuera_punta_kw=850.0,
        )
    ]

    use_case = RecomendarCapacidadConvenidaUseCase(mock_repo_facturas, mock_repo_org)
    resultado = use_case.ejecutar("upp_la_plata")

    assert resultado.planta_id == "upp_la_plata"
    assert resultado.distribuidora == "edelap"
    assert resultado.esquema_potencia == "por_franja"
    assert resultado.csc_recomendada_punta_kw is not None
    assert resultado.csc_recomendada_fuera_punta_kw is not None
    assert resultado.meses_analizados == 12
    assert "Escenario Técnico Sugerido" in resultado.descargo_legal


def test_recomendar_csc_planta_no_encontrada():
    mock_repo_facturas = MagicMock()
    mock_repo_org = MagicMock()
    mock_repo_org.obtener_planta_por_id.return_value = None

    use_case = RecomendarCapacidadConvenidaUseCase(mock_repo_facturas, mock_repo_org)
    with pytest.raises(PlantaNoEncontradaError):
        use_case.ejecutar("planta-inexistente")


def test_recomendar_csc_sin_facturas():
    mock_repo_facturas = MagicMock()
    mock_repo_facturas.listar_por_planta.return_value = []

    mock_repo_org = MagicMock()
    mock_repo_org.obtener_planta_por_id.return_value = Planta(
        id="planta-sin-facturas",
        organizacion_id="org1",
        nombre="Planta Sin Facturas",
    )
    mock_repo_org.obtener_nodos_unifilar.return_value = [
        NodoUnifilar(
            id="node-acometida",
            planta_id="planta-sin-facturas",
            nombre="Acometida",
            tipo=TipoNodoUnifilar.ACOMETIDA,
            tension_nominal_v=380.0,
            capacidad_convenida_kw=500.0,
        )
    ]

    use_case = RecomendarCapacidadConvenidaUseCase(mock_repo_facturas, mock_repo_org)
    resultado = use_case.ejecutar("planta-sin-facturas")

    assert resultado.csc_actual_kw == 500.0
    assert resultado.csc_recomendada_kw == 500.0
    assert resultado.ahorro_anual_estimado_ars == 0.0
    assert resultado.meses_analizados == 0
