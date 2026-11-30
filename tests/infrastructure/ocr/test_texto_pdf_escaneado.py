"""tests/infrastructure/ocr/test_texto_pdf_escaneado.py — la orquestación del OCR, con todos los componentes simulados."""

import pytest
from PIL import Image

from src.domain.telemetria.exceptions import (
    FacturaDistribuidoraIlegibleError,
    OcrNoDisponibleError,
    OcrTiempoExcedidoError,
)
from src.infrastructure.ocr import texto_pdf_escaneado as modulo
from src.infrastructure.ocr.extractor_texto_ocr import ResultadoOcr

PDF = b"%PDF-1.7 simulado"


@pytest.fixture
def llamadas(monkeypatch) -> list[tuple]:
    """Simula los cuatro componentes y registra el orden y los argumentos con que se los invoca."""
    registro: list[tuple] = []
    paginas = [Image.new("RGB", (4, 4), "white"), Image.new("RGB", (4, 4), "black")]
    preprocesadas = [Image.new("L", (4, 4), 255), Image.new("L", (4, 4), 0)]

    def verificar() -> None:
        registro.append(("verificar",))

    def rasterizar(contenido: bytes) -> list[Image.Image]:
        registro.append(("rasterizar", contenido))
        return paginas

    def preprocesar(pagina: Image.Image) -> Image.Image:
        registro.append(("preprocesar", pagina))
        return preprocesadas[paginas.index(pagina)]

    def reconocer(paginas_recibidas: list[Image.Image]) -> str:
        registro.append(("reconocer", paginas_recibidas))
        return "texto reconocido"

    monkeypatch.setattr(modulo, "verificar_tesseract", verificar)
    monkeypatch.setattr(modulo, "rasterizar_pdf", rasterizar)
    monkeypatch.setattr(modulo, "preprocesar_pagina", preprocesar)
    monkeypatch.setattr(modulo, "extraer_texto_ocr", reconocer)
    registro.append(("paginas", paginas, preprocesadas))  # solo para que los tests accedan a las imágenes
    return registro


def test_devuelve_el_texto_que_reconoce_el_ocr(llamadas):
    assert modulo.extraer_texto_pdf_escaneado(PDF) == "texto reconocido"


def test_verifica_rasteriza_preprocesa_y_reconoce_en_ese_orden(llamadas):
    modulo.extraer_texto_pdf_escaneado(PDF)

    pasos = [paso[0] for paso in llamadas if paso[0] != "paginas"]
    assert pasos == ["verificar", "rasterizar", "preprocesar", "preprocesar", "reconocer"]


def test_rasteriza_los_bytes_recibidos(llamadas):
    modulo.extraer_texto_pdf_escaneado(PDF)

    assert ("rasterizar", PDF) in llamadas


def test_el_ocr_recibe_las_paginas_preprocesadas_en_orden(llamadas):
    modulo.extraer_texto_pdf_escaneado(PDF)

    _, _, preprocesadas = next(paso for paso in llamadas if paso[0] == "paginas")
    recibidas = next(paso[1] for paso in llamadas if paso[0] == "reconocer")
    assert recibidas == preprocesadas


# --- reconocer_pdf_escaneado: el texto y la confianza media (Step 6.3) -----------------------------------------------


@pytest.fixture
def detallado(llamadas, monkeypatch) -> list[tuple]:
    """Además de lo que simula `llamadas`, simula `reconocer_texto_ocr` y registra con qué páginas se lo invoca."""

    def reconocer_detallado(paginas_recibidas: list[Image.Image]) -> ResultadoOcr:
        llamadas.append(("reconocer_detallado", paginas_recibidas))
        return ResultadoOcr(texto="texto reconocido", confianza_media=83.5)

    monkeypatch.setattr(modulo, "reconocer_texto_ocr", reconocer_detallado)
    return llamadas


def test_reconocer_pdf_escaneado_devuelve_el_texto_y_la_confianza_del_ocr(detallado):
    assert modulo.reconocer_pdf_escaneado(PDF) == ResultadoOcr(texto="texto reconocido", confianza_media=83.5)


def test_reconocer_pdf_escaneado_sigue_el_mismo_orden_y_entrega_las_mismas_paginas(detallado):
    modulo.reconocer_pdf_escaneado(PDF)

    pasos = [paso[0] for paso in detallado if paso[0] != "paginas"]
    assert pasos == ["verificar", "rasterizar", "preprocesar", "preprocesar", "reconocer_detallado"]
    assert ("rasterizar", PDF) in detallado
    _, _, preprocesadas = next(paso for paso in detallado if paso[0] == "paginas")
    assert next(paso[1] for paso in detallado if paso[0] == "reconocer_detallado") == preprocesadas


def test_el_texto_de_las_dos_funciones_es_el_mismo(detallado):
    assert modulo.extraer_texto_pdf_escaneado(PDF) == modulo.reconocer_pdf_escaneado(PDF).texto == "texto reconocido"


def test_la_funcion_que_devuelve_str_no_usa_el_ocr_detallado(detallado):
    modulo.extraer_texto_pdf_escaneado(PDF)

    assert "reconocer_detallado" not in [paso[0] for paso in detallado]
    assert "reconocer" in [paso[0] for paso in detallado]


def test_si_tesseract_no_esta_disponible_reconocer_pdf_escaneado_no_rasteriza(monkeypatch):
    rasterizado: list[bytes] = []

    def verificar_que_falla() -> None:
        raise OcrNoDisponibleError("Tesseract no está instalado.")

    monkeypatch.setattr(modulo, "verificar_tesseract", verificar_que_falla)
    monkeypatch.setattr(modulo, "rasterizar_pdf", lambda contenido: rasterizado.append(contenido) or [])

    with pytest.raises(OcrNoDisponibleError):
        modulo.reconocer_pdf_escaneado(PDF)

    assert rasterizado == []


@pytest.mark.parametrize(
    "error",
    [
        OcrTiempoExcedidoError("Tiempo agotado."),
        OcrNoDisponibleError("Tesseract falló."),
        FacturaDistribuidoraIlegibleError("Texto ilegible."),
    ],
)
def test_los_errores_del_ocr_detallado_llegan_sin_traducirse(detallado, monkeypatch, error):
    def reconocer_que_falla(paginas: list[Image.Image]) -> ResultadoOcr:
        raise error

    monkeypatch.setattr(modulo, "reconocer_texto_ocr", reconocer_que_falla)

    with pytest.raises(type(error)) as info:
        modulo.reconocer_pdf_escaneado(PDF)

    assert info.value is error


def test_si_tesseract_no_esta_disponible_no_se_rasteriza(monkeypatch):
    rasterizado: list[bytes] = []

    def verificar_que_falla() -> None:
        raise OcrNoDisponibleError("Tesseract no está instalado.")

    monkeypatch.setattr(modulo, "verificar_tesseract", verificar_que_falla)
    monkeypatch.setattr(modulo, "rasterizar_pdf", lambda contenido: rasterizado.append(contenido) or [])

    with pytest.raises(OcrNoDisponibleError):
        modulo.extraer_texto_pdf_escaneado(PDF)

    assert rasterizado == []


@pytest.mark.parametrize(
    "error",
    [
        OcrTiempoExcedidoError("Tiempo agotado."),
        OcrNoDisponibleError("Tesseract falló."),
        FacturaDistribuidoraIlegibleError("Texto ilegible."),
    ],
)
def test_los_errores_del_ocr_llegan_sin_traducirse(llamadas, monkeypatch, error):
    def reconocer_que_falla(paginas: list[Image.Image]) -> str:
        raise error

    monkeypatch.setattr(modulo, "extraer_texto_ocr", reconocer_que_falla)

    with pytest.raises(type(error)) as info:
        modulo.extraer_texto_pdf_escaneado(PDF)

    assert info.value is error


def test_un_error_del_rasterizador_llega_sin_traducirse(llamadas, monkeypatch):
    error = FacturaDistribuidoraIlegibleError("El PDF tiene 9 páginas y el límite para OCR es 5.")

    def rasterizar_que_falla(contenido: bytes) -> list[Image.Image]:
        raise error

    monkeypatch.setattr(modulo, "rasterizar_pdf", rasterizar_que_falla)

    with pytest.raises(FacturaDistribuidoraIlegibleError) as info:
        modulo.extraer_texto_pdf_escaneado(PDF)

    assert info.value is error


def test_factory_clasificada_aplica_limite_y_devuelve_resultado_del_procesador(monkeypatch):
    from src.infrastructure.ocr import procesador_factura_ocr

    resultado = ResultadoOcr("factura nativa y escaneada", 86.0)
    monkeypatch.setattr(procesador_factura_ocr, "reconocer_pdf_clasificado", lambda contenido: resultado)
    modulo.reiniciar_semaforos_de_ocr()
    extraer = modulo.crear_extractor_pdf_clasificado(1)

    assert extraer(PDF) == resultado
