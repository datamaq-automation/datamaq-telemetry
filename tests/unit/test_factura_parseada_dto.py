# tests/unit/test_factura_parseada_dto.py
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
