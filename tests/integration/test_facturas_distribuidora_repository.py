"""tests/integration/test_facturas_distribuidora_repository.py — Tests del repositorio MySQLFacturasDistribuidoraRepository."""

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from src.domain.telemetria.factura_distribuidora import FacturaDistribuidora
from src.infrastructure.sqlalchemy.models import Base
from src.infrastructure.sqlalchemy.repositories.facturas_distribuidora_repository import (
    MySQLFacturasDistribuidoraRepository,
)


@pytest.fixture
def session():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    with Session() as session:
        yield session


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
        "archivo_adjunto_hash": "hash123",
    }
    defaults.update(kwargs)
    return FacturaDistribuidora(**defaults)


def test_guardar_nueva_factura_y_obtener(session):
    repo = MySQLFacturasDistribuidoraRepository(session)
    factura = _crear_factura()

    guardada = repo.guardar(factura)
    assert guardada.id is not None
    assert guardada.distribuidora == "edesur"
    assert guardada.periodo_facturacion == "2024-01"

    recuperada = repo.obtener_por_planta_y_periodo("durax_avellaneda", "2024-01")
    assert recuperada is not None
    assert recuperada.id == guardada.id
    assert recuperada.organizacion_id == "durax"
    assert recuperada.planta_id == "durax_avellaneda"
    assert recuperada.acometida_id == "acometida_principal"
    assert recuperada.total_facturado_ars == Decimal("2420000.00")
    assert recuperada.csc_kw == Decimal("848.40")
    assert recuperada.cargos_energia_ars == Decimal("1500000.00")
    assert recuperada.archivo_adjunto_hash == "hash123"


def test_guardar_actualiza_existente_idempotente(session):
    repo = MySQLFacturasDistribuidoraRepository(session)
    factura_1 = _crear_factura(
        periodo_facturacion="2024-05",
        cargos_potencia_ars=Decimal("500000.00"),
        cargos_energia_ars=Decimal("1500000.00"),
        recargo_exceso_ars=Decimal("0.00"),
        otros_cargos_impuestos_ars=Decimal("0.00"),
        total_facturado_ars=Decimal("2000000.00"),
    )
    guardada_1 = repo.guardar(factura_1)
    original_id = guardada_1.id

    # Actualizamos valores (ej. recotización o nuevo OCR)
    factura_2 = _crear_factura(
        periodo_facturacion="2024-05",
        cargos_potencia_ars=Decimal("600000.00"),
        cargos_energia_ars=Decimal("1600000.00"),
        recargo_exceso_ars=Decimal("0.00"),
        otros_cargos_impuestos_ars=Decimal("0.00"),
        total_facturado_ars=Decimal("2200000.00"),
    )
    guardada_2 = repo.guardar(factura_2)

    assert guardada_2.id == original_id
    assert guardada_2.total_facturado_ars == Decimal("2200000.00")

    recuperada = repo.obtener_por_planta_y_periodo("durax_avellaneda", "2024-05")
    assert recuperada is not None
    assert recuperada.id == original_id
    assert recuperada.total_facturado_ars == Decimal("2200000.00")
    assert recuperada.cargos_energia_ars == Decimal("1600000.00")


def test_obtener_por_planta_y_periodo_inexistente(session):
    repo = MySQLFacturasDistribuidoraRepository(session)
    res = repo.obtener_por_planta_y_periodo("planta_fantasma", "2099-01")
    assert res is None


def test_obtener_por_planta_y_periodo_distintas_acometidas(session):
    repo = MySQLFacturasDistribuidoraRepository(session)
    f_principal = _crear_factura(
        acometida_id="acometida_principal",
        periodo_facturacion="2024-06",
        total_facturado_ars=Decimal("2000000.00"),
        cargos_energia_ars=Decimal("1500000.00"),
        cargos_potencia_ars=Decimal("500000.00"),
        recargo_exceso_ars=Decimal("0.00"),
        otros_cargos_impuestos_ars=Decimal("0.00"),
    )
    f_secundaria = _crear_factura(
        acometida_id="acometida_secundaria",
        periodo_facturacion="2024-06",
        total_facturado_ars=Decimal("1000000.00"),
        cargos_energia_ars=Decimal("800000.00"),
        cargos_potencia_ars=Decimal("200000.00"),
        recargo_exceso_ars=Decimal("0.00"),
        otros_cargos_impuestos_ars=Decimal("0.00"),
    )
    repo.guardar(f_principal)
    repo.guardar(f_secundaria)

    rec_principal = repo.obtener_por_planta_y_periodo("durax_avellaneda", "2024-06", acometida_id="acometida_principal")
    rec_secundaria = repo.obtener_por_planta_y_periodo(
        "durax_avellaneda", "2024-06", acometida_id="acometida_secundaria"
    )

    assert rec_principal is not None and rec_principal.total_facturado_ars == Decimal("2000000.00")
    assert rec_secundaria is not None and rec_secundaria.total_facturado_ars == Decimal("1000000.00")


def test_listar_por_planta_orden_descendente_y_filtro(session):
    repo = MySQLFacturasDistribuidoraRepository(session)
    periodos = ["2024-01", "2024-03", "2024-02"]
    for p in periodos:
        repo.guardar(
            _crear_factura(
                planta_id="planta_alfa",
                periodo_facturacion=p,
                total_facturado_ars=Decimal("2000000.00"),
                cargos_energia_ars=Decimal("1500000.00"),
                cargos_potencia_ars=Decimal("500000.00"),
                recargo_exceso_ars=Decimal("0.00"),
                otros_cargos_impuestos_ars=Decimal("0.00"),
            )
        )

    repo.guardar(
        _crear_factura(
            planta_id="planta_beta",
            periodo_facturacion="2024-01",
            total_facturado_ars=Decimal("2000000.00"),
            cargos_energia_ars=Decimal("1500000.00"),
            cargos_potencia_ars=Decimal("500000.00"),
            recargo_exceso_ars=Decimal("0.00"),
            otros_cargos_impuestos_ars=Decimal("0.00"),
        )
    )

    lista_alfa = repo.listar_por_planta("planta_alfa")
    assert len(lista_alfa) == 3
    assert [f.periodo_facturacion for f in lista_alfa] == ["2024-03", "2024-02", "2024-01"]

    lista_beta = repo.listar_por_planta("planta_beta")
    assert len(lista_beta) == 1
    assert lista_beta[0].planta_id == "planta_beta"

    lista_vacia = repo.listar_por_planta("planta_inexistente")
    assert lista_vacia == []
