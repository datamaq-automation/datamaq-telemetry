"""tests/unit/test_alta_equipo_sin_planta.py — El alta nunca informa OK sin dejar los equipos en la planta (#536)."""

import importlib.util
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from src.domain.telemetria.entities import Organizacion
from src.infrastructure.sqlalchemy.models import DeviceModel, FacilityModel, MachineModel, OrganizationModel
from tests.helpers.esquema import crear_esquema

SMARTPLUS = "AABBCCDDEE01"
AUTOMATE = "AABBCCDDEE02"
ORG = Organizacion(id="org-prueba", nombre="Cliente Prueba")
PLANTA = SimpleNamespace(id="planta-prueba", nombre="Planta Prueba", organizacion_id=ORG.id)


class _Organizaciones:
    def listar_organizaciones(self):
        return [ORG]

    def obtener_por_id(self, organizacion_id):
        return ORG

    def listar_plantas(self, organizacion_id=None):
        return [PLANTA]

    def obtener_planta_por_id(self, planta_id):
        return PLANTA if planta_id == PLANTA.id else None

    def obtener_nodos_unifilar(self, planta_id):
        return []

    def obtener_zonas_planta(self, planta_id):
        return []

    def obtener_dispositivos_layout(self, planta_id):
        return []

    def obtener_instalacion_medidor(self, dispositivo_id):
        return None

    def obtener_lineas_base_planta(self, planta_id):
        return []


@pytest.fixture()
def sesiones():
    engine = create_engine("sqlite://")
    crear_esquema(engine)
    return sessionmaker(bind=engine)


def _alta(sesiones, **kwargs):
    ruta = Path(__file__).resolve().parents[2] / "scripts" / "provision_confeccionadora.py"
    spec = importlib.util.spec_from_file_location("provision_confeccionadora", ruta)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    modulo.provisionar_planta_y_maquina(
        SMARTPLUS,
        AUTOMATE,
        ORG.nombre,
        PLANTA.nombre,
        "Maquina",
        session_factory=sesiones,
        repo_orgs=_Organizaciones(),
        **kwargs,
    )


def _auto_registrar(sesiones, uid: str, planta_id: str | None = None) -> None:
    with sesiones() as db:
        if planta_id and db.get(FacilityModel, planta_id) is None:
            db.add(OrganizationModel(id="org-ajena"))
            db.add(FacilityModel(id=planta_id, organization_id="org-ajena", name="Ajena"))
        db.add(DeviceModel(id=str(uuid.uuid4()), device_uid=uid, name="auto", facility_id=planta_id))
        db.commit()


def _plantas(sesiones) -> dict[str, str | None]:
    with sesiones() as db:
        return {d.device_uid.replace(":", ""): d.facility_id for d in db.query(DeviceModel)}


def test_el_alta_asigna_la_planta_a_los_equipos_auto_registrados(sesiones, capsys):
    _auto_registrar(sesiones, SMARTPLUS)
    _auto_registrar(sesiones, AUTOMATE)

    _alta(sesiones)

    assert _plantas(sesiones) == {SMARTPLUS: PLANTA.id, AUTOMATE: PLANTA.id}
    assert capsys.readouterr().out.count("planta asignada") == 2


def test_el_dry_run_avisa_que_va_a_asignar_y_no_escribe(sesiones, capsys):
    _auto_registrar(sesiones, SMARTPLUS)

    _alta(sesiones, dry_run=True)

    assert _plantas(sesiones) == {SMARTPLUS: None}
    assert "Asignaría la planta" in capsys.readouterr().out


@pytest.mark.parametrize("ajeno", [SMARTPLUS, AUTOMATE])
def test_un_equipo_de_otra_planta_corta_el_alta_sin_escribir(sesiones, capsys, ajeno):
    _auto_registrar(sesiones, ajeno, "planta-ajena")

    with pytest.raises(SystemExit) as salida:
        _alta(sesiones)

    assert salida.value.code == 1
    assert _plantas(sesiones) == {ajeno: "planta-ajena"}
    with sesiones() as db:
        assert db.query(MachineModel).count() == 0
        assert db.get(FacilityModel, PLANTA.id) is None
    capturado = capsys.readouterr()
    assert "planta-ajena" in capturado.err and "[OK]" not in capturado.out
