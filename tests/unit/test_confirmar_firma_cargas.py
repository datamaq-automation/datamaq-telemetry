"""tests/unit/test_confirmar_firma_cargas.py — Confirmación de firma INFERIDA → CONFIRMADA, con repo en memoria."""

from datetime import datetime, timezone

import pytest

from src.application.dtos.carga_dto import ConfirmarFirmaRequestDTO
from src.application.use_cases.gestionar_cargas import GestionarCargasUseCase
from src.domain.cargas.entities import Carga
from src.domain.cargas.exceptions import CargaNoEncontradaError, FirmaCargaInvalidaError, FirmaNoConfirmableError
from src.domain.cargas.value_objects import (
    CategoriaCarga,
    FirmaCarga,
    NaturalezaElectrica,
    OrigenFirma,
    PatronOperacion,
)

MEDIDOR = "a01b1642-ed29-4c3e-a793-f57de09504f8"
AHORA = datetime(2026, 11, 21, 12, 0, tzinfo=timezone.utc)


def _firma(origen: OrigenFirma, potencia_w: float = 37000.0, dispersion_w: float = 2000.0) -> FirmaCarga:
    return FirmaCarga(
        potencia_w=potencia_w,
        dispersion_w=dispersion_w,
        potencia_reactiva_var=40000.0,
        factor_potencia=None,
        duracion_encendido_s=None,
        duracion_encendido_mad_s=None,
        duracion_apagado_s=None,
        pico_arranque_w=None,
        origen=origen,
        muestras=12,
        medida_en=AHORA,
    )


def _carga(carga_id: str = "c-bomba", firma: FirmaCarga | None = None) -> Carga:
    return Carga(
        id=carga_id,
        dispositivo_id=MEDIDOR,
        nombre="Bomba 2",
        categoria=CategoriaCarga.OTROS,
        naturaleza_electrica=NaturalezaElectrica.MIXTA,
        patron_operacion=PatronOperacion.INDETERMINADO,
        potencia_nominal_w=None,
        firma=firma,
        activa=True,
        creado_en=AHORA,
        actualizado_en=AHORA,
    )


class CargasEnMemoria:
    def __init__(self, *cargas: Carga) -> None:
        self.cargas = {c.id: c for c in cargas}
        self.guardados: list[Carga] = []

    def obtener_por_id(self, carga_id):
        return self.cargas.get(carga_id)

    def guardar(self, carga):
        self.cargas[carga.id] = carga
        self.guardados.append(carga)
        return carga


SIN_AJUSTES = ConfirmarFirmaRequestDTO()


def test_confirma_una_firma_inferida_y_la_guarda_con_origen_confirmada() -> None:
    repo = CargasEnMemoria(_carga(firma=_firma(OrigenFirma.INFERIDA)))

    resultado = GestionarCargasUseCase(repo).confirmar_firma("c-bomba", SIN_AJUSTES)

    assert resultado.transicion is True
    assert resultado.carga.firma is not None
    assert resultado.carga.firma.origen == OrigenFirma.CONFIRMADA
    (guardada,) = repo.guardados
    assert guardada.firma.origen == OrigenFirma.CONFIRMADA


def test_sin_ajustes_conserva_potencia_dispersion_y_muestras() -> None:
    repo = CargasEnMemoria(_carga(firma=_firma(OrigenFirma.INFERIDA, potencia_w=37000.0, dispersion_w=2000.0)))

    GestionarCargasUseCase(repo).confirmar_firma("c-bomba", SIN_AJUSTES)

    firma = repo.guardados[0].firma
    assert firma.potencia_w == 37000.0
    assert firma.dispersion_w == 2000.0
    assert firma.muestras == 12


def test_ajustes_reemplazan_potencia_y_tolerancia_en_unidades_de_w() -> None:
    repo = CargasEnMemoria(_carga(firma=_firma(OrigenFirma.INFERIDA)))
    ajustes = ConfirmarFirmaRequestDTO(potencia_nominal_kw=40.0, tolerancia_kw=3.0)

    GestionarCargasUseCase(repo).confirmar_firma("c-bomba", ajustes)

    firma = repo.guardados[0].firma
    assert firma.potencia_w == 40000.0
    assert firma.dispersion_w == 3000.0


def test_ya_confirmada_es_idempotente_y_no_guarda() -> None:
    repo = CargasEnMemoria(_carga(firma=_firma(OrigenFirma.CONFIRMADA)))

    resultado = GestionarCargasUseCase(repo).confirmar_firma("c-bomba", SIN_AJUSTES)

    assert resultado.transicion is False
    assert resultado.carga.firma.origen == OrigenFirma.CONFIRMADA
    assert repo.guardados == []


def test_ya_confirmada_ignora_los_ajustes_del_body() -> None:
    repo = CargasEnMemoria(_carga(firma=_firma(OrigenFirma.CONFIRMADA, potencia_w=37000.0)))

    GestionarCargasUseCase(repo).confirmar_firma("c-bomba", ConfirmarFirmaRequestDTO(potencia_nominal_kw=99.0))

    assert repo.guardados == []


@pytest.mark.parametrize("origen", [OrigenFirma.CHAPA, OrigenFirma.CAMPANA])
def test_rechaza_firmas_que_no_son_inferidas(origen: OrigenFirma) -> None:
    repo = CargasEnMemoria(_carga(firma=_firma(origen)))

    with pytest.raises(FirmaNoConfirmableError, match=origen.value):
        GestionarCargasUseCase(repo).confirmar_firma("c-bomba", SIN_AJUSTES)
    assert repo.guardados == []


def test_carga_sin_firma_no_se_puede_confirmar() -> None:
    repo = CargasEnMemoria(_carga(firma=None))

    with pytest.raises(FirmaNoConfirmableError, match="no tiene firma"):
        GestionarCargasUseCase(repo).confirmar_firma("c-bomba", SIN_AJUSTES)
    assert repo.guardados == []


def test_dispersion_mayor_que_potencia_tras_el_ajuste_rechaza_sin_guardar() -> None:
    repo = CargasEnMemoria(_carga(firma=_firma(OrigenFirma.INFERIDA, potencia_w=37000.0)))

    with pytest.raises(FirmaCargaInvalidaError):
        GestionarCargasUseCase(repo).confirmar_firma("c-bomba", ConfirmarFirmaRequestDTO(tolerancia_kw=50.0))
    assert repo.guardados == []


def test_carga_inexistente_falla() -> None:
    repo = CargasEnMemoria()

    with pytest.raises(CargaNoEncontradaError):
        GestionarCargasUseCase(repo).confirmar_firma("no-existe", SIN_AJUSTES)


def test_confirmar_una_propuesta_inactiva_la_activa() -> None:
    carga = _carga(firma=_firma(OrigenFirma.INFERIDA))
    carga.activa = False
    repo = CargasEnMemoria(carga)

    resultado = GestionarCargasUseCase(repo).confirmar_firma(carga.id, ConfirmarFirmaRequestDTO())

    assert resultado.carga.activa is True
    assert repo.obtener_por_id(carga.id).activa is True


def test_reconfirmar_no_reactiva_una_carga_desactivada() -> None:
    carga = _carga(firma=_firma(OrigenFirma.CONFIRMADA))
    carga.activa = False

    resultado = GestionarCargasUseCase(CargasEnMemoria(carga)).confirmar_firma(carga.id, ConfirmarFirmaRequestDTO())

    assert resultado.carga.activa is False
