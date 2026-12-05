"""tests/unit/test_telemetria_batch.py — Tests para consultas batch optimizadas de telemetría (#194)."""

from collections.abc import Iterator
from datetime import datetime, timezone
from decimal import Decimal
from itertools import count
from unittest.mock import MagicMock

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from src.application.use_cases.agregacion_dispositivos import calcular_resumen
from src.domain.telemetria.entities import (
    LecturaInstantanea,
    MedicionFase,
)
from src.domain.telemetria.ports import RepositorioTelemetriaPort
from src.domain.telemetria.value_objects import (
    Corriente,
    FactorPotencia,
    PotenciaActiva,
    PotenciaAparente,
    PotenciaReactiva,
    Tension,
)
from src.infrastructure.sqlalchemy.models import (
    TelemetryEnergyModel,
    TelemetryInstantaneousModel,
)
from src.infrastructure.sqlalchemy.repositories.telemetria_repository import (
    MySQLTelemetriaRepository,
)
from tests.helpers.esquema import crear_esquema

_contadores: dict[type, Iterator[int]] = {}


def _siguiente_id(clase: type) -> int:
    if clase not in _contadores:
        _contadores[clase] = count(1)
    return next(_contadores[clase])


def _asignar_pk_auto(session: Session, flush_context, instances) -> None:
    for obj in session.new:
        if isinstance(obj, (TelemetryInstantaneousModel, TelemetryEnergyModel)) and obj.id is None:
            obj.id = _siguiente_id(obj.__class__)


@pytest.fixture()
def db() -> Iterator[Session]:
    engine = create_engine("sqlite://")
    crear_esquema(engine)
    session_local = sessionmaker(bind=engine)
    session = session_local()
    event.listen(session, "before_flush", _asignar_pk_auto)
    try:
        yield session
    finally:
        session.close()


@pytest.fixture()
def repo(db: Session) -> MySQLTelemetriaRepository:
    return MySQLTelemetriaRepository(db)


def _crear_instantanea_modelo(
    dev_id: str,
    ts: datetime,
    confiable: bool = True,
    potencia_w: float = 1000.0,
) -> TelemetryInstantaneousModel:
    return TelemetryInstantaneousModel(
        device_id=dev_id,
        recorded_at=ts,
        total_active_power=Decimal(str(potencia_w)),
        total_apparent_power=Decimal(str(round(potencia_w * 1.05, 2))),
        es_dato_confiable=confiable,
        voltage_r=Decimal("220.0"),
        current_r=Decimal(str(round(potencia_w / 220.0, 2))),
        active_power_r=Decimal(str(potencia_w)),
    )


def _crear_energia_modelo(
    dev_id: str,
    ts: datetime,
    activa_kwh: float = 50.0,
) -> TelemetryEnergyModel:
    return TelemetryEnergyModel(
        device_id=dev_id,
        recorded_at=ts,
        net_active_energy_kwh=Decimal(str(activa_kwh)),
        net_reactive_energy_kvarh=Decimal("5.0"),
        source="energyio",
    )


# ---------------------------------------------------------------------------
# 1. Pruebas de instantáneas en lote
# ---------------------------------------------------------------------------


def test_batch_instantaneas_lista_vacia(repo: MySQLTelemetriaRepository):
    """Lista vacía de dispositivos retorna dict vacío de inmediato."""
    res = repo.obtener_ultimas_instantaneas_por_dispositivos([])
    assert res == {}


def test_batch_instantaneas_mock_db_sin_queries():
    """Verifica que una lista vacía no invoque ninguna query en la sesión."""
    mock_session = MagicMock()
    repo_mock = MySQLTelemetriaRepository(mock_session)
    res = repo_mock.obtener_ultimas_instantaneas_por_dispositivos([])
    assert res == {}
    mock_session.query.assert_not_called()


def test_batch_instantaneas_retorna_solo_la_mas_reciente_por_dispositivo(db: Session, repo: MySQLTelemetriaRepository):
    """Para múltiples dispositivos retorna exactamente la última fila confiable de cada uno."""
    t1 = datetime(2026, 11, 14, 10, 0, 0, tzinfo=timezone.utc)
    t2 = datetime(2026, 11, 14, 10, 5, 0, tzinfo=timezone.utc)
    t3 = datetime(2026, 11, 14, 10, 10, 0, tzinfo=timezone.utc)

    # dev-1: t1 y t3 (más reciente)
    db.add(_crear_instantanea_modelo("dev-1", t1, potencia_w=500.0))
    db.add(_crear_instantanea_modelo("dev-1", t3, potencia_w=1500.0))

    # dev-2: t1 y t2 (más reciente)
    db.add(_crear_instantanea_modelo("dev-2", t1, potencia_w=200.0))
    db.add(_crear_instantanea_modelo("dev-2", t2, potencia_w=800.0))

    db.commit()

    resultado = repo.obtener_ultimas_instantaneas_por_dispositivos(["dev-1", "dev-2"])

    assert len(resultado) == 2
    assert "dev-1" in resultado
    assert "dev-2" in resultado

    assert resultado["dev-1"].registrado_en == t3
    assert resultado["dev-1"].potencia_activa_total.vatios == 1500.0

    assert resultado["dev-2"].registrado_en == t2
    assert resultado["dev-2"].potencia_activa_total.vatios == 800.0


def test_batch_instantaneas_dispositivos_sin_telemetria_no_rompen(db: Session, repo: MySQLTelemetriaRepository):
    """Dispositivos sin datos no figuran en el resultado y no generan excepción."""
    t1 = datetime(2026, 11, 14, 10, 0, 0, tzinfo=timezone.utc)
    db.add(_crear_instantanea_modelo("dev-1", t1, potencia_w=300.0))
    db.commit()

    resultado = repo.obtener_ultimas_instantaneas_por_dispositivos(["dev-1", "dev-sin-datos"])

    assert len(resultado) == 1
    assert "dev-1" in resultado
    assert "dev-sin-datos" not in resultado


def test_batch_instantaneas_preserva_filtro_dato_confiable(db: Session, repo: MySQLTelemetriaRepository):
    """Si la fila más reciente tiene es_dato_confiable=False, se ignora y se toma la confiable previa."""
    t_viejo = datetime(2026, 11, 14, 9, 0, 0, tzinfo=timezone.utc)
    t_nuevo_no_confiable = datetime(2026, 11, 14, 10, 0, 0, tzinfo=timezone.utc)

    db.add(_crear_instantanea_modelo("dev-1", t_viejo, confiable=True, potencia_w=750.0))
    db.add(_crear_instantanea_modelo("dev-1", t_nuevo_no_confiable, confiable=False, potencia_w=9999.0))
    db.commit()

    resultado = repo.obtener_ultimas_instantaneas_por_dispositivos(["dev-1"])

    assert len(resultado) == 1
    assert resultado["dev-1"].registrado_en == t_viejo
    assert resultado["dev-1"].potencia_activa_total.vatios == 750.0


# ---------------------------------------------------------------------------
# 2. Pruebas de acumulados de energía en lote
# ---------------------------------------------------------------------------


def test_batch_acumulados_lista_vacia(repo: MySQLTelemetriaRepository):
    """Lista vacía retorna dict vacío."""
    res = repo.obtener_ultimos_acumulados_por_dispositivos([])
    assert res == {}


def test_batch_acumulados_mock_db_sin_queries():
    """Lista vacía no ejecuta consultas SQL."""
    mock_session = MagicMock()
    repo_mock = MySQLTelemetriaRepository(mock_session)
    res = repo_mock.obtener_ultimos_acumulados_por_dispositivos([])
    assert res == {}
    mock_session.query.assert_not_called()


def test_batch_acumulados_retorna_solo_el_mas_reciente_por_dispositivo(db: Session, repo: MySQLTelemetriaRepository):
    """Retorna únicamente el último registro de energía para cada dispositivo."""
    t1 = datetime(2026, 11, 14, 8, 0, 0, tzinfo=timezone.utc)
    t2 = datetime(2026, 11, 14, 9, 0, 0, tzinfo=timezone.utc)

    db.add(_crear_energia_modelo("dev-A", t1, activa_kwh=100.0))
    db.add(_crear_energia_modelo("dev-A", t2, activa_kwh=150.0))
    db.add(_crear_energia_modelo("dev-B", t1, activa_kwh=200.0))
    db.commit()

    resultado = repo.obtener_ultimos_acumulados_por_dispositivos(["dev-A", "dev-B", "dev-C"])

    assert len(resultado) == 2
    assert resultado["dev-A"].registrado_en == t2
    assert resultado["dev-A"].energia_activa_neta.kwh == 150.0

    assert resultado["dev-B"].registrado_en == t1
    assert resultado["dev-B"].energia_activa_neta.kwh == 200.0
    assert "dev-C" not in resultado


# ---------------------------------------------------------------------------
# 3. Prueba de caso de uso (reemplazo N+1 en calcular_resumen)
# ---------------------------------------------------------------------------


def test_calcular_resumen_usa_batch_y_preserva_dispositivos_sin_dato():
    """Verifica que calcular_resumen llame al método batch y rellene None para faltantes."""
    repo_telemetria = MagicMock(spec=RepositorioTelemetriaPort)
    consultar_telemetria = MagicMock()
    consultar_telemetria.listar_energia_agregada.return_value = []

    ahora = datetime(2026, 11, 14, 12, 0, 0, tzinfo=timezone.utc)
    fase = MedicionFase(
        tension=Tension(voltios=220.0),
        corriente=Corriente(amperios=5.0),
        potencia_activa=PotenciaActiva(vatios=1100.0),
        potencia_reactiva=PotenciaReactiva(var=0.0),
        potencia_aparente=PotenciaAparente(va=1100.0),
        factor_potencia=FactorPotencia(valor=1.0),
    )
    lectura = LecturaInstantanea(
        id=None,
        dispositivo_id="dev-1",
        registrado_en=ahora,
        fase_r=fase,
        fase_s=MedicionFase(),
        fase_t=MedicionFase(),
        potencia_activa_total=PotenciaActiva(vatios=1100.0),
    )

    # El repo batch devuelve solo dev-1, dev-2 no tiene datos
    repo_telemetria.obtener_ultimas_instantaneas_por_dispositivos.return_value = {"dev-1": lectura}

    dispositivos_ids = ["dev-1", "dev-2"]
    potencia_sumada, _ = calcular_resumen(
        dispositivos_ids=dispositivos_ids,
        repo_telemetria=repo_telemetria,
        consultar_telemetria=consultar_telemetria,
        granularidad="1h",
        zona="UTC",
        dias=1,
    )

    # Se llamó al método batch una sola vez
    repo_telemetria.obtener_ultimas_instantaneas_por_dispositivos.assert_called_once_with(dispositivos_ids)
    # No se llamó al método singular individual
    repo_telemetria.obtener_ultima_instantanea.assert_not_called()

    # Potencia sumada incluye los datos de dev-1 y registra dev-2 como sin dato
    assert potencia_sumada.potencia_activa_total_w == 1100.0
    assert "dev-2" in potencia_sumada.dispositivos_sin_dato
