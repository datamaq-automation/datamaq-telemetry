"""tests/unit/test_produccion_reporte_iso_misma_fuente.py — El reporte ISO 50001 cuenta la producción igual que el resumen."""

from datetime import date, datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from src.domain.automate.entities import LecturaProduccionAutomate, LecturaVariableAutomate
from src.domain.automate.produccion import calcular_detalle
from src.domain.automate.value_objects import FuenteEstadoAutomate
from src.infrastructure.fastapi.dependencies import (
    get_dispositivos_repository,
    get_repositorio_telemetria,
    get_usuario_actual,
)
from src.infrastructure.fastapi.dependencies_produccion import get_resumen_produccion_use_case
from src.infrastructure.fastapi.planta_ownership import resolver_planta_permitida
from src.infrastructure.fastapi.routes.sge_router import get_organizaciones_repository
from src.infrastructure.fastapi.server import create_app
from src.infrastructure.settings.config import get_settings
from src.infrastructure.sqlalchemy.database import get_db_session
from src.infrastructure.sqlalchemy.models import DeviceModel, FacilityModel, MachineModel, OrganizationModel
from src.infrastructure.sqlalchemy.mysql_repositories import MySQLDispositivosRepository
from src.infrastructure.sqlalchemy.repositories.lecturas_variable_automate_repository import (
    MySQLLecturasVariableAutomateRepository,
)
from src.infrastructure.sqlalchemy.repositories.produccion_automate_repository import MySQLProduccionAutomateRepository
from tests.fakes.sge_iso50001 import FakeOrgRepo, FakeTelemetriaRepo, lectura_energia
from tests.helpers.esquema import crear_esquema

# Ventana del resumen de hoy: desde la medianoche de Buenos Aires hasta las 15:00 UTC.
MEDIANOCHE = datetime(2026, 3, 10, 3, 0, tzinfo=timezone.utc)
AHORA = datetime(2026, 3, 10, 15, 0, tzinfo=timezone.utc)
KWH = 200.0


def _h(horas: float) -> datetime:
    return MEDIANOCHE + timedelta(hours=horas)


@pytest.fixture()
def db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    crear_esquema(engine)
    sesion = sessionmaker(bind=engine)()
    sesion.add(OrganizationModel(id="org-a"))
    sesion.flush()
    sesion.add(FacilityModel(id="planta-1", organization_id="org-a", name="P"))
    sesion.flush()
    sesion.add_all(
        [
            DeviceModel(id="dev-frontera", device_uid="AABBCCDDEE01", name="medidor", facility_id="planta-1"),
            DeviceModel(id="aut", device_uid="AABBCCDDEE02", name="automate", facility_id="planta-1"),
        ]
    )
    sesion.flush()
    sesion.add(MachineModel(id="maq", device_id="dev-frontera", name="Línea", automate_device_id="aut"))
    sesion.commit()
    yield sesion
    sesion.close()


@pytest.fixture()
def cliente(db, monkeypatch):
    app = create_app(get_settings())
    energia = FakeTelemetriaRepo({"dev-frontera": [lectura_energia(_h(-4), 1000.0), lectura_energia(_h(11), 1200.0)]})
    app.dependency_overrides[get_db_session] = lambda: db
    app.dependency_overrides[get_usuario_actual] = lambda: {"sub": "u", "rol": "superadmin"}
    app.dependency_overrides[resolver_planta_permitida] = lambda: "planta-1"
    app.dependency_overrides[get_organizaciones_repository] = lambda: FakeOrgRepo()
    app.dependency_overrides[get_dispositivos_repository] = lambda: MySQLDispositivosRepository(db)
    app.dependency_overrides[get_repositorio_telemetria] = lambda: energia
    return TestClient(app)


def _data_up(db, *lecturas: tuple[float, float]) -> None:
    """Lo que guarda la ingesta de `data/up` con la variable del total configurada."""
    repo = MySQLLecturasVariableAutomateRepository(db)
    total = get_settings().variables_automate.total
    for horas, valor in lecturas:
        repo.guardar(LecturaVariableAutomate("aut", total, _h(horas), valor, _h(horas)))


def _conteo_anterior(db, *lecturas: tuple[float, int]) -> None:
    repo = MySQLProduccionAutomateRepository(db)
    for horas, acumulado in lecturas:
        repo.guardar(LecturaProduccionAutomate("aut", 1, _h(horas), acumulado, FuenteEstadoAutomate.INST, _h(horas)))


def _reporte(cliente: TestClient) -> dict:
    ventana = {"desde": MEDIANOCHE.isoformat(), "hasta": AHORA.isoformat()}
    respuesta = cliente.get("/api/v1/sge/plantas/planta-1/reporte-ejecutivo", params=ventana)
    assert respuesta.status_code == 200, respuesta.text
    return respuesta.json()


@pytest.mark.parametrize(
    "lecturas",
    [
        pytest.param([(-3, 1000), (1, 1040), (11, 1100)], id="contador creciente"),
        pytest.param([(-3, 1000), (1, 1040), (5, 10), (11, 60)], id="reinicio del contador"),
    ],
)
def test_el_reporte_informa_la_misma_produccion_que_el_resumen(db, cliente, lecturas):
    _data_up(db, *lecturas)
    _conteo_anterior(db, (-3, 0), (1, 7), (11, 9))  # el conteo por flancos no se suma ni se usa

    hoy = get_resumen_produccion_use_case(db).produccion.ejecutar("aut", MEDIANOCHE, AHORA)
    reporte = _reporte(cliente)

    assert hoy.unidades == 100
    assert (reporte["enpiTipo"], reporte["enpiValor"]) == ("energia_por_unidad", KWH / hoy.unidades)


def test_un_periodo_que_solo_tiene_el_conteo_anterior_se_informa_como_hueco(db, cliente):
    _conteo_anterior(db, (-3, 0), (1, 7), (11, 9))

    reporte = _reporte(cliente)

    assert reporte["enpiTipo"] == "solo_energia"
    assert any("contador total del Automate" in h for h in reporte["huecos"])


def _detalle(*lecturas: tuple[float, float], desde: float = 0):
    filas = [LecturaVariableAutomate("aut", 101, _h(h), valor, _h(h)) for h, valor in lecturas]
    return calcular_detalle(filas, _h(desde))


def test_la_serie_diaria_suma_el_total_y_omite_el_dia_sin_lectura_previa():
    # Medianoche UTC = -3 h. Lecturas los días 9, 10, 11 y 13: el 12 falta, así que el 13 abarca dos días.
    detalle = _detalle((-5, 100), (2, 130), (25, 180), (72, 300))

    assert detalle.por_dia == {date(2026, 3, 10): 30, date(2026, 3, 11): 50}
    assert detalle.total.unidades == 200

    completa = _detalle((-5, 100), (2, 130), (25, 180), (48, 20))
    assert sum(completa.por_dia.values()) == completa.total.unidades == 100


def test_el_primer_dia_cuenta_desde_el_inicio_de_la_ventana():
    detalle = _detalle((-10, 90), (-2, 100), (2, 130))

    assert detalle.por_dia == {date(2026, 3, 10): 30}


@pytest.mark.parametrize(
    "lecturas, motivo",
    [
        pytest.param([(1, 10), (11, 20)], "inicial", id="sin lectura previa"),
        pytest.param([(-24 * 8, 10), (11, 20)], "inicial", id="lectura previa de hace mas de 7 dias"),
        pytest.param([(-3, 10)], "final", id="sin lecturas en la ventana"),
        pytest.param([(-3, 100), (-2, 90), (11, 95)], "retrocedió", id="retroceso anterior sin recuperar"),
    ],
)
def test_sin_una_punta_firme_se_informa_el_hueco_y_no_un_valor(db, cliente, lecturas, motivo):
    _data_up(db, *lecturas)

    reporte = _reporte(cliente)

    assert reporte["enpiTipo"] == "solo_energia"
    assert any(motivo in h for h in reporte["huecos"])


def test_si_el_automate_dejo_de_publicar_a_mitad_del_periodo_falta_la_punta_final(db, cliente):
    _data_up(db, (-80, 10), (-60, 20))
    desde = (MEDIANOCHE - timedelta(hours=72)).isoformat()

    respuesta = cliente.get(
        "/api/v1/sge/plantas/planta-1/reporte-ejecutivo", params={"desde": desde, "hasta": AHORA.isoformat()}
    )

    assert any("(final) del contador" in h for h in respuesta.json()["huecos"])
