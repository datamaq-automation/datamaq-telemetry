"""tests/unit/test_error_presenter_ocr.py."""

import pytest
import structlog
from fastapi import HTTPException

from src.adapters.presenters.error_presenter import ErrorPresenter
from src.domain.auth.exceptions import CodigoCambioInvalidoError, NoSePudoEnviarCodigoError
from src.domain.telemetria.exceptions import (
    DispositivoNoEncontradoError,
    DominioTelemetriaException,
    FacturaDistribuidoraIlegibleError,
    MacAddressInvalidaError,
    OcrNoDisponibleError,
    OcrTiempoExcedidoError,
)
from src.infrastructure.fastapi.error_handler import manejar_error_http

# Un mensaje interno con detalles operativos: nunca debe llegar al cliente.
_DETALLE_INTERNO = "No se pudo ejecutar Tesseract (error del sistema: FileNotFoundError)."


def test_ocr_no_disponible_responde_503_con_mensaje_generico() -> None:
    codigo, cuerpo = ErrorPresenter.presentar_excepcion(OcrNoDisponibleError(_DETALLE_INTERNO))

    assert codigo == 503
    assert cuerpo == {"error": "ServiceUnavailable", "mensaje": "ocr_no_disponible"}


def test_ocr_tiempo_excedido_responde_504_con_mensaje_generico() -> None:
    codigo, cuerpo = ErrorPresenter.presentar_excepcion(
        OcrTiempoExcedidoError("El OCR de la página 2 superó el tiempo máximo de 30 s.")
    )

    assert codigo == 504
    assert cuerpo == {"error": "GatewayTimeout", "mensaje": "ocr_tiempo_excedido"}


def test_los_mensajes_ocr_no_exponen_el_detalle_interno() -> None:
    _, cuerpo = ErrorPresenter.presentar_excepcion(OcrNoDisponibleError(_DETALLE_INTERNO))

    assert "Tesseract" not in str(cuerpo)
    assert "FileNotFoundError" not in str(cuerpo)


def test_factura_ilegible_sigue_respondiendo_422() -> None:
    codigo, cuerpo = ErrorPresenter.presentar_excepcion(FacturaDistribuidoraIlegibleError("No se pudo leer."))

    assert codigo == 422
    assert cuerpo == {"error": "DomainError", "mensaje": "No se pudo leer."}


def test_una_excepcion_de_dominio_generica_sigue_respondiendo_422() -> None:
    codigo, cuerpo = ErrorPresenter.presentar_excepcion(DominioTelemetriaException("Regla de dominio violada."))

    assert codigo == 422
    assert cuerpo == {"error": "DomainError", "mensaje": "Regla de dominio violada."}


@pytest.mark.parametrize(
    ("excepcion", "codigo_esperado", "error_esperado"),
    [
        (DispositivoNoEncontradoError("No existe."), 404, "NotFound"),
        (MacAddressInvalidaError("MAC inválida."), 400, "ValidationError"),
        # Los mapeos de cambio de contraseña comparten la tabla por tipo con los del OCR.
        (CodigoCambioInvalidoError("x"), 400, "ValidationError"),
        (NoSePudoEnviarCodigoError("x"), 503, "ServiceUnavailable"),
    ],
)
def test_los_mapeos_existentes_no_cambian(excepcion: Exception, codigo_esperado: int, error_esperado: str) -> None:
    codigo, cuerpo = ErrorPresenter.presentar_excepcion(excepcion)

    assert codigo == codigo_esperado
    assert cuerpo["error"] == error_esperado


def test_una_excepcion_no_mapeada_sigue_respondiendo_500() -> None:
    codigo, cuerpo = ErrorPresenter.presentar_excepcion(RuntimeError("boom"))

    assert codigo == 500
    assert cuerpo["error"] == "InternalServerError"


@pytest.mark.parametrize(
    ("excepcion", "codigo_esperado", "detalle_esperado"),
    [
        (OcrNoDisponibleError(_DETALLE_INTERNO), 503, "ocr_no_disponible"),
        (OcrTiempoExcedidoError("Se agotó el tiempo."), 504, "ocr_tiempo_excedido"),
        (FacturaDistribuidoraIlegibleError("No se pudo leer."), 422, "No se pudo leer."),
    ],
)
def test_manejar_error_http_eleva_el_codigo_y_el_detalle_del_presenter(
    excepcion: Exception, codigo_esperado: int, detalle_esperado: str
) -> None:
    with pytest.raises(HTTPException) as info:
        manejar_error_http(excepcion)

    assert info.value.status_code == codigo_esperado
    assert info.value.detail == detalle_esperado


def test_manejar_error_http_agrega_el_request_id_en_los_errores_5xx() -> None:
    structlog.contextvars.clear_contextvars()
    structlog.contextvars.bind_contextvars(request_id="req-123")
    try:
        with pytest.raises(HTTPException) as info:
            manejar_error_http(OcrTiempoExcedidoError("Se agotó el tiempo."))
    finally:
        structlog.contextvars.clear_contextvars()

    assert info.value.status_code == 504
    assert info.value.headers == {"X-Request-ID": "req-123"}
