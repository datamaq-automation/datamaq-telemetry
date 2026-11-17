# tests/unit/test_parsear_factura_pdf.py
import pytest

from src.application.dtos.factura_dtos import FacturaParseadaDTO
from src.application.use_cases.parsear_factura_pdf import ParsearFacturaPdfUseCase
from src.domain.telemetria.exceptions import FacturaDistribuidoraIlegibleError


class ExtractorSimulado:
    def __init__(self, resultado):
        self.resultado = resultado
        self.contenido_recibido = None

    def extraer(self, contenido_pdf):
        self.contenido_recibido = contenido_pdf
        return self.resultado


def test_rechaza_pdf_vacio():
    extractor = ExtractorSimulado({})
    caso_uso = ParsearFacturaPdfUseCase(extractor)

    with pytest.raises(FacturaDistribuidoraIlegibleError, match="archivo PDF"):
        caso_uso.ejecutar(b"")


def test_devuelve_dto_si_el_extractor_ya_lo_proporciona():
    factura = FacturaParseadaDTO(
        distribuidora="EDELAP",
        total_a_pagar_ars=1000,
    )
    extractor = ExtractorSimulado(factura)
    caso_uso = ParsearFacturaPdfUseCase(extractor)

    resultado = caso_uso.ejecutar(b"contenido PDF")

    assert resultado is factura
    assert extractor.contenido_recibido == b"contenido PDF"


def test_convierte_diccionario_en_dto():
    extractor = ExtractorSimulado(
        {
            "distribuidora": "EDELAP",
            "total_a_pagar_ars": 1000,
        }
    )
    caso_uso = ParsearFacturaPdfUseCase(extractor)

    resultado = caso_uso.ejecutar(b"contenido PDF")

    assert isinstance(resultado, FacturaParseadaDTO)
    assert resultado.distribuidora == "EDELAP"
    assert resultado.total_a_pagar_ars == 1000
