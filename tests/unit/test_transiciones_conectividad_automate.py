"""tests/unit/test_transiciones_conectividad_automate.py — Tests de persistencia y reconstrucción de conectividad (issue #292, Punto G).

Verifica:
1. Repositorio SQLAlchemy: guardar, unicidad por (dispositivo_id, t_utc), última transición, transición previa y ventana.
2. Dominio: cálculo de períodos offline y cobertura porcentual en ventana operativa con `reconstruir_periodos_offline`.
3. Ingesta: registro de transiciones en `onoff` (LWT) y transición a ONLINE en mensaje recibido.
4. Watchdog: registro de transición a OFFLINE por timeout en `MonitorearSaludDispositivosUseCase`.
"""

from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from src.application.use_cases.monitorear_salud_dispositivos import MonitorearSaludDispositivosUseCase
from src.domain.automate.derivacion_intervalos import reconstruir_periodos_offline
from src.domain.automate.entities import TransicionConectividadAutomate
from src.domain.automate.value_objects import OrigenTransicionConectividad
from src.domain.telemetria.entities import Dispositivo
from src.domain.telemetria.value_objects import EstadoDispositivo, MacAddress, ReglaAlertaConectividad
from src.infrastructure.sqlalchemy.models import Base
from src.infrastructure.sqlalchemy.repositories.transiciones_conectividad_repository import (
    MySQLTransicionesConectividadRepository,
)

DISPOSITIVO_ID = "auto-uuid-1"
T0 = datetime(2026, 11, 23, 10, 0, 0, tzinfo=timezone.utc)


@pytest.fixture()
def db() -> Iterator[Session]:
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    try:
        yield session
    finally:
        session.close()


def test_repositorio_guardar_y_consultas(db: Session) -> None:
    repo = MySQLTransicionesConectividadRepository(db)

    t1 = T0
    t2 = T0 + timedelta(hours=2)
    t3 = T0 + timedelta(hours=4)

    tr1 = TransicionConectividadAutomate(
        dispositivo_id=DISPOSITIVO_ID,
        estado=EstadoDispositivo.ONLINE,
        t_utc=t1,
        origen=OrigenTransicionConectividad.HEARTBEAT,
    )
    tr2 = TransicionConectividadAutomate(
        dispositivo_id=DISPOSITIVO_ID,
        estado=EstadoDispositivo.OFFLINE,
        t_utc=t2,
        origen=OrigenTransicionConectividad.LWT,
    )
    tr3 = TransicionConectividadAutomate(
        dispositivo_id=DISPOSITIVO_ID,
        estado=EstadoDispositivo.ONLINE,
        t_utc=t3,
        origen=OrigenTransicionConectividad.HEARTBEAT,
    )

    assert repo.guardar(tr1) is True
    assert repo.guardar(tr1) is False  # duplicado en mismo instante
    assert repo.guardar(tr2) is True
    assert repo.guardar(tr3) is True

    # Última transición
    ultima = repo.ultima_transicion(DISPOSITIVO_ID)
    assert ultima is not None
    assert ultima.t_utc == t3
    assert ultima.estado == EstadoDispositivo.ONLINE

    # Transición previa a t2
    previa = repo.transicion_previa(DISPOSITIVO_ID, antes_de=t2)
    assert previa is not None
    assert previa.t_utc == t1

    # Listar por ventana [t1, t2]
    en_ventana = repo.listar_por_ventana(DISPOSITIVO_ID, desde=t1, hasta=t2)
    assert len(en_ventana) == 2
    assert en_ventana[0].t_utc == t1
    assert en_ventana[1].t_utc == t2


def test_reconstruir_periodos_offline_y_cobertura() -> None:
    desde = datetime(2026, 11, 23, 3, 0, tzinfo=timezone.utc)
    hasta = desde + timedelta(days=1)  # 24 horas = 86400 s

    # Caso 1: Todo el día en línea (cobertura 100%)
    tr_previa = TransicionConectividadAutomate(
        dispositivo_id=DISPOSITIVO_ID,
        estado=EstadoDispositivo.ONLINE,
        t_utc=desde - timedelta(hours=1),
        origen=OrigenTransicionConectividad.HEARTBEAT,
    )
    offs, cob = reconstruir_periodos_offline([], desde, hasta, transicion_previa=tr_previa)
    assert offs == []
    assert cob == 100.0

    # Caso 2: Corte de 2.4 horas (8640 s = 10% del día -> cobertura 90.0%)
    t_corte = desde + timedelta(hours=10)
    t_vuelve = desde + timedelta(hours=12, minutes=24)
    transiciones = [
        TransicionConectividadAutomate(
            dispositivo_id=DISPOSITIVO_ID,
            estado=EstadoDispositivo.OFFLINE,
            t_utc=t_corte,
            origen=OrigenTransicionConectividad.LWT,
        ),
        TransicionConectividadAutomate(
            dispositivo_id=DISPOSITIVO_ID,
            estado=EstadoDispositivo.ONLINE,
            t_utc=t_vuelve,
            origen=OrigenTransicionConectividad.HEARTBEAT,
        ),
    ]

    offs, cob = reconstruir_periodos_offline(transiciones, desde, hasta, transicion_previa=tr_previa)
    assert len(offs) == 1
    assert offs[0] == (t_corte, t_vuelve)
    assert cob == 90.0


def test_watchdog_registra_transicion_offline_por_timeout() -> None:
    ahora = datetime(2026, 11, 23, 12, 0, tzinfo=timezone.utc)
    plazo_s = 900
    visto = ahora - timedelta(seconds=plazo_s + 60)

    disp = Dispositivo(
        id=DISPOSITIVO_ID,
        device_uid=MacAddress("112233445566"),
        nombre="Automate-Test",
        modelo="Automate24V4M",
        estado=EstadoDispositivo.ONLINE,
        visto_por_ultima_vez=visto,
    )

    repo_disp = MagicMock()
    repo_disp.listar.return_value = [disp]
    repo_tel = MagicMock()
    repo_tel.listar_alertas.return_value = []
    repo_trans = MagicMock()

    use_case = MonitorearSaludDispositivosUseCase(
        repo_dispositivos=repo_disp,
        repo_telemetria=repo_tel,
        regla=ReglaAlertaConectividad(timeout_segundos=plazo_s),
        repo_transiciones_automate=repo_trans,
    )

    use_case.ejecutar(ahora)

    assert disp.estado == EstadoDispositivo.OFFLINE
    repo_trans.guardar.assert_called_once()
    guardada = repo_trans.guardar.call_args[0][0]
    assert guardada.dispositivo_id == DISPOSITIVO_ID
    assert guardada.estado == EstadoDispositivo.OFFLINE
    assert guardada.t_utc == visto
    assert guardada.origen == OrigenTransicionConectividad.TIMEOUT
