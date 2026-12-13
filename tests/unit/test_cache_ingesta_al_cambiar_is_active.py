"""tests/unit/test_cache_ingesta_al_cambiar_is_active.py — Cambiar `is_active` invalida todas las identidades (#556).

Los cambios llegan por el caso de uso de la API, en el mismo proceso que la ingesta. Los mensajes van separados por
segundos: dentro de los 60 s del heartbeat la ingesta no relee la fila, así que solo la invalidación la actualiza.
"""

from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from src.application.dtos.dispositivo_dto import DispositivoUpdateDTO
from src.application.use_cases.gestionar_dispositivos import GestionarDispositivosUseCase
from src.application.use_cases.ingesta.ingestar_automate import IngestarAutomateUseCase
from src.application.use_cases.ingesta.ingestar_pro15 import IngestarPro15UseCase
from src.application.use_cases.ingesta.resolvedor_dispositivo import ResolvedorDispositivoIngesta
from src.application.use_cases.ingestar_telemetria import IngestarTelemetriaUseCase
from src.infrastructure.sqlalchemy.models import DeviceModel
from src.infrastructure.sqlalchemy.repositories.dispositivos_repository import MySQLDispositivosRepository
from tests.fakes.telemetria import FakeTelemetriaRepo
from tests.helpers.esquema import crear_esquema

MAC = "D48C49005301"
OTRA_MAC = "D48C49005302"
AHORA = datetime.now(timezone.utc)


@pytest.fixture()
def db() -> Iterator[Session]:
    engine = create_engine("sqlite://")
    crear_esquema(engine)
    IngestarTelemetriaUseCase.limpiar_estado()
    IngestarAutomateUseCase.limpiar_estado()
    with sessionmaker(bind=engine)() as sesion:
        yield sesion
    IngestarTelemetriaUseCase.limpiar_estado()
    IngestarAutomateUseCase.limpiar_estado()


def _alta(db: Session, dispositivo_id: str, mac: str = MAC, medidor_id: int = 0, activo: bool = True) -> None:
    db.add(
        DeviceModel(id=dispositivo_id, device_uid=mac, medidor_id=medidor_id, name=dispositivo_id, esta_activo=activo)
    )
    db.commit()


def _cambiar_por_api(db: Session, dispositivo_id: str, activo: bool) -> None:
    repo_organizaciones = MagicMock()
    repo_organizaciones.obtener_instalacion_medidor.return_value = None
    use_case = GestionarDispositivosUseCase(MySQLDispositivosRepository(db), repo_organizaciones)
    use_case.actualizar_dispositivo(dispositivo_id, DispositivoUpdateDTO(esta_activo=activo))


def _inst_pro15(db: Session, telemetria: FakeTelemetriaRepo, medidor_id: int, momento: datetime) -> None:
    repo = MySQLDispositivosRepository(db)
    ingesta = IngestarTelemetriaUseCase(repo_dispositivos=repo, repo_telemetria=telemetria, granularidad_segundos=0)
    fases = [{"v": 220.0, "i": 10.0, "p": 2200.0, "q": 100.0}] * 3
    payload = [{"id": medidor_id, "t": momento.isoformat(), "f": fases}]
    IngestarPro15UseCase(repo, telemetria, ingesta).ejecutar(f"pro15/{MAC}/inst/v1", payload, hora_recepcion=momento)


@pytest.mark.parametrize("medidor_id", [0, 1])
@pytest.mark.parametrize("activo_antes", [True, False])
def test_el_cambio_rige_desde_el_siguiente_mensaje_de_cada_medidor_pro15(db, medidor_id, activo_antes):
    _alta(db, "dev-pro15", medidor_id=medidor_id, activo=activo_antes)
    telemetria = FakeTelemetriaRepo()
    _inst_pro15(db, telemetria, medidor_id, AHORA)
    antes = len(telemetria.instantaneas)

    _cambiar_por_api(db, "dev-pro15", activo=not activo_antes)
    _inst_pro15(db, telemetria, medidor_id, AHORA + timedelta(seconds=5))

    assert len(telemetria.instantaneas) - antes == (0 if activo_antes else 1)


def test_cambiar_un_medidor_invalida_todas_las_identidades_del_equipo_y_ninguna_ajena(db):
    _alta(db, "dev-m0")
    _alta(db, "dev-m1", medidor_id=1)
    _alta(db, "dev-otro", mac=OTRA_MAC)
    repo = MySQLDispositivosRepository(db)
    ingesta = IngestarTelemetriaUseCase(repo_dispositivos=repo, repo_telemetria=FakeTelemetriaRepo())
    ingesta.ejecutar(f"m/wifi/{MAC}/status", {})
    ingesta.ejecutar(f"m/wifi/{OTRA_MAC}/status", {})
    _inst_pro15(db, FakeTelemetriaRepo(), 1, AHORA)
    IngestarAutomateUseCase(repo_dispositivos=repo).ejecutar(f"auto24v4m/{MAC}/status", {})
    IngestarAutomateUseCase(repo_dispositivos=repo).ejecutar(f"auto24v4m/{OTRA_MAC}/status", {})

    _cambiar_por_api(db, "dev-m1", activo=False)

    assert set(ResolvedorDispositivoIngesta._device_cache) == {OTRA_MAC}
    assert set(IngestarAutomateUseCase._device_cache) == {OTRA_MAC}
