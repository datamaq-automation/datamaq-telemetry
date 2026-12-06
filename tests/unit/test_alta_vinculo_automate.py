"""tests/unit/test_alta_vinculo_automate.py — El alta vincula el Automate y la unidad a la máquina (#547)."""

import uuid

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from src.infrastructure.sqlalchemy.models import DeviceModel, MachineModel
from tests.helpers.alta import AUTOMATE, PLANTA, correr_alta
from tests.helpers.esquema import crear_esquema


@pytest.fixture()
def sesiones():
    engine = create_engine("sqlite://")
    crear_esquema(engine)
    return sessionmaker(bind=engine)


def _vinculo(sesiones) -> tuple[str | None, str | None]:
    """(MAC del Automate vinculado, unidad) de la única máquina."""
    with sesiones() as db:
        maquina = db.query(MachineModel).one()
        automate = db.get(DeviceModel, maquina.automate_device_id) if maquina.automate_device_id else None
        return (automate.device_uid if automate else None, maquina.production_unit)


def _editar_maquina(sesiones, **cambios) -> None:
    with sesiones() as db:
        for campo, valor in cambios.items():
            setattr(db.query(MachineModel).one(), campo, valor)
        db.commit()


def _otro_equipo(sesiones, uid: str) -> str:
    nuevo = str(uuid.uuid4())
    with sesiones() as db:
        db.add(DeviceModel(id=nuevo, device_uid=uid, name=uid, facility_id=PLANTA.id))
        db.commit()
    return nuevo


def test_el_alta_vincula_el_automate_sin_inventar_unidad(sesiones):
    correr_alta(sesiones)

    assert _vinculo(sesiones) == (AUTOMATE, None)


def test_la_unidad_se_declara_y_repetir_sin_ella_la_conserva(sesiones, capsys):
    correr_alta(sesiones, unidad="bolsas")
    correr_alta(sesiones)

    assert _vinculo(sesiones) == (AUTOMATE, "bolsas")
    assert "ya vinculado" in capsys.readouterr().out


def test_una_maquina_anterior_al_vinculo_lo_recibe_y_el_dry_run_solo_avisa(sesiones, capsys):
    correr_alta(sesiones)
    _editar_maquina(sesiones, automate_device_id=None)

    correr_alta(sesiones, unidad="bolsas", dry_run=True)
    assert _vinculo(sesiones) == (None, None)
    assert "Vincularía el Automate" in capsys.readouterr().out

    correr_alta(sesiones, unidad="bolsas")
    assert _vinculo(sesiones) == (AUTOMATE, "bolsas")


def test_el_dry_run_de_un_alta_nueva_no_escribe(sesiones, capsys):
    correr_alta(sesiones, dry_run=True)

    with sesiones() as db:
        assert db.query(MachineModel).count() == 0
    assert "Vincularía el Automate" in capsys.readouterr().out


def test_no_reemplaza_un_automate_ya_vinculado_ni_escribe(sesiones, capsys):
    correr_alta(sesiones)
    otro = _otro_equipo(sesiones, "AABBCCDDEE09")
    _editar_maquina(sesiones, automate_device_id=otro)

    with pytest.raises(SystemExit):
        correr_alta(sesiones, unidad="bolsas", umbral_marcha_w=900.0)

    assert _vinculo(sesiones) == ("AABBCCDDEE09", None)
    with sesiones() as db:
        assert float(db.query(MachineModel).one().on_threshold_w) == 100.0
    assert "otro Automate" in capsys.readouterr().err


def test_un_automate_de_otra_maquina_corta_sin_escribir(sesiones, capsys):
    correr_alta(sesiones)
    medidor = _otro_equipo(sesiones, "AABBCCDDEE09")
    _editar_maquina(sesiones, device_id=medidor, name="Otra")

    with pytest.raises(SystemExit):
        correr_alta(sesiones)

    with sesiones() as db:
        assert db.query(MachineModel).count() == 1
    assert "ya está vinculado a la máquina 'Otra'" in capsys.readouterr().err


@pytest.mark.parametrize("unidad", ["", "   ", "x" * 21])
def test_una_unidad_invalida_se_rechaza(sesiones, unidad):
    with pytest.raises(SystemExit):
        correr_alta(sesiones, unidad=unidad)

    with sesiones() as db:
        assert db.query(DeviceModel).count() == 0
