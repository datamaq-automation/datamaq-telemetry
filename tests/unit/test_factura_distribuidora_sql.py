"""tests/unit/test_factura_distribuidora_sql.py — Tests de la entidad de dominio FacturaDistribuidora."""

import dataclasses
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path

import pytest

from scripts.migrar_facturas_yaml_a_sql import (
    _migrar_facturas_edelap_upp,
    _migrar_liquidaciones_edesur_durax,
)
from src.domain.telemetria.exceptions import FacturaDesbalanceadaError
from src.domain.telemetria.factura_distribuidora import FacturaDistribuidora


def _crear_factura(**kwargs) -> FacturaDistribuidora:
    defaults = {
        "distribuidora": "edesur",
        "organizacion_id": "durax",
        "planta_id": "durax_avellaneda",
        "acometida_id": "acometida_principal",
        "periodo_facturacion": "2024-01",
        "numero_liquidacion": "LIQ-001",
        "fecha_emision": date(2024, 2, 1),
        "fecha_vencimiento": date(2024, 2, 20),
        "csc_kw": Decimal("848.40"),
        "adquirida_kw": Decimal("848.40"),
        "consumo_kwh_punta": Decimal("10000.00"),
        "consumo_kwh_valle": Decimal("15000.00"),
        "consumo_kwh_resto": Decimal("25000.00"),
        "cargos_potencia_ars": Decimal("500000.00"),
        "cargos_energia_ars": Decimal("1500000.00"),
        "recargo_exceso_ars": Decimal("0.00"),
        "penalizacion_reactiva_ars": Decimal("0.00"),
        "otros_cargos_impuestos_ars": Decimal("420000.00"),
        "total_facturado_ars": Decimal("2420000.00"),
        "metodo_ingesta": "ocr_asistido",
        "archivo_adjunto_hash": "a1b2c3d4",
    }
    defaults.update(kwargs)
    return FacturaDistribuidora(**defaults)


def test_balance_exacto_valido():
    factura = _crear_factura(
        cargos_potencia_ars=Decimal("500000.00"),
        cargos_energia_ars=Decimal("1500000.00"),
        recargo_exceso_ars=Decimal("50000.00"),
        penalizacion_reactiva_ars=Decimal("10000.00"),
        otros_cargos_impuestos_ars=Decimal("400000.00"),
        total_facturado_ars=Decimal("2460000.00"),
    )
    assert factura.total_facturado_ars == Decimal("2460000.00")
    assert factura.id is None
    assert factura.acometida_id == "acometida_principal"


@pytest.mark.parametrize(
    "delta",
    [
        Decimal("0.00"),
        Decimal("0.50"),
        Decimal("-0.50"),
        Decimal("1.00"),
        Decimal("-1.00"),
    ],
)
def test_balance_tolerancia_un_peso(delta: Decimal):
    base_suma = Decimal("2000000.00")
    factura = _crear_factura(
        cargos_potencia_ars=Decimal("500000.00"),
        cargos_energia_ars=Decimal("1500000.00"),
        recargo_exceso_ars=Decimal("0.00"),
        penalizacion_reactiva_ars=Decimal("0.00"),
        otros_cargos_impuestos_ars=Decimal("0.00"),
        total_facturado_ars=base_suma + delta,
    )
    assert factura.total_facturado_ars == base_suma + delta


@pytest.mark.parametrize(
    "delta",
    [
        Decimal("1.01"),
        Decimal("-1.01"),
        Decimal("50.00"),
        Decimal("-500.00"),
    ],
)
def test_balance_rechaza_desbalance_mayor_un_peso(delta: Decimal):
    base_suma = Decimal("2000000.00")
    total_con_error = base_suma + delta

    with pytest.raises(FacturaDesbalanceadaError) as exc_info:
        _crear_factura(
            cargos_potencia_ars=Decimal("500000.00"),
            cargos_energia_ars=Decimal("1500000.00"),
            recargo_exceso_ars=Decimal("0.00"),
            penalizacion_reactiva_ars=Decimal("0.00"),
            otros_cargos_impuestos_ars=Decimal("0.00"),
            total_facturado_ars=total_con_error,
        )

    err = exc_info.value
    assert err.diferencia is not None
    assert abs(err.diferencia - abs(delta)) < Decimal("0.001")
    assert "desbalanceada" in str(err).lower()
    assert str(total_con_error) in str(err)


def test_valores_por_defecto_e_inmutabilidad():
    factura = FacturaDistribuidora(
        distribuidora="edesur",
        organizacion_id="durax",
        planta_id="durax_avellaneda",
        acometida_id="acometida_principal",
        periodo_facturacion="2024-01",
        csc_kw=Decimal("500.00"),
        adquirida_kw=Decimal("500.00"),
        cargos_potencia_ars=Decimal("100.00"),
        cargos_energia_ars=Decimal("100.00"),
        recargo_exceso_ars=Decimal("0.00"),
        otros_cargos_impuestos_ars=Decimal("0.00"),
        total_facturado_ars=Decimal("200.00"),
        metodo_ingesta="manual",
    )
    assert factura.id is None
    assert factura.numero_liquidacion is None
    assert factura.fecha_emision is None
    assert factura.fecha_vencimiento is None
    assert factura.consumo_kwh_punta == Decimal("0.00")
    assert factura.consumo_kwh_valle == Decimal("0.00")
    assert factura.consumo_kwh_resto == Decimal("0.00")
    assert factura.penalizacion_reactiva_ars == Decimal("0.00")
    assert factura.archivo_adjunto_hash is None
    assert isinstance(factura.creado_en, datetime)
    assert factura.creado_en.tzinfo == timezone.utc

    with pytest.raises(dataclasses.FrozenInstanceError):
        factura.total_facturado_ars = Decimal("300.00")  # type: ignore


def test_facturas_reales_durax_y_upp_balancean():
    base_dir = Path(__file__).resolve().parents[2]
    ruta_upp = base_dir / "data" / "facturas_distribuidora.yml"
    ruta_durax = base_dir / "data" / "Cristal Avellaneda - EDESUR" / "transcripcion.yml"

    if ruta_upp.exists():
        facturas_upp = _migrar_facturas_edelap_upp(ruta_upp)
        assert len(facturas_upp) == 12
        for f in facturas_upp:
            assert f.distribuidora == "edelap"
            assert f.organizacion_id == "upp"
            assert f.planta_id == "upp_la_plata"
            assert f.acometida_id == "acometida_principal"

    if ruta_durax.exists():
        facturas_durax = _migrar_liquidaciones_edesur_durax(ruta_durax)
        assert len(facturas_durax) == 12
        for f in facturas_durax:
            assert f.distribuidora == "edesur"
            assert f.organizacion_id == "durax"
            assert f.planta_id == "durax_avellaneda"
            assert f.acometida_id == "acometida_principal"
