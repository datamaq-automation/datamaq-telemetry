"""tests/integration/test_telemetria_cqrs_integration.py — Integración CQRS escritura/lectura (#352)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from src.domain.telemetria.entities import LecturaInstantanea, MedicionFase
from src.domain.telemetria.value_objects import Corriente, FactorPotencia, PotenciaActiva, Tension
from src.infrastructure.sqlalchemy.models import DeviceModel, FacilityModel, OrganizationModel
from src.infrastructure.sqlalchemy.repositories.telemetria_cqrs_repository import (
    MySQLTelemetriaReadRepository,
    MySQLTelemetriaWriteRepository,
)
from tests.helpers.esquema import crear_esquema


@pytest.mark.integration
def test_cqrs_ingesta_lote_y_consulta_bucketizada() -> None:
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    crear_esquema(engine)
    db = sessionmaker(bind=engine, autoflush=False, autocommit=False)()
    db.add(OrganizationModel(id="org-int", nombre="Org Int"))
    db.add(FacilityModel(id="fac-int", organization_id="org-int", name="Planta Int"))
    db.add(DeviceModel(id="dev-int-1", facility_id="fac-int", device_uid="AA:BB:CC:00:00:99", name="Medidor Int"))
    db.commit()

    writer = MySQLTelemetriaWriteRepository(db)
    reader = MySQLTelemetriaReadRepository(db)
    inicio = datetime(2026, 12, 7, 1, 0, tzinfo=timezone.utc)
    fase = MedicionFase(tension=Tension(221.0), corriente=Corriente(12.0), factor_potencia=FactorPotencia(0.97))

    lecturas = [
        LecturaInstantanea(
            id=None,
            dispositivo_id="dev-int-1",
            registrado_en=inicio + timedelta(seconds=30 * i),
            fase_r=fase,
            fase_s=fase,
            fase_t=fase,
            potencia_activa_total=PotenciaActiva(6000.0 + i * 50.0),
            factor_potencia_total=FactorPotencia(0.97),
        )
        for i in range(20)
    ]
    assert writer.guardar_instantaneas_lote(lecturas) == 20

    plana = reader.listar_serie_plana("dev-int-1", limite=10)
    assert len(plana) == 10
    assert plana[0].corriente_r_a == 12.0
    buckets = reader.obtener_potencia_bucketizada(
        ["dev-int-1"],
        desde=inicio,
        hasta=inicio + timedelta(minutes=15),
        bucket_segundos=300,
    )
    assert len(buckets) >= 1
