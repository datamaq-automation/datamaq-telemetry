# tests/unit/test_factura_parseada_dto.py
import math

import pytest
from pydantic import ValidationError

from src.application.dtos.factura_dtos import FacturaParseadaDTO


def _dto(**campos: object) -> FacturaParseadaDTO:
    return FacturaParseadaDTO.model_validate({"distribuidora": "EDELAP", "totalAPagarArs": 1.0, **campos})


def test_metodo_extraccion_es_opcional_para_compatibilidad():
    dto = _dto()

    assert dto.metodo_extraccion is None


@pytest.mark.parametrize("metodo", ["texto_nativo", "ocr"])
def test_metodo_extraccion_acepta_valores_permitidos_y_serializa_alias(metodo: str):
    dto = _dto(metodoExtraccion=metodo)

    assert dto.metodo_extraccion == metodo
    assert dto.model_dump(by_alias=True)["metodoExtraccion"] == metodo


def test_metodo_extraccion_rechaza_valores_no_permitidos():
    with pytest.raises(ValidationError):
        _dto(metodoExtraccion="ocr_asistido")


def test_confianza_media_ocr_es_opcional_y_se_serializa_como_null():
    dto = _dto()

    assert dto.confianza_media_ocr is None
    assert dto.model_dump(by_alias=True)["confianzaMediaOcr"] is None


@pytest.mark.parametrize("confianza", [0, 0.0, 87.5, 100, 100.0])
def test_confianza_media_ocr_acepta_el_rango_y_el_alias(confianza: float):
    dto = _dto(confianzaMediaOcr=confianza)

    assert dto.confianza_media_ocr == confianza
    assert dto.model_dump(by_alias=True)["confianzaMediaOcr"] == confianza


@pytest.mark.parametrize("confianza", [-0.01, -1, 100.01, 101, math.nan, math.inf, -math.inf])
def test_confianza_media_ocr_rechaza_valores_fuera_de_rango_o_no_finitos(confianza: float):
    with pytest.raises(ValidationError):
        _dto(confianzaMediaOcr=confianza)


def test_esquema_aclara_que_la_confianza_no_es_una_probabilidad():
    descripcion = FacturaParseadaDTO.model_json_schema(by_alias=True)["properties"]["confianzaMediaOcr"]["description"]

    assert "Tesseract" in descripcion
    assert "no la probabilidad" in descripcion
