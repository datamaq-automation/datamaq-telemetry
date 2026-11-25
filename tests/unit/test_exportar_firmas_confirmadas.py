"""tests/unit/test_exportar_firmas_confirmadas.py — Catálogo `--firmas` de datamaq-ml, con repos en memoria."""

import json
from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from src.application.dtos.firmas_nilm_dto import FirmaNilmExportadaDTO
from src.application.mappers.json_firmas_nilm_mapper import formatear_catalogo_firmas
from src.application.use_cases.exportar_firmas_confirmadas import (
    TOLERANCIA_DEFAULT_KW,
    ExportarFirmasConfirmadasUseCase,
)
from src.domain.cargas.entities import Carga
from src.domain.cargas.exceptions import SinFirmasConfirmadasError
from src.domain.cargas.value_objects import (
    CategoriaCarga,
    FirmaCarga,
    NaturalezaElectrica,
    OrigenFirma,
    PatronOperacion,
)

MEDIDOR = "a01b1642-ed29-4c3e-a793-f57de09504f8"
AHORA = datetime(2026, 11, 21, 12, 0, tzinfo=timezone.utc)
CLAVES_CATALOGO = {
    "machine_id",
    "nombre",
    "potencia_nominal_kw",
    "reactiva_tipica_kvar",
    "tolerancia_kw",
    "load_id",
}


def _firma(
    origen: OrigenFirma, potencia_w: float = 37000.0, dispersion_w: float = 2000.0, reactiva: float | None = 40000.0
) -> FirmaCarga:
    return FirmaCarga(
        potencia_w=potencia_w,
        dispersion_w=dispersion_w,
        potencia_reactiva_var=reactiva,
        factor_potencia=None,
        duracion_encendido_s=None,
        duracion_encendido_mad_s=None,
        duracion_apagado_s=None,
        pico_arranque_w=None,
        origen=origen,
        muestras=10,
        medida_en=AHORA,
    )


def _carga(
    carga_id: str, nombre: str, firma: FirmaCarga | None, activa: bool = True, dispositivo: str = MEDIDOR
) -> Carga:
    return Carga(
        id=carga_id,
        dispositivo_id=dispositivo,
        nombre=nombre,
        categoria=CategoriaCarga.OTROS,
        naturaleza_electrica=NaturalezaElectrica.MIXTA,
        patron_operacion=PatronOperacion.INDETERMINADO,
        potencia_nominal_w=None,
        firma=firma,
        activa=activa,
        creado_en=AHORA,
        actualizado_en=AHORA,
    )


class CargasEnMemoria:
    def __init__(self, cargas: list[Carga]) -> None:
        self.cargas = cargas
        self.llamadas: list[dict] = []

    def listar_por_dispositivo(self, dispositivo_id, solo_activas=False):
        self.llamadas.append({"dispositivo_id": dispositivo_id, "solo_activas": solo_activas})
        return [c for c in self.cargas if c.dispositivo_id == dispositivo_id and (not solo_activas or c.activa)]


def test_exporta_solo_firmas_confirmadas_de_cargas_activas() -> None:
    cargas = CargasEnMemoria(
        [
            _carga("c-bomba", "Bomba 2", _firma(OrigenFirma.CONFIRMADA)),
            _carga("c-chapa", "Horno", _firma(OrigenFirma.CHAPA)),
            _carga("c-campana", "Molino", _firma(OrigenFirma.CAMPANA)),
            _carga("c-inferida", "Compresor", _firma(OrigenFirma.INFERIDA)),
            _carga("c-sin-firma", "Pendiente", None),
            _carga("c-inactiva", "Vieja", _firma(OrigenFirma.CONFIRMADA), activa=False),
        ]
    )

    resultado = ExportarFirmasConfirmadasUseCase(cargas).ejecutar(MEDIDOR)

    assert [f.load_id for f in resultado.firmas] == ["c-bomba"]
    assert cargas.llamadas == [{"dispositivo_id": MEDIDOR, "solo_activas": True}]


def test_convierte_potencia_y_reactiva_a_kw_y_kvar() -> None:
    cargas = CargasEnMemoria(
        [_carga("c-bomba", "Bomba 2", _firma(OrigenFirma.CONFIRMADA, potencia_w=37000.0, reactiva=40000.0))]
    )

    (firma,) = ExportarFirmasConfirmadasUseCase(cargas).ejecutar(MEDIDOR).firmas

    assert firma.potencia_nominal_kw == pytest.approx(37.0)
    assert firma.reactiva_tipica_kvar == pytest.approx(40.0)


def test_reactiva_no_medida_queda_en_cero() -> None:
    cargas = CargasEnMemoria([_carga("c-bomba", "Bomba 2", _firma(OrigenFirma.CONFIRMADA, reactiva=None))])

    (firma,) = ExportarFirmasConfirmadasUseCase(cargas).ejecutar(MEDIDOR).firmas

    assert firma.reactiva_tipica_kvar == 0.0


def test_machine_id_y_load_id_son_el_id_de_la_carga() -> None:
    cargas = CargasEnMemoria(
        [_carga("5f0c2a7e-1b9d-4c3a-9e2f-7a6b5c4d3e2f", "Bomba 2", _firma(OrigenFirma.CONFIRMADA))]
    )

    (firma,) = ExportarFirmasConfirmadasUseCase(cargas).ejecutar(MEDIDOR).firmas

    assert firma.machine_id == firma.load_id == "5f0c2a7e-1b9d-4c3a-9e2f-7a6b5c4d3e2f"
    assert firma.nombre == "Bomba 2"


def test_tolerancia_viene_de_la_dispersion_medida() -> None:
    cargas = CargasEnMemoria([_carga("c-bomba", "Bomba 2", _firma(OrigenFirma.CONFIRMADA, dispersion_w=2500.0))])

    resultado = ExportarFirmasConfirmadasUseCase(cargas).ejecutar(MEDIDOR)

    assert resultado.firmas[0].tolerancia_kw == pytest.approx(2.5)
    assert resultado.sin_tolerancia_medida == ()


def test_sin_dispersion_usa_el_default_y_lo_reporta() -> None:
    cargas = CargasEnMemoria([_carga("c-bomba", "Bomba 2", _firma(OrigenFirma.CONFIRMADA, dispersion_w=0.0))])

    resultado = ExportarFirmasConfirmadasUseCase(cargas).ejecutar(MEDIDOR)

    assert resultado.firmas[0].tolerancia_kw == TOLERANCIA_DEFAULT_KW
    assert resultado.sin_tolerancia_medida == ("c-bomba",)


def test_sin_firmas_confirmadas_falla_en_vez_de_devolver_vacio() -> None:
    cargas = CargasEnMemoria([_carga("c-chapa", "Horno", _firma(OrigenFirma.CHAPA))])

    with pytest.raises(SinFirmasConfirmadasError, match="no hay catálogo"):
        ExportarFirmasConfirmadasUseCase(cargas).ejecutar(MEDIDOR)


def test_solo_considera_cargas_del_dispositivo_pedido() -> None:
    cargas = CargasEnMemoria(
        [
            _carga(
                "c-otro", "Ajena", _firma(OrigenFirma.CONFIRMADA), dispositivo="ce7e5a9a-c5e8-4936-be9a-a2057ccf8b4c"
            ),
            _carga("c-bomba", "Bomba 2", _firma(OrigenFirma.CONFIRMADA)),
        ]
    )

    resultado = ExportarFirmasConfirmadasUseCase(cargas).ejecutar(MEDIDOR)

    assert [f.load_id for f in resultado.firmas] == ["c-bomba"]


def test_potencia_no_positiva_se_rechaza_en_el_dto() -> None:
    with pytest.raises(ValidationError):
        FirmaNilmExportadaDTO(
            machine_id="x",
            nombre="Malo",
            potencia_nominal_kw=0.0,
            reactiva_tipica_kvar=0.0,
            tolerancia_kw=5.0,
            load_id="x",
        )


def test_catalogo_serializado_tiene_claves_exactas_y_es_lista() -> None:
    cargas = CargasEnMemoria([_carga("c-bomba", "Bomba 2", _firma(OrigenFirma.CONFIRMADA))])
    firmas = ExportarFirmasConfirmadasUseCase(cargas).ejecutar(MEDIDOR).firmas

    datos = json.loads(formatear_catalogo_firmas(firmas))

    assert isinstance(datos, list) and len(datos) == 1
    assert set(datos[0]) == CLAVES_CATALOGO
    assert datos[0]["machine_id"] == "c-bomba"
    assert datos[0]["potencia_nominal_kw"] == pytest.approx(37.0)
