"""tests/unit/domain/test_excepciones_ocr.py — Tests de las excepciones del OCR de facturas escaneadas."""

import pytest

from src.domain.telemetria.exceptions import (
    DominioTelemetriaException,
    FacturaDistribuidoraIlegibleError,
    OcrNoDisponibleError,
    OcrTiempoExcedidoError,
)

EXCEPCIONES_OCR = [OcrNoDisponibleError, OcrTiempoExcedidoError]


@pytest.mark.parametrize("excepcion", EXCEPCIONES_OCR)
def test_son_excepciones_del_dominio_de_telemetria(excepcion):
    assert issubclass(excepcion, DominioTelemetriaException)
    assert issubclass(excepcion, Exception)


@pytest.mark.parametrize("excepcion", EXCEPCIONES_OCR)
def test_no_son_una_factura_ilegible(excepcion):
    # El router del procesamiento de facturas solo atrapa FacturaDistribuidoraIlegibleError (un problema del
    # documento). Un OCR no disponible o un tiempo excedido no deben confundirse con eso.
    assert not issubclass(excepcion, FacturaDistribuidoraIlegibleError)
    assert not issubclass(FacturaDistribuidoraIlegibleError, excepcion)


def test_una_no_es_subclase_de_la_otra():
    assert not issubclass(OcrNoDisponibleError, OcrTiempoExcedidoError)
    assert not issubclass(OcrTiempoExcedidoError, OcrNoDisponibleError)


@pytest.mark.parametrize("excepcion", EXCEPCIONES_OCR)
def test_el_mensaje_coincide_con_str_de_la_excepcion(excepcion):
    error = excepcion("Mensaje operativo de prueba.")

    assert error.mensaje == "Mensaje operativo de prueba."
    assert str(error) == error.mensaje


@pytest.mark.parametrize("excepcion", EXCEPCIONES_OCR)
def test_el_mensaje_es_obligatorio(excepcion):
    with pytest.raises(TypeError):
        excepcion()


def test_ocr_no_disponible_se_atrapa_por_separado():
    with pytest.raises(OcrNoDisponibleError):
        try:
            raise OcrNoDisponibleError("Tesseract no está instalado o no está disponible en el PATH.")
        except OcrTiempoExcedidoError:  # no debe atrapar esta
            pytest.fail("OcrTiempoExcedidoError no debe atrapar un OcrNoDisponibleError")


def test_ocr_tiempo_excedido_se_atrapa_por_separado():
    with pytest.raises(OcrTiempoExcedidoError):
        try:
            raise OcrTiempoExcedidoError("El OCR superó el tiempo máximo de 30 s en la página 2.")
        except OcrNoDisponibleError:  # no debe atrapar esta
            pytest.fail("OcrNoDisponibleError no debe atrapar un OcrTiempoExcedidoError")


@pytest.mark.parametrize("excepcion", EXCEPCIONES_OCR)
def test_no_las_atrapa_el_manejo_de_factura_ilegible(excepcion):
    with pytest.raises(excepcion):
        try:
            raise excepcion("Mensaje operativo de prueba.")
        except FacturaDistribuidoraIlegibleError:
            pytest.fail("Una excepción del OCR no debe atraparse como factura ilegible")


@pytest.mark.parametrize("excepcion", EXCEPCIONES_OCR)
def test_conservan_la_causa_original_al_encadenarse(excepcion):
    causa = OSError("causa original")

    with pytest.raises(excepcion) as error:
        try:
            raise causa
        except OSError as e:
            raise excepcion("Mensaje operativo de prueba.") from e

    assert error.value.__cause__ is causa
