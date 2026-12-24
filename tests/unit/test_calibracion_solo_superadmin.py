"""tests/unit/test_calibracion_solo_superadmin.py — Editar un medidor no cambia su calibración (#328).

App completa con el repositorio SQLAlchemy real. La topología es un doble: declara la instalación del medidor, como el YAML.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any
from unittest.mock import MagicMock

import httpx
import pytest
from sqlalchemy import delete, select

from src.application.dtos.dispositivo_dto import DispositivoCreateDTO
from src.application.use_cases.gestionar_dispositivos import GestionarDispositivosUseCase
from src.domain.telemetria.entities import InstalacionMedidor
from src.infrastructure.fastapi import planta_ownership
from src.infrastructure.fastapi.dependencies import DispositivosConDatosMaestrosGateway, get_dispositivos_use_case
from src.infrastructure.sqlalchemy.models import AuditLogModel, DeviceModel
from src.infrastructure.sqlalchemy.repositories.calibracion_guardada_repository import MySQLLectorCalibracion
from src.infrastructure.sqlalchemy.repositories.dispositivos_repository import MySQLDispositivosRepository
from tests.helpers.asistencia import ORG, PLANTA, Entorno, entorno_asistencia

EQUIPO = f"equipo-{PLANTA}"
RUTA = f"/api/v1/dispositivos/{EQUIPO}"
CLIENTES = ["operador", "admin"]
DECLARADA = {"tipo_instalacion": "CONSUMO", "fases_con_ti": "R,S,T", "correccion_angular_fases": "R:-60,S:60"}
CAMBIOS: list[dict[str, Any]] = [
    {"invertido": True},
    {"orden_fases": ["S", "R", "T"]},
    {"ct_ratio": 40},
    {"tipo_instalacion": "GENERACION_FV"},
    {"fases_con_ti": "R"},
    {"ct_fases_invertidas": "R"},
    {"correccion_angular_fases": "R:-30"},
]


@pytest.fixture(scope="module")
def entorno() -> Iterator[Entorno]:
    with entorno_asistencia() as creado:
        yield creado


@pytest.fixture(params=[False, True], ids=["libre", "declarado"])
def equipo(request: pytest.FixtureRequest, entorno: Entorno, monkeypatch: pytest.MonkeyPatch) -> Iterator[Entorno]:
    """El mismo medidor, sin nada declarado y con la instalación declarada en el YAML."""
    monkeypatch.setattr("src.infrastructure.fastapi.device_ownership._resolver_organizacion_planta", lambda _: ORG)
    organizaciones = MagicMock(wraps=planta_ownership.repo_organizaciones_resuelto())
    instalacion = InstalacionMedidor(EQUIPO, tag_ubicacion="TGBT", **DECLARADA) if request.param else None
    organizaciones.obtener_instalacion_medidor = lambda _: instalacion
    organizaciones.obtener_nodos_unifilar = lambda _: []
    organizaciones.obtener_dispositivos_layout = lambda _: []
    organizaciones.obtener_por_id = lambda _: None
    repo = DispositivosConDatosMaestrosGateway(MySQLDispositivosRepository(entorno.db), organizaciones)
    entorno.app.dependency_overrides[get_dispositivos_use_case] = lambda: GestionarDispositivosUseCase(
        repo, organizaciones, lector_calibracion=MySQLLectorCalibracion(entorno.db)
    )
    fila = entorno.db.get_one(DeviceModel, EQUIPO)
    fila.name, fila.tag_location = "Original", "TGBT"
    fila.installation_type, fila.phases_with_ct = "CONSUMO", "R,S,T"
    fila.ct_inverted_phases, fila.ct_phase_angle_offsets = "", ""
    fila.invertido, fila.orden_fases = False, None
    entorno.db.execute(delete(AuditLogModel))
    entorno.db.commit()
    yield entorno


def _editar(entorno: Entorno, rol: str, **cambios: Any) -> httpx.Response:
    return entorno.como(rol).patch(RUTA, json=cambios)


def _fila(entorno: Entorno) -> DeviceModel:
    entorno.db.expire_all()
    return entorno.db.get_one(DeviceModel, EQUIPO)


def _cuerpo_de_la_app(entorno: Entorno, rol: str) -> dict[str, Any]:
    """Lo que manda DeviceSettingsModal.vue de la app publicada: lee el equipo y devuelve todos los campos."""
    d = entorno.como(rol).get(RUTA).json()
    return {
        "nombre": d["nombre"],
        "ubicacion_tag": d["ubicacion_tag"] or None,
        "numero_serie": d["numero_serie"] or None,
        "tipo_instalacion": d["tipo_instalacion"] or "3P4W",
        "fases_con_ti": d["fases_con_ti"] or "R,S,T",
        "categoria_tarifaria": d["categoria_tarifaria"] or None,
        "invertido": d["invertido"] or False,
        "orden_fases": d["orden_fases"] or None,
    }


@pytest.mark.parametrize("rol", [*CLIENTES, "superadmin"])
def test_cambiar_solo_el_nombre_desde_la_app_publicada(equipo: Entorno, rol: str) -> None:
    res = _editar(equipo, rol, **{**_cuerpo_de_la_app(equipo, rol), "nombre": "Nuevo"})

    assert res.status_code == 200, res.text
    assert _fila(equipo).name == "Nuevo"
    acciones = equipo.db.scalars(select(AuditLogModel.accion)).all()
    assert "CALIBRACION_ACTUALIZADA" not in acciones


@pytest.mark.parametrize("rol", CLIENTES)
@pytest.mark.parametrize("cambio", CAMBIOS, ids=lambda c: next(iter(c)))
def test_un_cliente_no_cambia_la_calibracion(equipo: Entorno, rol: str, cambio: dict[str, Any]) -> None:
    """403 también con el campo declarado en el YAML, y sin guardar nada del pedido."""
    res = _editar(equipo, rol, nombre="Nuevo", **cambio)

    assert res.status_code == 403
    assert next(iter(cambio)) in res.json()["detail"]
    assert _fila(equipo).name == "Original"


@pytest.mark.parametrize("cambio", CAMBIOS[:3], ids=lambda c: next(iter(c)))
def test_datamaq_cambia_por_la_ruta_de_calibracion_lo_que_esta_no_guarda(
    equipo: Entorno, cambio: dict[str, Any]
) -> None:
    res = _editar(equipo, "superadmin", **cambio)

    assert res.status_code == 422
    assert "/calibracion" in res.json()["detail"]
    assert equipo.db.scalars(select(AuditLogModel).where(AuditLogModel.categoria == "METROLOGIA")).all() == []


@pytest.mark.parametrize("equipo", [False], indirect=True, ids=["libre"])
def test_datamaq_cambia_el_resto_y_queda_auditado_lo_que_se_guardo(equipo: Entorno) -> None:
    res = _editar(equipo, "superadmin", fases_con_ti="R", tipo_instalacion=" generacion_fv ")

    assert res.status_code == 200, res.text
    fila = _fila(equipo)
    assert (fila.phases_with_ct, fila.installation_type) == ("R", "GENERACION_FV")
    registro = equipo.db.scalars(select(AuditLogModel).where(AuditLogModel.categoria == "METROLOGIA")).one()
    assert registro.metadatos == {
        "tipo_instalacion": {"anterior": "CONSUMO", "nuevo": "GENERACION_FV"},
        "fases_con_ti": {"anterior": "R,S,T", "nuevo": "R"},
    }


@pytest.mark.parametrize("equipo", [True], indirect=True, ids=["declarado"])
@pytest.mark.parametrize("cambio", [{"fases_con_ti": "R"}, {"ubicacion_tag": "Otro"}], ids=lambda c: next(iter(c)))
def test_lo_declarado_en_el_yaml_no_lo_cambia_ni_datamaq(equipo: Entorno, cambio: dict[str, Any]) -> None:
    res = _editar(equipo, "superadmin", **cambio)
    assert res.status_code == 422
    assert "Gestionado por YAML" in res.json()["detail"]


@pytest.mark.parametrize(
    "igual",
    [
        {"fases_con_ti": " t, s ,r "},
        {"fases_con_ti": ""},
        {"ct_fases_invertidas": " "},
        {"orden_fases": []},
        {"orden_fases": ["r", "s", "t"]},
        {"tipo_instalacion": "consumo"},
        {"tipo_instalacion": ""},
        {"invertido": False},
    ],
    ids=str,
)
def test_el_mismo_valor_escrito_distinto_no_es_un_cambio(equipo: Entorno, igual: dict[str, Any]) -> None:
    assert _editar(equipo, "operador", nombre="Nuevo", **igual).status_code == 200
    fila = _fila(equipo)
    assert (fila.name, fila.phases_with_ct, fila.installation_type) == ("Nuevo", "R,S,T", "CONSUMO")


@pytest.mark.parametrize("equipo", [True], indirect=True, ids=["declarado"])
def test_la_correccion_angular_no_depende_del_orden(equipo: Entorno) -> None:
    assert _editar(equipo, "operador", correccion_angular_fases="s:60, R: -60").status_code == 200


@pytest.mark.parametrize("equipo", [False], indirect=True, ids=["libre"])
@pytest.mark.parametrize("tipo", ["3P4W", "3P3W", "GENERACION", "SOLAR"])
def test_no_acepta_un_tipo_que_el_codigo_no_lee(equipo: Entorno, tipo: str) -> None:
    assert _editar(equipo, "superadmin", tipo_instalacion=tipo).status_code == 422
    assert _fila(equipo).installation_type == "CONSUMO"
    with pytest.raises(ValueError, match="GENERACION_FV"):
        DispositivoCreateDTO(device_uid="AABBCCDDEE09", tipo_instalacion=tipo)


@pytest.mark.parametrize("equipo", [False], indirect=True, ids=["libre"])
def test_un_tipo_viejo_ya_cargado_no_impide_editar_el_nombre(equipo: Entorno) -> None:
    _fila(equipo).installation_type = "3P4W"
    equipo.db.commit()
    assert _editar(equipo, "operador", nombre="Nuevo", tipo_instalacion="3P4W").status_code == 200
    assert _fila(equipo).installation_type == "3P4W"


def test_el_alta_acepta_los_tipos_conocidos() -> None:
    assert DispositivoCreateDTO(device_uid="AABBCCDDEE09", tipo_instalacion="1p2w").tipo_instalacion == "1P2W"


def _calibrar(entorno: Entorno) -> None:
    cuerpo = {"invertido": True, "orden_fases": "R-T-S", "motivo": "Contraste en planta"}
    assert entorno.como("superadmin").patch(f"{RUTA}/calibracion", json=cuerpo).status_code == 200


def test_lo_calibrado_se_ve_al_leer_el_equipo(equipo: Entorno) -> None:
    _calibrar(equipo)
    cliente = equipo.como("superadmin")
    listado = next(d for d in cliente.get("/api/v1/dispositivos").json() if d["id"] == EQUIPO)
    for leido in (cliente.get(RUTA).json(), listado):
        assert (leido["invertido"], leido["orden_fases"]) == (True, ["R", "T", "S"])


def test_guardar_el_nombre_no_pisa_la_calibracion(equipo: Entorno) -> None:
    _calibrar(equipo)

    res = _editar(equipo, "operador", **{**_cuerpo_de_la_app(equipo, "operador"), "nombre": "Nuevo"})

    assert res.status_code == 200, res.text
    assert (res.json()["invertido"], res.json()["orden_fases"]) == (True, ["R", "T", "S"])
    fila = _fila(equipo)
    assert (fila.name, fila.invertido, fila.orden_fases) == ("Nuevo", True, "R-T-S")


def test_un_cliente_tampoco_deshace_la_calibracion(equipo: Entorno) -> None:
    _calibrar(equipo)
    assert _editar(equipo, "operador", invertido=False).status_code == 403
    assert _editar(equipo, "operador", orden_fases=["R", "S", "T"]).status_code == 403


def test_la_ingesta_no_recibe_la_calibracion_por_dos_caminos(equipo: Entorno) -> None:
    """La medición la toma de la caché de calibración. Si además viniera en el equipo, cambiaría la energía."""
    _calibrar(equipo)
    repo = MySQLDispositivosRepository(equipo.db)
    for dispositivo in (repo.obtener_por_id(EQUIPO), *repo.listar(PLANTA)):
        assert dispositivo is not None
        assert (dispositivo.invertido, dispositivo.orden_fases) == (False, None)
