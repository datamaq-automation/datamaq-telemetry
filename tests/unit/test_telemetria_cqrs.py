"""tests/unit/test_telemetria_cqrs.py — Tests unitarios para CQRS de telemetría (#352)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from src.domain.telemetria.entities import LecturaInstantanea, MedicionFase
from src.domain.telemetria.value_objects import (
    Corriente,
    FactorPotencia,
    PotenciaActiva,
    PotenciaReactiva,
    Tension,
)
from src.infrastructure.sqlalchemy.models import DeviceModel, FacilityModel, OrganizationModel
from src.infrastructure.sqlalchemy.repositories.telemetria_cqrs_repository import (
    MySQLTelemetriaReadRepository,
    MySQLTelemetriaWriteRepository,
)
from src.infrastructure.sqlalchemy.repositories.telemetria_repository import MySQLTelemetriaRepository
from tests.helpers.esquema import crear_esquema


def _crear_sesion_con_dispositivo() -> Session:
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    crear_esquema(engine)
    db = sessionmaker(bind=engine, autoflush=False, autocommit=False)()
    db.add(OrganizationModel(id="org-1", nombre="Org Test"))
    db.add(FacilityModel(id="fac-1", organization_id="org-1", name="Planta Test"))
    db.add(DeviceModel(id="dev-cqrs-1", facility_id="fac-1", device_uid="AA:BB:CC:00:00:01", name="Medidor CQRS"))
    db.commit()
    return db


def _lectura(ts: datetime, p_w: float) -> LecturaInstantanea:
    fase = MedicionFase(
        tension=Tension(220.0),
        corriente=Corriente(10.0),
        potencia_activa=PotenciaActiva(p_w / 3.0),
        potencia_reactiva=PotenciaReactiva(100.0),
        factor_potencia=FactorPotencia(0.95),
    )
    return LecturaInstantanea(
        id=None,
        dispositivo_id="dev-cqrs-1",
        registrado_en=ts,
        fase_r=fase,
        fase_s=fase,
        fase_t=fase,
        potencia_activa_total=PotenciaActiva(p_w),
        potencia_reactiva_total=PotenciaReactiva(300.0),
        factor_potencia_total=FactorPotencia(0.95),
    )


class TestTelemetriaCQRSUnitario:
    def test_escritura_lote_y_lectura_plana_con_paridad_fachada(self) -> None:
        db = _crear_sesion_con_dispositivo()
        writer = MySQLTelemetriaWriteRepository(db)
        reader = MySQLTelemetriaReadRepository(db)
        fachada = MySQLTelemetriaRepository(db)

        assert writer.guardar_instantaneas_lote([]) == 0

        base = datetime(2026, 12, 7, 6, 0, tzinfo=timezone.utc)
        lote = [_lectura(base + timedelta(minutes=i), 3000.0 + i * 100.0) for i in range(5)]
        insertadas = writer.guardar_instantaneas_lote(lote)
        assert insertadas == 5

        serie_plana = reader.listar_serie_plana("dev-cqrs-1", desde=base, hasta=base + timedelta(minutes=3))
        assert len(serie_plana) == 4
        assert serie_plana[0].potencia_activa_total_w == 3000.0
        assert serie_plana[-1].potencia_activa_total_w == 3300.0
        assert serie_plana[0].tension_r_v == 220.0

        ultima_cqrs = reader.obtener_ultima_instantanea("dev-cqrs-1")
        ultima_fachada = fachada.obtener_ultima_instantanea("dev-cqrs-1")
        assert ultima_cqrs is not None and ultima_fachada is not None
        assert ultima_cqrs.potencia_activa_total == ultima_fachada.potencia_activa_total
