"""tests/unit/test_cache_carga_canal.py — Caché de la búsqueda de carga por canal (issue #291, punto 3).

Con ráfaga, cada lectura buscaba la carga del canal en la base. Ahora se cachea TTL_CACHE_CANAL_S,
también cuando el canal no tiene carga.
"""

from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

import pytest

import src.application.use_cases.ingesta.ingestar_automate as modulo
from src.application.use_cases.ingesta.ingestar_automate import IngestarAutomateUseCase
from src.domain.telemetria.entities import Dispositivo
from src.domain.telemetria.value_objects import MacAddress
from tests.fakes.automate import FakeEstadosEntradaAutomateRepo as EstadosEnMemoria
from tests.fakes.cargas import FakeCargasRepo as CargasEnMemoria
from tests.helpers.automate import contactor_de_prueba as _contactor
from tests.helpers.automate import instante_automate as _t

MAC = "AABBCCDDEEFF"


class CargasContando(CargasEnMemoria):
    def __init__(self, *cargas) -> None:
        super().__init__(*cargas)
        self.consultas = 0

    def obtener_por_canal_automate(self, automate_device_id: str, canal: int):
        self.consultas += 1
        return super().obtener_por_canal_automate(automate_device_id, canal)


@pytest.fixture(autouse=True)
def _estado_limpio() -> None:
    IngestarAutomateUseCase.limpiar_estado()


def _caso(cargas: CargasContando) -> IngestarAutomateUseCase:
    repo = MagicMock()
    repo.obtener_por_uid.return_value = Dispositivo(
        id="auto-uuid-1", device_uid=MacAddress(MAC), nombre="A", modelo="Automate24V4M"
    )
    repo.guardar.side_effect = lambda d: d
    return IngestarAutomateUseCase(
        repo_dispositivos=repo,
        repo_cargas=cargas,
        repo_estados=EstadosEnMemoria(),
        desvio_maximo_s=1e9,
    )


def test_dos_lecturas_dentro_del_ttl_consultan_la_base_una_vez() -> None:
    cargas = CargasContando(_contactor(3))
    caso = _caso(cargas)
    base = datetime.now(timezone.utc) - timedelta(seconds=30)

    caso.ejecutar(f"auto24v4m/{MAC}/inst/io/v1", {"id": 3, "t": _t(base=base), "v": 1})
    caso.ejecutar(f"auto24v4m/{MAC}/inst/io/v1", {"id": 3, "t": _t(base=base + timedelta(seconds=1)), "v": 0})

    assert cargas.consultas == 1


def test_un_canal_sin_carga_tambien_queda_cacheado() -> None:
    cargas = CargasContando()  # ningún contactor conectado
    caso = _caso(cargas)
    base = datetime.now(timezone.utc) - timedelta(seconds=30)

    for i in range(3):
        caso.ejecutar(f"auto24v4m/{MAC}/inst/io/v1", {"id": 7, "t": _t(base=base + timedelta(seconds=i)), "v": 1})

    assert cargas.consultas == 1


def test_pasado_el_ttl_vuelve_a_consultar(monkeypatch: pytest.MonkeyPatch) -> None:
    reloj = {"t": 1000.0}
    monkeypatch.setattr(modulo.time, "monotonic", lambda: reloj["t"])
    cargas = CargasContando(_contactor(3))
    caso = _caso(cargas)
    base = datetime.now(timezone.utc) - timedelta(seconds=30)

    caso.ejecutar(f"auto24v4m/{MAC}/inst/io/v1", {"id": 3, "t": _t(base=base), "v": 1})
    reloj["t"] += modulo.TTL_CACHE_CANAL_S + 1
    caso.ejecutar(f"auto24v4m/{MAC}/inst/io/v1", {"id": 3, "t": _t(base=base + timedelta(seconds=1)), "v": 0})

    assert cargas.consultas == 2


def test_limpiar_estado_vacia_la_cache() -> None:
    cargas = CargasContando(_contactor(3))
    caso = _caso(cargas)
    base = datetime.now(timezone.utc) - timedelta(seconds=30)
    caso.ejecutar(f"auto24v4m/{MAC}/inst/io/v1", {"id": 3, "t": _t(base=base), "v": 1})

    IngestarAutomateUseCase.limpiar_estado()
    caso.ejecutar(f"auto24v4m/{MAC}/inst/io/v1", {"id": 3, "t": _t(base=base + timedelta(seconds=1)), "v": 0})

    assert cargas.consultas == 2
