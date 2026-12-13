"""tests/unit/test_listar_dispositivos_nilm.py — Gate del NILM: dispositivos con firma CONFIRMADA activa."""

from datetime import datetime, timezone

from src.application.use_cases.listar_dispositivos_nilm import ListarDispositivosNilmUseCase
from src.domain.cargas.entities import Carga
from src.domain.cargas.value_objects import (
    CategoriaCarga,
    FirmaCarga,
    NaturalezaElectrica,
    OrigenFirma,
    PatronOperacion,
)

AHORA = datetime(2026, 11, 21, 12, 0, tzinfo=timezone.utc)
DISP_A = "a01b1642-ed29-4c3e-a793-f57de09504f8"
DISP_B = "ce7e5a9a-c5e8-4936-be9a-a2057ccf8b4c"
DISP_C = "d48c4900-5301-4000-8000-000000000001"


def _firma(origen: OrigenFirma | None) -> FirmaCarga | None:
    if origen is None:
        return None
    return FirmaCarga(
        potencia_w=1000.0,
        dispersion_w=50.0,
        potencia_reactiva_var=None,
        factor_potencia=None,
        duracion_encendido_s=None,
        duracion_encendido_mad_s=None,
        duracion_apagado_s=None,
        pico_arranque_w=None,
        origen=origen,
        muestras=5,
        medida_en=AHORA,
    )


def _carga(dispositivo: str, origen: OrigenFirma | None, activa: bool = True, nombre: str = "C") -> Carga:
    return Carga(
        id=f"{dispositivo}-{nombre}",
        dispositivo_id=dispositivo,
        nombre=nombre,
        categoria=CategoriaCarga.OTROS,
        naturaleza_electrica=NaturalezaElectrica.MIXTA,
        patron_operacion=PatronOperacion.INDETERMINADO,
        potencia_nominal_w=None,
        firma=_firma(origen),
        activa=activa,
        creado_en=AHORA,
        actualizado_en=AHORA,
    )


class CargasEnMemoria:
    def __init__(self, cargas: list[Carga]) -> None:
        self._cargas = cargas

    def listar(self):
        return list(self._cargas)


def test_devuelve_los_dispositivos_con_al_menos_una_carga_confirmada_activa() -> None:
    repo = CargasEnMemoria(
        [
            _carga(DISP_A, OrigenFirma.CONFIRMADA, nombre="Bomba"),
            _carga(DISP_B, OrigenFirma.CONFIRMADA, nombre="Horno"),
        ]
    )

    assert ListarDispositivosNilmUseCase(repo).ejecutar() == tuple(sorted([DISP_A, DISP_B]))


def test_no_repite_un_dispositivo_con_varias_cargas_confirmadas() -> None:
    repo = CargasEnMemoria(
        [
            _carga(DISP_A, OrigenFirma.CONFIRMADA, nombre="Bomba"),
            _carga(DISP_A, OrigenFirma.CONFIRMADA, nombre="Horno"),
        ]
    )

    assert ListarDispositivosNilmUseCase(repo).ejecutar() == (DISP_A,)


def test_una_carga_inactiva_no_abre_la_puerta() -> None:
    repo = CargasEnMemoria([_carga(DISP_A, OrigenFirma.CONFIRMADA, activa=False)])

    assert ListarDispositivosNilmUseCase(repo).ejecutar() == ()


def test_firmas_no_confirmadas_no_abren_la_puerta() -> None:
    repo = CargasEnMemoria(
        [
            _carga(DISP_A, OrigenFirma.INFERIDA, nombre="a"),
            _carga(DISP_B, OrigenFirma.CHAPA, nombre="b"),
            _carga(DISP_C, OrigenFirma.CAMPANA, nombre="c"),
            _carga(DISP_C, None, nombre="sin firma"),
        ]
    )

    assert ListarDispositivosNilmUseCase(repo).ejecutar() == ()


def test_mezcla_confirmadas_y_no_confirmadas_solo_lista_las_confirmadas() -> None:
    repo = CargasEnMemoria(
        [
            _carga(DISP_A, OrigenFirma.INFERIDA, nombre="a"),
            _carga(DISP_B, OrigenFirma.CONFIRMADA, nombre="b"),
        ]
    )

    assert ListarDispositivosNilmUseCase(repo).ejecutar() == (DISP_B,)


def test_sin_cargas_no_hay_dispositivos() -> None:
    assert ListarDispositivosNilmUseCase(CargasEnMemoria([])).ejecutar() == ()
