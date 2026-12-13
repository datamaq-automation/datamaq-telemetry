"""tests/unit/test_persistencia_por_casillero.py — #599: una lectura persistida por casillero de `granularidad_segundos`."""

import pytest

from src.application.use_cases.ingestar_telemetria import IngestarTelemetriaUseCase
from src.domain.telemetria.entities import Dispositivo
from src.domain.telemetria.value_objects import EstadoDispositivo, MacAddress
from tests.fakes.telemetria import FakeDispositivosRepo, FakeTelemetriaRepo

PAYLOADS = {"energyio": {"ae_imp": 100.0}, "inst": {}}
BASE = 1_789_300_200  # múltiplo de 300


@pytest.fixture(params=sorted(PAYLOADS))
def persistidas(request):
    """Ingesta la serie por la ruta de energía o de instantáneas y devuelve los timestamps que llegaron a la base."""
    ruta = request.param

    def _persistidas(timestamps: list[int]) -> list[int]:
        IngestarTelemetriaUseCase.limpiar_estado()
        repo_disp = FakeDispositivosRepo()
        repo_disp.guardar(
            Dispositivo(
                id="dev-mono",
                device_uid=MacAddress("D48C49005301"),
                nombre="Powermeter-Mono",
                fases_con_ti="R",
                estado=EstadoDispositivo.ONLINE,
            )
        )
        repo_telem = FakeTelemetriaRepo()
        use_case = IngestarTelemetriaUseCase(repo_disp, repo_telem, granularidad_segundos=300)
        for t in timestamps:
            use_case.ejecutar(f"m/wifi/D48C49005301/{ruta}", {"t": t, **PAYLOADS[ruta]})
        filas = repo_telem.energias if ruta == "energyio" else repo_telem.instantaneas
        return [int(fila.registrado_en.timestamp()) for fila in filas]

    return _persistidas


def test_un_dia_cada_cinco_minutos_con_un_segundo_de_jitter_no_pierde_lecturas(persistidas):
    # Hora en :00 o :01, así que hay intervalos de 299 s, 300 s y 301 s
    timestamps = [BASE + i * 300 + (1 if i % 3 == 0 else 0) for i in range(288)]

    assert persistidas(timestamps) == timestamps


def test_mensajes_cada_dos_segundos_persisten_uno_por_casillero(persistidas):
    timestamps = list(range(BASE, BASE + 3600, 2))

    # La primera dentro del margen de 5 s anterior a cada borde abre el casillero siguiente
    assert persistidas(timestamps) == [BASE] + [BASE + i * 300 - 4 for i in range(1, 13)]


def test_lectura_atrasada_no_duplica_filas(persistidas):
    # La atrasada del casillero en curso y la de uno anterior no agregan filas, ni mueven la referencia
    timestamps = [BASE, BASE + 300, BASE + 299, BASE + 10, BASE + 302, BASE + 600]

    assert persistidas(timestamps) == [BASE, BASE + 300, BASE + 600]


def test_separaciones_menores_a_300_s_y_marcas_antes_del_borde_no_pierden_lecturas(persistidas):
    # Una lectura demorada deja 240 s hasta la siguiente; otras marcan unos segundos antes del borde
    timestamps = [BASE + s for s in (60, 300, 656, 900, 1196, 1499, 1795, 2100)]

    assert persistidas(timestamps) == timestamps


def test_marca_en_el_segundo_59_cuenta_para_el_casillero_siguiente(persistidas):
    timestamps = [BASE, BASE + 299, BASE + 600]

    assert persistidas(timestamps) == timestamps
