"""tests/unit/test_configuracion_ocr.py — configuración del fallback OCR (#197) y su cableado en el router de facturas.

El fallback viene apagado: encender `OCR_FALLBACK_HABILITADO` es lo único que conecta el OCR al endpoint.
"""

import threading
from types import SimpleNamespace

import pytest

from src.domain.telemetria.exceptions import OcrNoDisponibleError
from src.infrastructure.fastapi.routes.facturas_router import get_parsear_factura_pdf_use_case
from src.infrastructure.ocr import procesador_factura_ocr, texto_pdf_escaneado
from src.infrastructure.ocr.extractor_texto_ocr import ResultadoOcr
from src.infrastructure.settings.config import ConfiguracionInvalidaError, Settings


def _settings(monkeypatch, **overrides) -> Settings:
    """Settings de prueba: perfil `test`, sin leer el `.env` local y con una contraseña inicial de relleno."""
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("DEFAULT_USER_PASSWORD", "clave-de-prueba-0123456789")
    return Settings(_env_file=None, **overrides)


def test_el_fallback_ocr_esta_apagado_por_defecto():
    assert Settings.model_fields["OCR_FALLBACK_HABILITADO"].default is False


def test_el_limite_de_ocr_simultaneos_es_2_por_defecto():
    assert Settings.model_fields["OCR_MAX_CONCURRENTES"].default == 2


def test_un_entorno_sin_variables_ocr_queda_apagado(monkeypatch):
    monkeypatch.delenv("OCR_FALLBACK_HABILITADO", raising=False)
    monkeypatch.delenv("OCR_MAX_CONCURRENTES", raising=False)

    settings = _settings(monkeypatch)

    assert settings.OCR_FALLBACK_HABILITADO is False
    assert settings.OCR_MAX_CONCURRENTES == 2


def test_las_variables_de_entorno_encienden_el_fallback_y_fijan_el_limite(monkeypatch):
    monkeypatch.setenv("OCR_FALLBACK_HABILITADO", "true")
    monkeypatch.setenv("OCR_MAX_CONCURRENTES", "3")

    settings = _settings(monkeypatch)

    assert settings.OCR_FALLBACK_HABILITADO is True
    assert settings.OCR_MAX_CONCURRENTES == 3


@pytest.mark.parametrize("valor", [0, -1])
def test_el_limite_de_ocr_simultaneos_debe_ser_al_menos_1(monkeypatch, valor):
    with pytest.raises(ConfiguracionInvalidaError, match="OCR_MAX_CONCURRENTES"):
        _settings(monkeypatch, OCR_MAX_CONCURRENTES=valor)


def test_el_router_no_conecta_el_ocr_con_el_fallback_apagado():
    caso_de_uso = get_parsear_factura_pdf_use_case(
        SimpleNamespace(OCR_FALLBACK_HABILITADO=False, OCR_MAX_CONCURRENTES=2)
    )

    assert caso_de_uso._extractor._extraer_texto_ocr is None


def test_el_router_conecta_el_ocr_con_el_fallback_encendido(monkeypatch):
    resultado = ResultadoOcr(texto="texto", confianza_media=80.0)
    llamadas: list[bytes] = []

    def reconocer_pdf_clasificado(pdf: bytes) -> ResultadoOcr:
        llamadas.append(pdf)
        return resultado

    monkeypatch.setattr(procesador_factura_ocr, "reconocer_pdf_clasificado", reconocer_pdf_clasificado)
    caso_de_uso = get_parsear_factura_pdf_use_case(
        SimpleNamespace(OCR_FALLBACK_HABILITADO=True, OCR_MAX_CONCURRENTES=2)
    )

    extraer_ocr = caso_de_uso._extractor._extraer_documento_ocr

    assert extraer_ocr is not None
    assert extraer_ocr(b"pdf") == resultado  # OCR detallado, con el tope de simultáneos
    assert llamadas == [b"pdf"]


def test_el_router_aplica_el_tope_configurado(monkeypatch):
    # Con OCR_MAX_CONCURRENTES=1 y un OCR en curso, el OCR de otra solicitud (otra factory) se rechaza.
    texto_pdf_escaneado.reiniciar_semaforos_de_ocr()
    entra, sale = threading.Event(), threading.Event()
    resultado = ResultadoOcr("texto", 80.0)
    llamadas: list[bytes] = []

    def ocr_bloqueado(pdf: bytes) -> ResultadoOcr:
        llamadas.append(pdf)
        entra.set()
        assert sale.wait(5)
        return resultado

    monkeypatch.setattr(procesador_factura_ocr, "reconocer_pdf_clasificado", ocr_bloqueado)
    configuracion = SimpleNamespace(OCR_FALLBACK_HABILITADO=True, OCR_MAX_CONCURRENTES=1)
    primero = get_parsear_factura_pdf_use_case(configuracion)._extractor._extraer_documento_ocr
    segundo = get_parsear_factura_pdf_use_case(configuracion)._extractor._extraer_documento_ocr
    assert primero is not None
    assert segundo is not None
    resultado_primero: list[ResultadoOcr] = []
    errores: list[BaseException] = []

    def ejecutar_primero() -> None:
        try:
            resultado_primero.append(primero(b"a"))
        except BaseException as error:
            errores.append(error)

    hilo = threading.Thread(target=ejecutar_primero)
    hilo.start()
    try:
        assert entra.wait(5)
        with pytest.raises(OcrNoDisponibleError):
            segundo(b"b")
    finally:
        sale.set()
        hilo.join(5)
        texto_pdf_escaneado.reiniciar_semaforos_de_ocr()

    assert not hilo.is_alive()
    assert errores == []
    assert resultado_primero == [resultado]
    assert llamadas == [b"a"]
