"""tests/unit/test_loads_contactores_dominio.py — Conexión de una carga con el autómata (issue #289, punto 1).

Entidad, validación del canal y caso de uso de actualización, con un repositorio en memoria.
"""

import dataclasses

import pytest

from src.application.dtos.carga_dto import CargaUpdateDTO
from src.application.use_cases.gestionar_cargas import GestionarCargasUseCase
from src.domain.cargas.entities import Carga
from src.domain.cargas.exceptions import CanalAutomateInvalidoError, CanalAutomateYaAsignadoError
from src.domain.cargas.ports import RepositorioCargasPort
from src.domain.cargas.value_objects import FormaArranque, TipoProcesoCarga

AUTOMATE = "auto-uuid-1"
MEDIDOR = "medidor-uuid-1"


def _carga(id_: str, **extra) -> Carga:
    return Carga(id=id_, dispositivo_id=MEDIDOR, nombre=f"Motor {id_}", **extra)


class RepositorioCargasEnMemoria(RepositorioCargasPort):
    """Guarda copias, como una base: un cambio en memoria no se persiste si el caso de uso no llega a `guardar`."""

    def __init__(self, *cargas: Carga) -> None:
        self._cargas = {c.id: dataclasses.replace(c) for c in cargas}

    def obtener_por_id(self, carga_id: str) -> Carga | None:
        carga = self._cargas.get(carga_id)
        return dataclasses.replace(carga) if carga else None

    def obtener_por_nombre(self, dispositivo_id: str, nombre: str) -> Carga | None:
        return next((dataclasses.replace(c) for c in self._cargas.values() if c.nombre == nombre), None)

    def listar_por_dispositivo(self, dispositivo_id: str, solo_activas: bool = False) -> list[Carga]:
        return [dataclasses.replace(c) for c in self._cargas.values() if c.dispositivo_id == dispositivo_id]

    def listar(self) -> list[Carga]:
        return [dataclasses.replace(c) for c in self._cargas.values()]

    def guardar(self, carga: Carga) -> Carga:
        self._cargas[carga.id] = dataclasses.replace(carga)
        return dataclasses.replace(carga)


def test_carga_sin_automate_sigue_siendo_valida() -> None:
    carga = _carga("bomba-1")
    assert carga.canal_entrada is None
    assert carga.automate_device_id is None
    assert carga.tipo_proceso is None
    assert carga.forma_arranque is None


def test_carga_con_canal_y_automate_es_valida() -> None:
    carga = _carga(
        "bomba-1",
        automate_device_id=AUTOMATE,
        canal_entrada=12,
        tipo_proceso=TipoProcesoCarga.BOMBA_PASTA,
        forma_arranque=FormaArranque.ESTRELLA_TRIANGULO,
    )
    assert carga.canal_entrada == 12


@pytest.mark.parametrize("canal", [0, 13, -1])
def test_canal_fuera_de_1_a_12_se_rechaza(canal: int) -> None:
    with pytest.raises(CanalAutomateInvalidoError):
        _carga("bomba-1", automate_device_id=AUTOMATE, canal_entrada=canal)


def test_canal_sin_automate_se_rechaza() -> None:
    with pytest.raises(CanalAutomateInvalidoError):
        _carga("bomba-1", canal_entrada=3)


def test_validar_conexion_detecta_mutacion_invalida() -> None:
    carga = _carga("bomba-1", automate_device_id=AUTOMATE, canal_entrada=3)
    carga.canal_entrada = 99
    with pytest.raises(CanalAutomateInvalidoError):
        carga.validar_conexion_automate()


def test_actualizacion_asigna_canal_y_proceso() -> None:
    repo = RepositorioCargasEnMemoria(_carga("bomba-1"))
    uso = GestionarCargasUseCase(repo)

    resultado = uso.actualizar_carga(
        "bomba-1",
        CargaUpdateDTO(
            nodo_alimentacion_id="node-trafo-2",
            automate_device_id=AUTOMATE,
            canal_entrada=5,
            tipo_proceso=TipoProcesoCarga.BOMBA_AGUA,
            forma_arranque=FormaArranque.DIRECTO,
        ),
    )

    assert resultado.canal_entrada == 5
    assert resultado.automate_device_id == AUTOMATE
    assert resultado.tipo_proceso == TipoProcesoCarga.BOMBA_AGUA
    assert resultado.forma_arranque == FormaArranque.DIRECTO


def test_actualizacion_rechaza_canal_ya_usado_por_otra_carga() -> None:
    ocupante = _carga("bomba-1", automate_device_id=AUTOMATE, canal_entrada=5)
    repo = RepositorioCargasEnMemoria(ocupante, _carga("bomba-2"))
    uso = GestionarCargasUseCase(repo)

    with pytest.raises(CanalAutomateYaAsignadoError):
        uso.actualizar_carga("bomba-2", CargaUpdateDTO(automate_device_id=AUTOMATE, canal_entrada=5))


def test_actualizacion_permite_repetir_el_mismo_canal_en_la_misma_carga() -> None:
    repo = RepositorioCargasEnMemoria(_carga("bomba-1", automate_device_id=AUTOMATE, canal_entrada=5))
    uso = GestionarCargasUseCase(repo)

    resultado = uso.actualizar_carga("bomba-1", CargaUpdateDTO(canal_entrada=5))

    assert resultado.canal_entrada == 5


def test_actualizacion_con_canal_fuera_de_rango_no_guarda_nada() -> None:
    repo = RepositorioCargasEnMemoria(_carga("bomba-1", automate_device_id=AUTOMATE))
    uso = GestionarCargasUseCase(repo)

    # El DTO ya limita el canal a 1..12; el caso de uso también valida la entidad mutada.
    with pytest.raises(CanalAutomateInvalidoError):
        uso.actualizar_carga("bomba-1", CargaUpdateDTO.model_construct(canal_entrada=40))
    assert repo.obtener_por_id("bomba-1").canal_entrada is None  # type: ignore[union-attr]
