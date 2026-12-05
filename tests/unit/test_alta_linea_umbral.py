"""tests/unit/test_alta_linea_umbral.py — Alta de una línea con umbral de marcha configurable (#543)."""

import uuid

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from src.infrastructure.sqlalchemy.models import DeviceModel, MachineModel
from tests.helpers.alta import PLANTA, correr_alta
from tests.helpers.esquema import crear_esquema


@pytest.fixture()
def sesiones():
    engine = create_engine("sqlite://")
    crear_esquema(engine)
    return sessionmaker(bind=engine)


def _maquinas(sesiones) -> list[tuple[str, float | None]]:
    with sesiones() as db:
        return [
            (m.name, float(m.on_threshold_w) if m.on_threshold_w is not None else None) for m in db.query(MachineModel)
        ]


def _renombrar_maquina(sesiones, **cambios) -> None:
    with sesiones() as db:
        for campo, valor in cambios.items():
            setattr(db.query(MachineModel).one(), campo, valor)
        db.commit()


def test_el_umbral_por_defecto_sigue_siendo_100_w(sesiones):
    correr_alta(sesiones)

    assert _maquinas(sesiones) == [("Maquina", 100.0)]


def test_se_puede_indicar_el_umbral_de_la_linea(sesiones):
    correr_alta(sesiones, umbral_marcha_w=750.0)

    assert _maquinas(sesiones) == [("Maquina", 750.0)]


def test_repetir_sin_umbral_no_pisa_uno_calibrado(sesiones):
    correr_alta(sesiones, umbral_marcha_w=750.0)

    correr_alta(sesiones)

    assert _maquinas(sesiones) == [("Maquina", 750.0)]


def test_repetir_con_umbral_lo_cambia_y_el_dry_run_solo_avisa(sesiones, capsys):
    correr_alta(sesiones)

    correr_alta(sesiones, umbral_marcha_w=900.0, dry_run=True)
    assert _maquinas(sesiones) == [("Maquina", 100.0)]
    assert "Cambiaría el umbral" in capsys.readouterr().out

    correr_alta(sesiones, umbral_marcha_w=900.0)
    assert _maquinas(sesiones) == [("Maquina", 900.0)]


def test_una_maquina_que_quedo_sin_umbral_recibe_el_de_defecto(sesiones):
    correr_alta(sesiones)
    _renombrar_maquina(sesiones, on_threshold_w=None)

    correr_alta(sesiones)

    assert _maquinas(sesiones) == [("Maquina", 100.0)]


def test_si_el_medidor_ya_tiene_otra_maquina_corta_sin_escribir(sesiones, capsys):
    correr_alta(sesiones)
    _renombrar_maquina(sesiones, name="Otra")

    with pytest.raises(SystemExit):
        correr_alta(sesiones, umbral_marcha_w=900.0)

    assert _maquinas(sesiones) == [("Otra", 100.0)]
    assert "Otra" in capsys.readouterr().err


def test_una_homonima_en_otro_medidor_de_la_organizacion_corta_elcorrer_alta(sesiones, capsys):
    otro = str(uuid.uuid4())
    correr_alta(sesiones)
    with sesiones() as db:
        db.add(DeviceModel(id=otro, device_uid="AABBCCDDEE09", name="otro", facility_id=PLANTA.id))
        db.query(MachineModel).one().device_id = otro
        db.commit()

    with pytest.raises(SystemExit):
        correr_alta(sesiones)

    assert len(_maquinas(sesiones)) == 1
    assert "otro equipo" in capsys.readouterr().err


@pytest.mark.parametrize("umbral", [0.0, -5.0, float("nan")])
def test_un_umbral_no_positivo_se_rechaza(sesiones, umbral):
    with pytest.raises(SystemExit):
        correr_alta(sesiones, umbral_marcha_w=umbral)

    with sesiones() as db:
        assert db.query(DeviceModel).count() == 0
