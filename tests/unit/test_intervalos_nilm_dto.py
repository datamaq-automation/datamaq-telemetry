"""tests/unit/test_intervalos_nilm_dto.py — Validación del contrato `nilm.intervalos.v1`."""

from copy import deepcopy
from datetime import date

import pytest
from pydantic import ValidationError

from src.application.dtos.intervalos_nilm_dto import ContratoIntervalosNilmDTO

DISPOSITIVO = "a01b1642-ed29-4c3e-a793-f57de09504f8"


def _intervalo(inicio: str, fin: str, duracion: float, **extra) -> dict:
    base = {
        "nombre": "Bomba 2",
        "inicio": inicio,
        "fin": fin,
        "duracion_segundos": duracion,
        "potencia_media_kw": 1.5,
        "reactiva_media_kvar": 0.3,
        "energia_kwh": 0.5,
        "confianza": 0.9,
        "origen": "INFERIDA",
    }
    base.update(extra)
    return base


def _contrato(**cambios) -> dict:
    base = {
        "contrato": "nilm.intervalos.v1",
        "dispositivo_id": DISPOSITIVO,
        "fecha": "2026-11-21",
        "zona_horaria": "America/Argentina/Buenos_Aires",
        "ventana": {"desde": "2026-11-21T03:00:00Z", "hasta": "2026-11-22T03:00:00Z"},
        "intervalos": [_intervalo("2026-11-21T10:00:00Z", "2026-11-21T10:30:00Z", 1800.0)],
    }
    base.update(cambios)
    return base


def test_contrato_valido_se_acepta_y_conserva_los_campos() -> None:
    dto = ContratoIntervalosNilmDTO.model_validate(_contrato())

    assert dto.fecha == date(2026, 11, 21)
    assert dto.intervalos[0].origen == "INFERIDA"
    assert dto.intervalos[0].potencia_media_kw == 1.5


def test_intervalos_puede_venir_vacio() -> None:
    dto = ContratoIntervalosNilmDTO.model_validate(_contrato(intervalos=[]))

    assert dto.intervalos == []


def test_carga_id_es_opcional() -> None:
    dto = ContratoIntervalosNilmDTO.model_validate(
        _contrato(intervalos=[_intervalo("2026-11-21T10:00:00Z", "2026-11-21T10:30:00Z", 1800.0, carga_id="carga-x")])
    )

    assert dto.intervalos[0].carga_id == "carga-x"


@pytest.mark.parametrize(
    "cambio",
    [
        {"contrato": "nilm.intervalos.v2"},
        {"zona_horaria": "UTC"},
        {"ventana": {"desde": "2026-11-21T00:00:00Z", "hasta": "2026-11-22T00:00:00Z"}},
        {"fecha": "2026-11-22"},
    ],
    ids=["version", "zona", "ventana_00z", "fecha_no_coincide"],
)
def test_rechaza_version_zona_o_ventana_que_no_es_el_dia_argentino(cambio: dict) -> None:
    with pytest.raises(ValidationError):
        ContratoIntervalosNilmDTO.model_validate(_contrato(**cambio))


def test_rechaza_intervalo_fuera_de_la_ventana() -> None:
    fuera = [_intervalo("2026-11-22T02:50:00Z", "2026-11-22T03:10:00Z", 1200.0)]

    with pytest.raises(ValidationError, match="fuera de la ventana"):
        ContratoIntervalosNilmDTO.model_validate(_contrato(intervalos=fuera))


def test_rechaza_fin_no_posterior_a_inicio() -> None:
    with pytest.raises(ValidationError, match="posterior"):
        ContratoIntervalosNilmDTO.model_validate(
            _contrato(intervalos=[_intervalo("2026-11-21T10:00:00Z", "2026-11-21T10:00:00Z", 0.0)])
        )


def test_rechaza_duracion_que_no_coincide_con_los_extremos() -> None:
    with pytest.raises(ValidationError, match="duracion_segundos"):
        ContratoIntervalosNilmDTO.model_validate(
            _contrato(intervalos=[_intervalo("2026-11-21T10:00:00Z", "2026-11-21T10:30:00Z", 900.0)])
        )


def test_tolera_redondeo_de_un_segundo_en_la_duracion() -> None:
    ContratoIntervalosNilmDTO.model_validate(
        _contrato(intervalos=[_intervalo("2026-11-21T10:00:00Z", "2026-11-21T10:30:00Z", 1800.6)])
    )


def test_rechaza_ventana_repetida_en_el_archivo() -> None:
    repetido = [
        _intervalo("2026-11-21T10:00:00Z", "2026-11-21T10:30:00Z", 1800.0),
        _intervalo("2026-11-21T10:00:00Z", "2026-11-21T10:30:00Z", 1800.0, nombre="Otra"),
    ]

    with pytest.raises(ValidationError, match="repetida"):
        ContratoIntervalosNilmDTO.model_validate(_contrato(intervalos=repetido))


def test_rechaza_origen_distinto_de_inferida() -> None:
    malo = [_intervalo("2026-11-21T10:00:00Z", "2026-11-21T10:30:00Z", 1800.0, origen="REGLA")]

    with pytest.raises(ValidationError):
        ContratoIntervalosNilmDTO.model_validate(_contrato(intervalos=malo))


def test_rechaza_campos_desconocidos_de_ml() -> None:
    con_machine_id = deepcopy(_contrato())
    con_machine_id["intervalos"][0]["machine_id"] = "m-75"

    with pytest.raises(ValidationError):
        ContratoIntervalosNilmDTO.model_validate(con_machine_id)


def test_rechaza_hora_sin_zona() -> None:
    sin_zona = _contrato(intervalos=[_intervalo("2026-11-21T10:00:00", "2026-11-21T10:30:00", 1800.0)])

    with pytest.raises(ValidationError):
        ContratoIntervalosNilmDTO.model_validate(sin_zona)


@pytest.mark.parametrize("campo,valor", [("confianza", 1.5), ("energia_kwh", -1.0), ("potencia_media_kw", -0.1)])
def test_rechaza_valores_fuera_de_rango(campo: str, valor: float) -> None:
    intervalo = _intervalo("2026-11-21T10:00:00Z", "2026-11-21T10:30:00Z", 1800.0, **{campo: valor})

    with pytest.raises(ValidationError):
        ContratoIntervalosNilmDTO.model_validate(_contrato(intervalos=[intervalo]))
