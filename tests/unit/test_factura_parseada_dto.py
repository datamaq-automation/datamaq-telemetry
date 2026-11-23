"""tests/unit/test_factura_parseada_dto.py — los campos de origen y confianza de `FacturaParseadaDTO` (Step 6.3).

`metodoExtraccion` y `confianzaMediaOcr` son opcionales y aditivos: un payload anterior, sin ellos, sigue siendo válido
y se serializa igual que antes, más los dos campos en `null`.
"""

import math

import pytest
from pydantic import ValidationError

from src.application.dtos.factura_dtos import FacturaParseadaDTO

PAYLOAD_ANTERIOR = {
    "distribuidora": "EDELAP",
    "periodo": "2024-11",
    "numeroFactura": "0020-01988580",
    "diasFacturados": 30,
    "potenciaContratadaPuntaKw": 800.0,
    "totalAPagarArs": 21031736.78,
}


def _dto(**campos) -> FacturaParseadaDTO:
    return FacturaParseadaDTO.model_validate({**PAYLOAD_ANTERIOR, **campos})


def test_los_campos_nuevos_son_opcionales_y_valen_null_por_defecto():
    dto = _dto()

    assert dto.metodo_extraccion is None
    assert dto.confianza_media_ocr is None


def test_un_payload_anterior_sin_los_campos_nuevos_sigue_siendo_valido():
    dto = _dto()

    assert dto.distribuidora == "EDELAP"
    assert dto.total_a_pagar_ars == 21031736.78
    assert dto.numero_factura == "0020-01988580"


def test_los_campos_nuevos_no_son_obligatorios_en_el_esquema_openapi():
    esquema = FacturaParseadaDTO.model_json_schema(by_alias=True)

    assert "metodoExtraccion" in esquema["properties"] and "confianzaMediaOcr" in esquema["properties"]
    assert "metodoExtraccion" not in esquema["required"] and "confianzaMediaOcr" not in esquema["required"]
    assert set(esquema["required"]) == {"distribuidora", "totalAPagarArs"}  # lo obligatorio no cambió


def test_los_campos_nuevos_se_aceptan_con_alias_camel_case():
    dto = _dto(metodoExtraccion="ocr", confianzaMediaOcr=87.5)

    assert dto.metodo_extraccion == "ocr"
    assert dto.confianza_media_ocr == 87.5


def test_los_campos_nuevos_tambien_se_aceptan_por_nombre_de_atributo():
    dto = FacturaParseadaDTO(
        distribuidora="EDELAP", total_a_pagar_ars=1.0, metodo_extraccion="texto_nativo", confianza_media_ocr=None
    )

    assert dto.metodo_extraccion == "texto_nativo"
    assert dto.confianza_media_ocr is None


def test_los_campos_nuevos_se_serializan_con_alias_camel_case():
    serializado = _dto(metodoExtraccion="ocr", confianzaMediaOcr=87.5).model_dump(by_alias=True)

    assert serializado["metodoExtraccion"] == "ocr"
    assert serializado["confianzaMediaOcr"] == 87.5
    assert "metodo_extraccion" not in serializado and "confianza_media_ocr" not in serializado


def test_sin_los_campos_nuevos_se_serializan_en_null():
    serializado = _dto().model_dump(by_alias=True)

    assert serializado["metodoExtraccion"] is None
    assert serializado["confianzaMediaOcr"] is None


def test_los_campos_anteriores_se_serializan_igual_con_y_sin_los_campos_nuevos():
    sin = _dto().model_dump(by_alias=True)
    con = _dto(metodoExtraccion="ocr", confianzaMediaOcr=91.0).model_dump(by_alias=True)

    assert {k: v for k, v in con.items() if k not in {"metodoExtraccion", "confianzaMediaOcr"}} == {
        k: v for k, v in sin.items() if k not in {"metodoExtraccion", "confianzaMediaOcr"}
    }


@pytest.mark.parametrize("metodo", ["texto_nativo", "ocr", None])
def test_los_metodos_permitidos_son_solo_texto_nativo_y_ocr(metodo):
    assert _dto(metodoExtraccion=metodo).metodo_extraccion == metodo


@pytest.mark.parametrize("metodo", ["pdf_nativo", "ocr_asistido", "manual", "OCR", "Texto_Nativo", "", "nativo"])
def test_cualquier_otro_metodo_se_rechaza(metodo):
    with pytest.raises(ValidationError):
        _dto(metodoExtraccion=metodo)


@pytest.mark.parametrize("confianza", [0, 0.0, 0.1, 60, 87.5, 99.99, 100, 100.0])
def test_las_confianzas_de_0_a_100_son_validas(confianza):
    assert _dto(confianzaMediaOcr=confianza).confianza_media_ocr == confianza


@pytest.mark.parametrize("confianza", [-0.01, -1, 100.01, 101, 1000, math.nan, math.inf, -math.inf])
def test_las_confianzas_fuera_de_0_a_100_o_no_finitas_se_rechazan(confianza):
    with pytest.raises(ValidationError):
        _dto(confianzaMediaOcr=confianza)


def test_la_descripcion_del_esquema_aclara_que_la_confianza_no_es_una_probabilidad_de_acierto():
    esquema = FacturaParseadaDTO.model_json_schema(by_alias=True)["properties"]

    descripcion = esquema["confianzaMediaOcr"]["description"]
    assert "estimación del propio motor OCR" in descripcion
    assert "NO es la probabilidad" in descripcion
    assert "null" in descripcion
    assert "texto_nativo" in esquema["metodoExtraccion"]["description"]
