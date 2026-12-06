"""tests/unit/test_alta_equipo_sin_planta.py — El alta nunca informa OK sin dejar los equipos en la planta (#536)."""

import uuid

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from src.infrastructure.sqlalchemy.models import DeviceModel, FacilityModel, MachineModel, OrganizationModel
from tests.helpers.alta import AUTOMATE, PLANTA, SMARTPLUS, correr_alta
from tests.helpers.esquema import crear_esquema


@pytest.fixture()
def sesiones():
    engine = create_engine("sqlite://")
    crear_esquema(engine)
    return sessionmaker(bind=engine)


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

    correr_alta(sesiones)

    assert _plantas(sesiones) == {SMARTPLUS: PLANTA.id, AUTOMATE: PLANTA.id}
    assert capsys.readouterr().out.count("planta asignada") == 2


def test_el_dry_run_avisa_que_va_a_asignar_y_no_escribe(sesiones, capsys):
    _auto_registrar(sesiones, SMARTPLUS)

    correr_alta(sesiones, dry_run=True)

    assert _plantas(sesiones) == {SMARTPLUS: None}
    assert "Asignaría la planta" in capsys.readouterr().out


@pytest.mark.parametrize("ajeno", [SMARTPLUS, AUTOMATE])
def test_un_equipo_de_otra_planta_corta_el_alta_sin_escribir(sesiones, capsys, ajeno):
    _auto_registrar(sesiones, ajeno, "planta-ajena")

    with pytest.raises(SystemExit) as salida:
        correr_alta(sesiones)

    assert salida.value.code == 1
    assert _plantas(sesiones) == {ajeno: "planta-ajena"}
    with sesiones() as db:
        assert db.query(MachineModel).count() == 0
        assert db.get(FacilityModel, PLANTA.id) is None
    capturado = capsys.readouterr()
    assert "planta-ajena" in capturado.err and "[OK]" not in capturado.out
