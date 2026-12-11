"""tests/unit/test_telemetria_warm_rollups.py — Tests unitarios para capa Warm / rollups (#355)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from src.domain.telemetria.entities import LecturaInstantanea, MedicionFase
from src.domain.telemetria.ports_cqrs import LecturaAnaliticaPlana
from src.domain.telemetria.servicios.rollup_telemetria import RollupTelemetriaService
from src.domain.telemetria.value_objects import Corriente, FactorPotencia, PotenciaActiva, Tension
from src.infrastructure.sqlalchemy.models import DeviceModel, FacilityModel, OrganizationModel
from src.infrastructure.sqlalchemy.repositories.telemetria_cqrs_repository import MySQLTelemetriaWriteRepository
from src.infrastructure.sqlalchemy.repositories.telemetria_warm_repository import MySQLTelemetriaWarmRepository
from tests.helpers.esquema import crear_esquema


def _crear_db_warm() -> Session:
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    crear_esquema(engine)
    db = sessionmaker(bind=engine, autoflush=False, autocommit=False)()
    db.add(OrganizationModel(id="org-w", nombre="Org Warm"))
    db.add(FacilityModel(id="fac-w", organization_id="org-w", name="Planta Warm"))
    db.add(DeviceModel(id="dev-warm-1", facility_id="fac-w", device_uid="AA:BB:CC:00:00:55", name="Medidor Warm"))
    db.commit()
    return db


def _plana(ts: datetime, p_w: float, fp: float) -> LecturaAnaliticaPlana:
    return LecturaAnaliticaPlana(
        dispositivo_id="dev-warm-1",
        registrado_en=ts,
        potencia_activa_total_w=p_w,
        potencia_reactiva_total_var=200.0,
        factor_potencia_total=fp,
        corriente_r_a=10.0,
        corriente_s_a=10.0,
        corriente_t_a=10.0,
        tension_r_v=220.0,
        tension_s_v=220.0,
        tension_t_v=220.0,
    )


class TestRollupTelemetriaService:
    def test_agregacion_horaria_y_diaria_calcula_metricas_exactas(self) -> None:
        base = datetime(2026, 10, 1, 10, 0, tzinfo=timezone.utc)
        lecturas = [
            _plana(base + timedelta(minutes=10), 2000.0, 0.90),
            _plana(base + timedelta(minutes=30), 4000.0, 0.94),
            _plana(base + timedelta(hours=1, minutes=5), 6000.0, 0.98),
        ]
        horarios = RollupTelemetriaService.agregar_lecturas_a_rollups(lecturas, granularidad="1h")
        assert len(horarios) == 2
        assert horarios[0].p_avg_w == 3000.0
        assert horarios[0].p_max_w == 4000.0
        assert horarios[0].kwh_sum == 3.0
        assert horarios[0].fp_avg == 0.92
        assert horarios[0].muestras == 2

        diarios = RollupTelemetriaService.agregar_lecturas_a_rollups(lecturas, granularidad="1d")
        assert len(diarios) == 1
        assert diarios[0].p_avg_w == 4000.0
        assert diarios[0].p_max_w == 6000.0
        assert diarios[0].kwh_sum == 96.0
        assert diarios[0].muestras == 3

    def test_seleccion_capa_y_granularidad_invalida(self) -> None:
        ahora = datetime(2026, 12, 7, 12, 0, tzinfo=timezone.utc)
        assert RollupTelemetriaService.seleccionar_capa_lectura(ahora - timedelta(days=5), ahora, ahora) == "HOT"
        assert RollupTelemetriaService.seleccionar_capa_lectura(ahora - timedelta(days=45), ahora, ahora) == "WARM_1H"
        assert RollupTelemetriaService.seleccionar_capa_lectura(ahora - timedelta(days=120), ahora, ahora) == "WARM_1D"

        with pytest.raises(ValueError):
            RollupTelemetriaService.agregar_lecturas_a_rollups([], granularidad="5m")


class TestWarmRepositoryIdempotenciaYEnrutamiento:
    def test_rollup_idempotente_y_enrutamiento_transparente(self) -> None:
        db = _crear_db_warm()
        writer = MySQLTelemetriaWriteRepository(db)
        warm = MySQLTelemetriaWarmRepository(db)

        ahora = datetime(2026, 12, 7, 12, 0, tzinfo=timezone.utc)
        hace_45_dias = ahora - timedelta(days=45)
        fase = MedicionFase(tension=Tension(220.0), corriente=Corriente(15.0), factor_potencia=FactorPotencia(0.95))
        lote = [
            LecturaInstantanea(
                id=None,
                dispositivo_id="dev-warm-1",
                registrado_en=hace_45_dias + timedelta(minutes=15 * i),
                fase_r=fase,
                fase_s=fase,
                fase_t=fase,
                potencia_activa_total=PotenciaActiva(5000.0 + i * 500.0),
                factor_potencia_total=FactorPotencia(0.95),
            )
            for i in range(4)
        ]
        writer.guardar_instantaneas_lote(lote)

        # Ejecutar dos veces la misma ventana debe ser idempotente (1 sola fila horaria)
        n1 = warm.ejecutar_rollup_dispositivo("dev-warm-1", hace_45_dias, hace_45_dias + timedelta(hours=1), "1h")
        n2 = warm.ejecutar_rollup_dispositivo("dev-warm-1", hace_45_dias, hace_45_dias + timedelta(hours=1), "1h")
        assert n1 == 1 and n2 == 1

        capa_warm, datos_warm = warm.consultar_serie_enrutada(
            "dev-warm-1", hace_45_dias, hace_45_dias + timedelta(hours=1), ahora=ahora
        )
        assert capa_warm == "WARM_1H"
        assert len(datos_warm) == 1

        capa_hot, datos_hot = warm.consultar_serie_enrutada("dev-warm-1", ahora - timedelta(days=2), ahora, ahora=ahora)
        assert capa_hot == "HOT"
        assert datos_hot == []
