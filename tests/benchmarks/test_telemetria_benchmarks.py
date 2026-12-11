"""tests/benchmarks/test_telemetria_benchmarks.py — Benchmarks sintéticos e índices cubrientes (#356)."""

from __future__ import annotations

import math
import time
from datetime import datetime, timedelta, timezone

from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from src.domain.telemetria.entities import LecturaInstantanea, MedicionFase
from src.domain.telemetria.value_objects import Corriente, FactorPotencia, PotenciaActiva, Tension
from src.infrastructure.sqlalchemy.models import DeviceModel, FacilityModel, OrganizationModel
from src.infrastructure.sqlalchemy.repositories.telemetria_cqrs_repository import (
    MySQLTelemetriaReadRepository,
    MySQLTelemetriaWriteRepository,
)
from tests.helpers.esquema import crear_esquema


def generar_lote_sintetico(device_id: str, cantidad: int, inicio: datetime) -> list[LecturaInstantanea]:
    """Generador determinista sin dependencias externas para carga sintética de telemetría."""
    lecturas: list[LecturaInstantanea] = []
    for i in range(cantidad):
        angulo = (i % 60) * (math.pi / 30.0)
        p_total = 4500.0 + 1500.0 * math.sin(angulo)
        fp = 0.92 + 0.05 * math.cos(angulo)
        fase = MedicionFase(
            tension=Tension(220.0 + (i % 5)),
            corriente=Corriente(12.0 + (i % 3)),
            potencia_activa=PotenciaActiva(p_total / 3.0),
            factor_potencia=FactorPotencia(fp),
        )
        lecturas.append(
            LecturaInstantanea(
                id=None,
                dispositivo_id=device_id,
                registrado_en=inicio + timedelta(seconds=10 * i),
                fase_r=fase,
                fase_s=fase,
                fase_t=fase,
                potencia_activa_total=PotenciaActiva(p_total),
                factor_potencia_total=FactorPotencia(fp),
            )
        )
    return lecturas


def _crear_db_benchmark() -> Session:
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    crear_esquema(engine)
    db = sessionmaker(bind=engine, autoflush=False, autocommit=False)()
    db.add(OrganizationModel(id="org-b", nombre="Org Bench"))
    db.add(FacilityModel(id="fac-b", organization_id="org-b", name="Planta Bench"))
    db.add(DeviceModel(id="dev-bench-1", facility_id="fac-b", device_uid="AA:BB:CC:00:00:77", name="Medidor Bench"))
    db.commit()
    return db


def test_benchmark_ingesta_lote_y_lectura_plana_e_indice_cubriente() -> None:
    db = _crear_db_benchmark()
    writer = MySQLTelemetriaWriteRepository(db)
    reader = MySQLTelemetriaReadRepository(db)
    inicio = datetime(2026, 12, 1, 0, 0, tzinfo=timezone.utc)
    lote = generar_lote_sintetico("dev-bench-1", cantidad=1000, inicio=inicio)

    t0 = time.perf_counter()
    insertadas = writer.guardar_instantaneas_lote(lote)
    duracion_write_s = max(time.perf_counter() - t0, 1e-6)
    throughput = insertadas / duracion_write_s

    assert insertadas == 1000
    assert throughput > 500.0

    t1 = time.perf_counter()
    serie = reader.listar_serie_plana(
        "dev-bench-1",
        desde=inicio,
        hasta=inicio + timedelta(hours=3),
        limite=1000,
    )
    duracion_read_ms = (time.perf_counter() - t1) * 1000.0
    assert len(serie) == 1000
    assert duracion_read_ms < 2000.0

    plan_rows = db.execute(
        text(
            "EXPLAIN QUERY PLAN "
            "SELECT device_id, recorded_at, total_active_power, total_power_factor "
            "FROM telemetry_instantaneous "
            "WHERE device_id = :d AND recorded_at BETWEEN :desde AND :hasta"
        ),
        {"d": "dev-bench-1", "desde": inicio, "hasta": inicio + timedelta(hours=3)},
    ).all()
    plan_txt = " ".join(str(r) for r in plan_rows).upper()
    assert "COVERING INDEX" in plan_txt
    assert "IDX_TELEMETRY_INST_COVERING_POWER" in plan_txt
