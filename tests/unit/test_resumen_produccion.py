"""tests/unit/test_resumen_produccion.py — GET /api/v1/produccion/maquinas/{id}/resumen (#547). Datos sintéticos."""

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from src.application.use_cases.calcular_produccion_automate import CalcularProduccionAutomateUseCase
from src.application.use_cases.consultar_resumen_produccion import (
    ConsultarResumenProduccionUseCase,
    inicio_del_dia_local,
)
from src.domain.automate.entities import LecturaVariableAutomate
from src.domain.automate.produccion import PuntoContador, calcular_produccion, ultima_del_contador
from src.domain.automate.value_objects import VariablesAutomate
from src.domain.disponibilidad.exceptions import MaquinaNoEncontradaError
from src.domain.telemetria.entities import Planta
from src.infrastructure.fastapi import device_ownership
from src.infrastructure.fastapi.dependencies import get_usuario_actual
from src.infrastructure.fastapi.dependencies_produccion import get_resumen_produccion_use_case
from src.infrastructure.fastapi.server import create_app
from src.infrastructure.settings.config import get_settings
from src.infrastructure.sqlalchemy.database import get_db_session
from src.infrastructure.sqlalchemy.models import DeviceModel, FacilityModel, MachineModel, OrganizationModel
from src.infrastructure.sqlalchemy.mysql_repositories import MySQLDispositivosRepository, MySQLMaquinasRepository
from src.infrastructure.sqlalchemy.repositories.lecturas_variable_automate_repository import (
    MySQLLecturasVariableAutomateRepository,
)
from tests.helpers.esquema import crear_esquema

# 15:00 UTC = 12:00 en Buenos Aires; la medianoche local fue a las 03:00 UTC.
AHORA = datetime(2026, 3, 10, 15, 0, tzinfo=timezone.utc)
MEDIANOCHE = datetime(2026, 3, 10, 3, 0, tzinfo=timezone.utc)
TOTAL, DIARIO = 101, 105


def _l(t: datetime, valor: float, variable: int = TOTAL, confiable: bool = True) -> LecturaVariableAutomate:
    return LecturaVariableAutomate("aut", variable, t, valor, t, confiable)


def _h(horas: float) -> datetime:
    return MEDIANOCHE + timedelta(hours=horas)


# --- dominio ---


def test_sin_lecturas_no_se_sabe():
    resultado = calcular_produccion([], MEDIANOCHE)

    assert (resultado.unidades, resultado.base, resultado.lecturas) == (None, None, 0)


def test_una_sola_lectura_sin_base_previa_no_se_sabe_y_queda_como_base():
    resultado = calcular_produccion([_l(_h(1), 500)], MEDIANOCHE)

    assert (resultado.unidades, resultado.base, resultado.lecturas) == (None, PuntoContador(500, _h(1)), 1)


def test_con_base_anterior_y_sin_lecturas_en_la_ventana_no_se_sabe():
    resultado = calcular_produccion([_l(_h(-2), 500)], MEDIANOCHE)

    assert (resultado.unidades, resultado.base, resultado.lecturas) == (None, PuntoContador(500, _h(-2)), 0)


def test_cero_solo_con_base_y_sin_incremento():
    resultado = calcular_produccion([_l(_h(-1), 500), _l(_h(1), 500)], MEDIANOCHE)

    assert (resultado.unidades, resultado.lecturas) == (0.0, 1)


def test_la_base_es_la_ultima_anterior_y_no_cuenta_en_lecturas():
    lecturas = [_l(_h(-5), 100), _l(_h(-4), 110), _l(_h(1), 130)]

    resultado = calcular_produccion(lecturas, MEDIANOCHE)

    assert (resultado.unidades, resultado.base, resultado.lecturas) == (20.0, PuntoContador(110, _h(-4)), 1)


def test_sin_base_anterior_se_cuenta_desde_la_primera_de_la_ventana():
    resultado = calcular_produccion([_l(_h(2), 100), _l(_h(3), 130)], MEDIANOCHE)

    assert (resultado.unidades, resultado.base, resultado.lecturas) == (30.0, PuntoContador(100, _h(2)), 2)


def test_una_lectura_justo_a_medianoche_es_de_hoy():
    resultado = calcular_produccion([_l(_h(-1), 100), _l(MEDIANOCHE, 104)], MEDIANOCHE)

    assert (resultado.unidades, resultado.lecturas) == (4.0, 1)


def test_dos_valores_con_la_misma_marca_dan_una_base_y_una_ultima_deterministas():
    lecturas = [_l(_h(-1), 12), _l(_h(-1), 10)]

    assert calcular_produccion(lecturas, MEDIANOCHE).base == PuntoContador(12, _h(-1))
    ultima = ultima_del_contador(lecturas)
    assert ultima is not None and ultima.valor == 12


def test_la_ultima_tras_un_reinicio_en_el_mismo_segundo_es_el_valor_reiniciado():
    ultima = ultima_del_contador([_l(_h(1), 999), _l(_h(2), 0), _l(_h(2), 1000)])

    assert ultima is not None and ultima.valor == 0


@pytest.mark.parametrize(
    ("ahora", "zona", "esperado"),
    [
        (datetime(2026, 3, 10, 2, 59, tzinfo=timezone.utc), "America/Argentina/Buenos_Aires", (3, 9, 3)),
        # Santiago adelanta a las 24:00 del 5 de septiembre: la medianoche del 6 no existe.
        (datetime(2026, 9, 6, 12, 0, tzinfo=timezone.utc), "America/Santiago", (9, 6, 4)),
        # La Habana atrasa a la 01:00 del 1 de noviembre: la medianoche ocurre dos veces, vale la primera.
        (datetime(2026, 11, 1, 12, 0, tzinfo=timezone.utc), "America/Havana", (11, 1, 4)),
        # Madrid, día en horario de verano.
        (datetime(2026, 7, 1, 12, 0, tzinfo=timezone.utc), "Europe/Madrid", (6, 30, 22)),
    ],
)
def test_medianoche_local(ahora, zona, esperado):
    mes, dia, hora = esperado

    assert inicio_del_dia_local(ahora, zona) == datetime(2026, mes, dia, hora, tzinfo=timezone.utc)


# --- caso de uso y API sobre SQLite ---


class Organizaciones:
    def __init__(self, zona: str | None = None) -> None:
        self.zona = zona

    def obtener_planta_por_id(self, planta_id):
        org = {"planta-a": "org-a", "planta-a2": "org-a", "planta-b": "org-b"}.get(planta_id)
        return Planta(id=planta_id, organizacion_id=org, nombre=planta_id, zona_horaria=self.zona) if org else None


@pytest.fixture()
def db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    crear_esquema(engine)
    with sessionmaker(bind=engine)() as sesion:
        for org, planta in (("org-a", "planta-a"), ("org-a", "planta-a2"), ("org-b", "planta-b")):
            if sesion.get(OrganizationModel, org) is None:
                sesion.add(OrganizationModel(id=org))
            sesion.add(FacilityModel(id=planta, organization_id=org, name=planta))
        for dev, uid in (("med", "AABBCCDDEE01"), ("aut", "AABBCCDDEE02")):
            sesion.add(DeviceModel(id=dev, device_uid=uid, name=dev, facility_id="planta-a"))
        sesion.add(MachineModel(id="maq", device_id="med", name="Linea", automate_device_id="aut"))
        sesion.commit()
        yield sesion


def _guardar(db, *lecturas: LecturaVariableAutomate) -> None:
    repo = MySQLLecturasVariableAutomateRepository(db)
    for lectura in lecturas:
        assert repo.guardar(lectura)


def _use_case(db, zona: str | None = None, total: int = TOTAL) -> ConsultarResumenProduccionUseCase:
    variables = VariablesAutomate(total=total, diario=DIARIO)
    return ConsultarResumenProduccionUseCase(
        MySQLMaquinasRepository(db),
        MySQLDispositivosRepository(db),
        Organizaciones(zona),
        CalcularProduccionAutomateUseCase(MySQLLecturasVariableAutomateRepository(db), variables),
    )


def _editar(db, modelo, clave: str, **cambios) -> None:
    fila = db.get(modelo, clave)
    for campo, valor in cambios.items():
        setattr(fila, campo, valor)
    db.commit()


def test_ok_total_y_hoy_salen_del_contador_total(db):
    _guardar(db, _l(_h(-3), 1000), _l(_h(1), 1040), _l(_h(2), 1100, confiable=False), _l(_h(2), 7, variable=DIARIO))
    _editar(db, MachineModel, "maq", production_unit="bolsas")

    r = _use_case(db).ejecutar("maq", AHORA)

    assert (r.estado.value, r.unidad, r.zona_horaria) == ("OK", "bolsas", "America/Argentina/Buenos_Aires")
    assert (r.total.unidades, r.total.leido_en, r.ultima_lectura_en) == (1100, _h(2), _h(2))
    assert (r.hoy.unidades, r.hoy.desde, r.hoy.hasta, r.hoy.base_en) == (100, MEDIANOCHE, AHORA, _h(-3))
    assert (r.hoy.lecturas, r.hoy.reinicios, r.hoy.retrocesos, r.hora_confiable) == (2, 0, 0, False)


def test_la_variable_del_total_es_configurable(db):
    _guardar(db, _l(_h(1), 3, variable=201), _l(_h(2), 8, variable=201))

    r = _use_case(db, total=201).ejecutar("maq", AHORA)

    assert (r.total.unidades, r.hoy.unidades) == (8, 5)


def test_el_dia_es_el_de_la_zona_de_la_planta(db):
    # 01:00 UTC del día 10 es "ayer" en Buenos Aires y "hoy" en Madrid.
    _guardar(db, _l(_h(-3), 10), _l(_h(-2), 15))

    assert _use_case(db).ejecutar("maq", AHORA).hoy.unidades is None
    madrid = _use_case(db, "Europe/Madrid").ejecutar("maq", AHORA)
    assert (madrid.zona_horaria, madrid.hoy.unidades) == ("Europe/Madrid", 5)


def test_sin_datos(db):
    r = _use_case(db).ejecutar("maq", AHORA)

    assert r.estado.value == "SIN_DATOS"
    assert (r.total.unidades, r.total.leido_en, r.hoy.unidades, r.hoy.base_en) == (None, None, None, None)
    assert (r.ultima_lectura_en, r.hora_confiable, r.unidad, r.hoy.lecturas) == (None, None, None, 0)


def test_con_lecturas_solo_de_dias_anteriores_el_total_se_informa_y_hoy_no(db):
    _guardar(db, _l(_h(-30), 900))

    r = _use_case(db).ejecutar("maq", AHORA)

    assert (r.estado.value, r.total.unidades, r.hoy.unidades, r.hoy.base_en) == ("OK", 900, None, _h(-30))


@pytest.mark.parametrize("planta_del_automate", ["planta-a2", "planta-b", None])
def test_un_automate_fuera_de_la_planta_no_se_muestra(db, planta_del_automate):
    _guardar(db, _l(_h(1), 10), _l(_h(2), 20))
    _editar(db, DeviceModel, "aut", facility_id=planta_del_automate)

    r = _use_case(db).ejecutar("maq", AHORA)

    assert (r.estado.value, r.total.unidades, r.hoy.unidades) == ("SIN_EQUIPO", None, None)


def test_sin_automate_vinculado(db):
    _editar(db, MachineModel, "maq", automate_device_id=None)

    assert _use_case(db).ejecutar("maq", AHORA).estado.value == "SIN_EQUIPO"


def test_maquina_inexistente(db):
    with pytest.raises(MaquinaNoEncontradaError):
        _use_case(db).ejecutar(str(uuid.uuid4()), AHORA)


def _cliente(db, monkeypatch, claims: dict | None) -> TestClient:
    monkeypatch.setattr(device_ownership, "repo_organizaciones_resuelto", lambda: Organizaciones())
    monkeypatch.setattr(device_ownership, "repo_dispositivos_resuelto", lambda s: MySQLDispositivosRepository(s))
    monkeypatch.setattr(get_settings(), "AUTH_REQUIRED", True)
    app = create_app()
    app.dependency_overrides[get_db_session] = lambda: db
    app.dependency_overrides[get_resumen_produccion_use_case] = lambda: _use_case(db)
    if claims is not None:
        app.dependency_overrides[get_usuario_actual] = lambda: claims
    app.dependency_overrides[device_ownership.get_acceso_plantas_use_case] = lambda: None
    return TestClient(app)


def _pedir(cliente: TestClient, maquina_id: str = "maq"):
    return cliente.get(f"/api/v1/produccion/maquinas/{maquina_id}/resumen")


def test_la_organizacion_duena_ve_el_resumen_con_nulos_explicitos_y_fechas_con_zona(db, monkeypatch):
    respuesta = _pedir(_cliente(db, monkeypatch, {"sub": "u", "rol": "operador", "org": "org-a"}))

    assert respuesta.status_code == 200
    cuerpo = respuesta.json()
    assert set(cuerpo) == {
        "maquina_id",
        "estado",
        "unidad",
        "zona_horaria",
        "total",
        "hoy",
        "ultima_lectura_en",
        "hora_confiable",
    }
    assert cuerpo["total"] == {"unidades": None, "leido_en": None}
    assert set(cuerpo["hoy"]) == {"unidades", "desde", "hasta", "base_en", "lecturas", "reinicios", "retrocesos"}
    assert cuerpo["hoy"]["desde"].endswith("Z") and cuerpo["hoy"]["hasta"].endswith("Z")


@pytest.mark.parametrize("org", ["org-b", None])
def test_otra_organizacion_recibe_404(db, monkeypatch, org):
    respuesta = _pedir(_cliente(db, monkeypatch, {"sub": "u", "rol": "operador", "org": org}))

    assert (respuesta.status_code, respuesta.json()["detail"]) == (404, "maquina_no_encontrada")


@pytest.mark.parametrize("rol", ["operador", "superadmin"])
def test_maquina_inexistente_da_404(db, monkeypatch, rol):
    respuesta = _pedir(_cliente(db, monkeypatch, {"sub": "u", "rol": rol, "org": "org-a"}), "no-existe")

    assert respuesta.status_code == 404


def test_sin_sesion_se_rechaza(db, monkeypatch):
    assert _pedir(_cliente(db, monkeypatch, None)).status_code == 401
