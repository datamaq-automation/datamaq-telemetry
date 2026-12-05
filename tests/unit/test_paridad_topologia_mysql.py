"""tests/unit/test_paridad_topologia_mysql.py

Pruebas unitarias de paridad completa YAML ↔ MySQL para diagrama unifilar,
dispositivos y normalización de slug (#416).
"""

from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from src.application.dtos.activo_unifilar_dto import CrearActivoUnifilarDTO
from src.application.mappers.activo_unifilar_mapper import ActivoUnifilarMapper
from src.domain.telemetria.entities import (
    ActivoUnifilar,
)
from src.domain.telemetria.value_objects import (
    InterruptorCabecera,
    MetadatosPlaca,
    TipoActivoUnifilar,
    TipoNodoUnifilar,
)
from src.infrastructure.sqlalchemy.models import (
    DeviceModel,
    FacilityModel,
    OrganizationModel,
)
from src.infrastructure.sqlalchemy.repositories.activos_unifilar_repository import (
    MySQLActivosUnifilarRepository,
)
from src.infrastructure.sqlalchemy.repositories.dispositivos_repository import (
    MySQLDispositivosRepository,
)
from src.infrastructure.sqlalchemy.repositories.organizaciones_telemetria_repository import (
    MySQLOrganizacionesTelemetriaRepository,
)
from tests.helpers.esquema import crear_esquema


@pytest.fixture
def session() -> Session:
    engine = create_engine("sqlite:///:memory:")
    with engine.connect() as conn:
        conn.exec_driver_sql("PRAGMA foreign_keys = ON")
    crear_esquema(engine)
    with Session(engine) as sess:
        org = OrganizationModel(id="org-test-1", nombre="Org Test")
        fac = FacilityModel(
            id="fac-test-1",
            organization_id="org-test-1",
            name="Planta Constitución Sur",
        )
        dev = DeviceModel(
            id="dev-test-1",
            facility_id="fac-test-1",
            device_uid="AABBCCDDEEFF",
            medidor_id=0,
            name="Medidor Cabecera",
            model="SmartPlus",
            tension_nominal_v=380.0,
        )
        sess.add_all([org, fac, dev])
        sess.commit()
        yield sess


def test_activo_unifilar_repository_persiste_y_recupera_campos_completos(session: Session) -> None:
    repo = MySQLActivosUnifilarRepository(session)
    ic = InterruptorCabecera(tag="Q1", tipo="caja_moldeada", in_a=630.0, icu_ka=36.0, estado="cerrado")
    mp = MetadatosPlaca(potencia_nominal_kva=500.0, relacion_tension_kv="13.2/0.4", cable_seccion="3x185+95")

    activo = ActivoUnifilar(
        id="act-acometida-1",
        planta_id="fac-test-1",
        nombre="Acometida MT Edesur",
        tipo=TipoActivoUnifilar.ACOMETIDA,
        tension_nominal_v=13200.0,
        parent_id=None,
        device_id="dev-test-1",
        potencia_nominal_kw=400.0,
        capacidad_nominal_kva=500.0,
        categoria_uso="suministro",
        uso_significativo=True,
        posicion_x=10.0,
        posicion_y=20.0,
        ancho=100.0,
        alto=50.0,
        orden=1,
        potencia_contratada_punta_kw=350.0,
        potencia_contratada_fuera_punta_kw=400.0,
        capacidad_convenida_kw=400.0,
        esquema_potencia="POR_FRANJA",
        categoria_tarifaria="T3",
        distribuidora="edesur",
        penalizacion_reactiva_aplica=True,
        interruptor_cabecera=ic,
        metadatos_placa=mp,
        fuente_dato="factura",
        notas_metrologicas="Medición indirecta TI",
        orientacion="horizontal",
        es_pasante=False,
    )

    guardado = repo.guardar(activo)
    session.commit()

    assert guardado.id == "act-acometida-1"
    assert guardado.tipo == TipoActivoUnifilar.ACOMETIDA
    assert guardado.tension_nominal_v == 13200.0
    assert guardado.potencia_contratada_punta_kw == 350.0
    assert guardado.distribuidora == "edesur"
    assert guardado.interruptor_cabecera is not None
    assert guardado.interruptor_cabecera.tag == "Q1"
    assert guardado.interruptor_cabecera.in_a == 630.0
    assert guardado.metadatos_placa is not None
    assert guardado.metadatos_placa.potencia_nominal_kva == 500.0
    assert guardado.orientacion == "horizontal"

    # Recuperar por ID
    recuperado = repo.obtener_por_id("act-acometida-1")
    assert recuperado is not None
    assert recuperado.nombre == "Acometida MT Edesur"
    assert recuperado.tipo == TipoActivoUnifilar.ACOMETIDA
    assert recuperado.interruptor_cabecera == ic
    assert recuperado.metadatos_placa == mp


def test_organizaciones_telemetria_repository_slug_y_nodos_acometida(session: Session) -> None:
    repo_activos = MySQLActivosUnifilarRepository(session)
    ic = InterruptorCabecera(tag="Q0", tipo="seccionador", in_a=100.0)
    activo = ActivoUnifilar(
        id="act-1",
        planta_id="fac-test-1",
        nombre="Cabecera",
        tipo=TipoActivoUnifilar.ACOMETIDA,
        tension_nominal_v=380.0,
        potencia_contratada_punta_kw=200.0,
        categoria_tarifaria="T2",
        distribuidora="edenor",
        interruptor_cabecera=ic,
        orientacion="vertical",
        es_pasante=True,
    )
    repo_activos.guardar(activo)
    session.commit()

    repo_org = MySQLOrganizacionesTelemetriaRepository(session)

    # Verificar normalización del slug de la planta (sin tildes)
    planta = repo_org.obtener_planta_por_id("fac-test-1")
    assert planta is not None
    assert planta.slug == "planta-constitucion-sur"
    assert "ó" not in planta.slug

    plantas = repo_org.listar_plantas("org-test-1")
    assert len(plantas) == 1
    assert plantas[0].slug == "planta-constitucion-sur"

    # Verificar mapeo completo en obtener_nodos_unifilar
    nodos = repo_org.obtener_nodos_unifilar("fac-test-1")
    assert len(nodos) == 1
    n = nodos[0]
    assert n.tipo == TipoNodoUnifilar.ACOMETIDA
    assert n.tension_nominal_v == 380.0
    assert n.categoria_tarifaria == "T2"
    assert n.distribuidora == "edenor"
    assert n.potencia_contratada_punta_kw == 200.0
    assert n.interruptor_cabecera is not None
    assert n.interruptor_cabecera.tag == "Q0"
    assert n.es_pasante is True


def test_dispositivos_repository_persiste_tension_nominal(session: Session) -> None:
    repo = MySQLDispositivosRepository(session)
    disp = repo.obtener_por_id("dev-test-1")
    assert disp is not None
    assert disp.tension_nominal_v == 380.0

    disp.tension_nominal_v = 400.0
    repo.guardar(disp)

    disp_actualizado = repo.obtener_por_id("dev-test-1")
    assert disp_actualizado is not None
    assert disp_actualizado.tension_nominal_v == 400.0


def test_activo_unifilar_mapper_soporta_acometida_y_dto() -> None:
    dto_crear = CrearActivoUnifilarDTO(
        planta_id="fac-1",
        nombre="Acometida Cabecera",
        tipo="ACOMETIDA",
        tension_nominal_v=13200.0,
        orden=1,
    )
    activo = ActivoUnifilarMapper.to_entity(dto_crear, "act-dto-1")
    assert activo.tipo == TipoActivoUnifilar.ACOMETIDA

    dto_salida = ActivoUnifilarMapper.to_dto(activo)
    assert dto_salida.tipo == "ACOMETIDA"

    nodo_dto = ActivoUnifilarMapper.to_nodo_dto(activo)
    assert nodo_dto.tipo == "acometida"
    assert nodo_dto.nivel_tension == "MT"
