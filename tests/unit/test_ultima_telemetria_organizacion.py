"""tests/unit/test_ultima_telemetria_organizacion.py — chequeo de organización dentro del caso de uso (A10 de #117).

La ruta /latest ya exige `verificar_propiedad_dispositivo`; esta prueba fija la defensa en profundidad: el caso de
uso rechaza un dispositivo de otra organización con el mismo error de "no encontrado" (no revela que existe).
"""

from unittest.mock import MagicMock

import pytest

from src.application.use_cases.consultar_telemetria import ConsultarTelemetriaUseCase
from src.domain.telemetria.entities import Dispositivo, Planta
from src.domain.telemetria.exceptions import DispositivoNoEncontradoError
from src.domain.telemetria.value_objects import EstadoDispositivo, MacAddress


def _caso(organizacion_de_la_planta: str | None) -> ConsultarTelemetriaUseCase:
    dispositivo = Dispositivo(
        id="dev-1",
        device_uid=MacAddress("00:00:00:00:00:01"),
        nombre="Medidor",
        planta_id="planta-1",
        estado=EstadoDispositivo.ONLINE,
    )
    repo_disp = MagicMock()
    repo_disp.obtener_por_id.return_value = dispositivo
    repo_org = MagicMock()
    if organizacion_de_la_planta is None:
        repo_org.obtener_planta_por_id.return_value = None
    else:
        repo_org.obtener_planta_por_id.return_value = Planta(
            id="planta-1", organizacion_id=organizacion_de_la_planta, nombre="Planta"
        )
    repo_telem = MagicMock()
    repo_telem.obtener_ultima_instantanea.return_value = None
    repo_telem.obtener_ultimo_acumulado.return_value = None
    return ConsultarTelemetriaUseCase(
        repo_telemetria=repo_telem, repo_dispositivos=repo_disp, repo_organizaciones=repo_org
    )


def test_misma_organizacion_devuelve_la_telemetria():
    caso = _caso("org-a")

    respuesta = caso.obtener_ultima_telemetria("dev-1", organizacion_id="org-a")

    assert respuesta.device_id == "dev-1"


def test_otra_organizacion_recibe_no_encontrado_sin_revelar_el_dispositivo():
    caso = _caso("org-a")

    with pytest.raises(DispositivoNoEncontradoError):
        caso.obtener_ultima_telemetria("dev-1", organizacion_id="org-b")


def test_sin_organizacion_no_hay_restriccion():
    caso = _caso("org-a")

    assert caso.obtener_ultima_telemetria("dev-1").device_id == "dev-1"


def test_planta_no_resoluble_con_organizacion_falla_cerrado():
    caso = _caso(None)

    with pytest.raises(DispositivoNoEncontradoError):
        caso.obtener_ultima_telemetria("dev-1", organizacion_id="org-a")
