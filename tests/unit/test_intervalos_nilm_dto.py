"""tests/unit/test_intervalos_nilm_dto.py — Validación del contrato `nilm.intervalos.v1` (forma final de datamaq-ml)."""

from copy import deepcopy

import pytest
from pydantic import ValidationError

from src.application.dtos.intervalos_nilm_dto import ContratoIntervalosNilmDTO

DISPOSITIVO = "a01b1642-ed29-4c3e-a793-f57de09504f8"
LOAD = "5f0c2a7e-1b9d-4c3a-9e2f-7a6b5c4d3e2f"


def _intervalo(inicio: str, fin: str, horas: float, **extra) -> dict:
    base = {
        "inicio_utc": inicio,
        "fin_utc": fin,
        "horas": horas,
        "energia_kwh_medida": 0.6,
        "potencia_media_kw": 1.2,
        "delta_reactiva_kvar": 0.4,
        "confianza": 0.85,
        "origen": "INFERIDA",
    }
    base.update(extra)
    return base


def _contrato(**cambios) -> dict:
    base = {
        "contrato": "nilm.intervalos.v1",
        "generado_en_utc": "2026-11-22T03:30:12Z",
        "fecha_local": "2026-11-21",
        "zona_horaria": "America/Argentina/Buenos_Aires",
        "ventana_utc": {"desde": "2026-11-21T03:00:00Z", "hasta": "2026-11-22T03:00:00Z"},
        "medidor": {
            "device_id": DISPOSITIVO,
            "etiqueta_ml": "Trafo arriba",
            "ultima_lectura_utc": "2026-11-21T23:55:00Z",
        },
        "cargas": [
            {
                "load_id": LOAD,
                "nombre": "Bomba 2",
                "intervalos": [_intervalo("2026-11-21T10:00:00Z", "2026-11-21T10:30:00Z", 0.5)],
            }
        ],
    }
    base.update(cambios)
    return base


def test_contrato_valido_conserva_la_forma_y_los_valores() -> None:
    dto = ContratoIntervalosNilmDTO.model_validate(_contrato())

    assert dto.medidor.device_id == DISPOSITIVO
    assert dto.cargas[0].load_id == LOAD
    intervalo = dto.cargas[0].intervalos[0]
    assert intervalo.potencia_media_kw == 1.2
    assert intervalo.delta_reactiva_kvar == 0.4
    assert intervalo.origen == "INFERIDA"


def test_load_id_nulo_es_valido_y_se_mantiene() -> None:
    dto = ContratoIntervalosNilmDTO.model_validate(
        _contrato(cargas=[{"load_id": None, "nombre": "Sin firma", "intervalos": []}])
    )

    assert dto.cargas[0].load_id is None


def test_cargas_y_ultima_lectura_pueden_venir_vacias() -> None:
    dto = ContratoIntervalosNilmDTO.model_validate(
        _contrato(
            cargas=[], medidor={"device_id": DISPOSITIVO, "etiqueta_ml": "Trafo arriba", "ultima_lectura_utc": None}
        )
    )

    assert dto.cargas == []
    assert dto.medidor.ultima_lectura_utc is None


def test_reactiva_puede_ser_nula() -> None:
    intervalo = _intervalo("2026-11-21T10:00:00Z", "2026-11-21T10:30:00Z", 0.5, delta_reactiva_kvar=None)
    dto = ContratoIntervalosNilmDTO.model_validate(
        _contrato(cargas=[{"load_id": LOAD, "nombre": "B", "intervalos": [intervalo]}])
    )

    assert dto.cargas[0].intervalos[0].delta_reactiva_kvar is None


@pytest.mark.parametrize(
    "cambio",
    [
        {"contrato": "nilm.intervalos.v2"},
        {"zona_horaria": "UTC"},
        {"ventana_utc": {"desde": "2026-11-21T00:00:00Z", "hasta": "2026-11-22T00:00:00Z"}},
        {"fecha_local": "2026-11-22"},
    ],
    ids=["version", "zona", "ventana_00z", "fecha_no_coincide"],
)
def test_rechaza_version_zona_o_ventana_que_no_es_el_dia_argentino(cambio: dict) -> None:
    with pytest.raises(ValidationError):
        ContratoIntervalosNilmDTO.model_validate(_contrato(**cambio))


def test_rechaza_ultima_lectura_fuera_del_dia() -> None:
    medidor = {"device_id": DISPOSITIVO, "etiqueta_ml": "Trafo arriba", "ultima_lectura_utc": "2026-11-22T03:00:00Z"}

    with pytest.raises(ValidationError, match="ultima_lectura_utc"):
        ContratoIntervalosNilmDTO.model_validate(_contrato(medidor=medidor))


def test_rechaza_intervalo_fuera_de_la_ventana() -> None:
    fuera = [_intervalo("2026-11-22T02:50:00Z", "2026-11-22T03:10:00Z", 0.3333)]

    with pytest.raises(ValidationError, match="fuera de la ventana"):
        ContratoIntervalosNilmDTO.model_validate(
            _contrato(cargas=[{"load_id": LOAD, "nombre": "B", "intervalos": fuera}])
        )


def test_rechaza_fin_no_posterior_a_inicio() -> None:
    malo = [_intervalo("2026-11-21T10:00:00Z", "2026-11-21T10:00:00Z", 0.0)]

    with pytest.raises(ValidationError, match="posterior"):
        ContratoIntervalosNilmDTO.model_validate(
            _contrato(cargas=[{"load_id": LOAD, "nombre": "B", "intervalos": malo}])
        )


def test_rechaza_horas_que_no_coinciden_con_los_extremos() -> None:
    malo = [_intervalo("2026-11-21T10:00:00Z", "2026-11-21T10:30:00Z", 0.4)]

    with pytest.raises(ValidationError, match="horas"):
        ContratoIntervalosNilmDTO.model_validate(
            _contrato(cargas=[{"load_id": LOAD, "nombre": "B", "intervalos": malo}])
        )


def test_tolera_el_redondeo_a_cuatro_decimales_de_horas() -> None:
    # 1830 s = 0.508333… h; datamaq-ml lo redondea a 4 decimales.
    redondeado = [_intervalo("2026-11-21T10:00:00Z", "2026-11-21T10:30:30Z", 0.5083)]

    ContratoIntervalosNilmDTO.model_validate(
        _contrato(cargas=[{"load_id": LOAD, "nombre": "B", "intervalos": redondeado}])
    )


def test_acepta_ventana_repetida_entre_cargas_la_resuelve_el_importador() -> None:
    # Dos cargas con la misma ventana exacta son válidas en el contrato. La colisión contra la
    # UNIQUE de la tabla se maneja en la importación (se omite y se reporta), no aquí.
    una = _intervalo("2026-11-21T10:00:00Z", "2026-11-21T10:30:00Z", 0.5)
    otra = _intervalo("2026-11-21T10:00:00Z", "2026-11-21T10:30:00Z", 0.5)
    cargas = [
        {"load_id": LOAD, "nombre": "A", "intervalos": [una]},
        {"load_id": None, "nombre": "B", "intervalos": [otra]},
    ]

    dto = ContratoIntervalosNilmDTO.model_validate(_contrato(cargas=cargas))

    assert len(dto.cargas) == 2


def test_rechaza_origen_distinto_de_inferida() -> None:
    malo = [_intervalo("2026-11-21T10:00:00Z", "2026-11-21T10:30:00Z", 0.5, origen="REGLA")]

    with pytest.raises(ValidationError):
        ContratoIntervalosNilmDTO.model_validate(
            _contrato(cargas=[{"load_id": LOAD, "nombre": "B", "intervalos": malo}])
        )


def test_rechaza_campos_de_mas_en_intervalo_y_en_raiz() -> None:
    con_extra = deepcopy(_contrato())
    con_extra["cargas"][0]["intervalos"][0]["machine_id"] = "m-75"
    con_extra["cargas"][0]["intervalos"][0]["cos_phi_medio"] = 0.9

    with pytest.raises(ValidationError):
        ContratoIntervalosNilmDTO.model_validate(con_extra)

    raiz_extra = _contrato(fecha="2026-11-21")
    with pytest.raises(ValidationError):
        ContratoIntervalosNilmDTO.model_validate(raiz_extra)


def test_rechaza_hora_sin_zona() -> None:
    sin_zona = _contrato(
        cargas=[
            {
                "load_id": LOAD,
                "nombre": "B",
                "intervalos": [_intervalo("2026-11-21T10:00:00", "2026-11-21T10:30:00", 0.5)],
            }
        ]
    )

    with pytest.raises(ValidationError):
        ContratoIntervalosNilmDTO.model_validate(sin_zona)


@pytest.mark.parametrize(
    "campo,valor",
    [("confianza", 1.5), ("energia_kwh_medida", -1.0), ("potencia_media_kw", -0.1)],
)
def test_rechaza_valores_fuera_de_rango(campo: str, valor: float) -> None:
    malo = [_intervalo("2026-11-21T10:00:00Z", "2026-11-21T10:30:00Z", 0.5, **{campo: valor})]

    with pytest.raises(ValidationError):
        ContratoIntervalosNilmDTO.model_validate(
            _contrato(cargas=[{"load_id": LOAD, "nombre": "B", "intervalos": malo}])
        )
