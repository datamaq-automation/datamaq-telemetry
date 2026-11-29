# tests/unit/test_parser_factura_timeout_no_enmascarado.py
"""El parser de facturas no disfraza timeouts ni errores inesperados de PDF ilegible (#457)."""

import pytest

from src.domain.telemetria.exceptions import FacturaDistribuidoraIlegibleError
from src.infrastructure.pdfplumber import parser_factura_distribuidora as pfd
from src.infrastructure.pdfplumber.factura_parser_factory import FacturaParserFactory

PDF_BASURA = b"esto no es un pdf " * 50


def _abrir_que_agota_el_tiempo(*args, **kwargs):
    # Mismo efecto que el hook de #380 (SIGALRM) disparado mientras pdfplumber abre el archivo.
    raise TimeoutError("Test excedió el timeout de seguridad de 120s (#380)")


def test_timeout_al_abrir_el_pdf_llega_como_timeout_error(monkeypatch, tmp_path):
    monkeypatch.setattr(pfd.pdfplumber, "open", _abrir_que_agota_el_tiempo)
    ruta = tmp_path / "factura.pdf"
    ruta.write_bytes(b"%PDF-1.4\n")

    with pytest.raises(TimeoutError) as info:
        pfd._extraer_texto(str(ruta))

    assert not isinstance(info.value, FacturaDistribuidoraIlegibleError)


def test_timeout_al_abrir_el_pdf_recibido_en_memoria_llega_como_timeout_error(monkeypatch):
    monkeypatch.setattr(pfd.pdfplumber, "open", _abrir_que_agota_el_tiempo)

    with pytest.raises(TimeoutError) as info:
        pfd._extraer_texto_desde_bytes(PDF_BASURA)

    assert not isinstance(info.value, FacturaDistribuidoraIlegibleError)


def test_timeout_durante_la_extraccion_de_texto_llega_como_timeout_error(monkeypatch):
    class _PaginaQueAgotaElTiempo:
        def extract_text(self):
            raise TimeoutError("Test excedió el timeout de seguridad de 120s (#380)")

    class _PdfConPagina:
        pages = (_PaginaQueAgotaElTiempo(),)

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    monkeypatch.setattr(pfd.pdfplumber, "open", lambda *a, **k: _PdfConPagina())

    with pytest.raises(TimeoutError):
        pfd._extraer_texto_desde_bytes(PDF_BASURA)


def test_pdf_realmente_ilegible_sigue_dando_factura_ilegible(tmp_path):
    ruta = tmp_path / "basura.pdf"
    ruta.write_bytes(PDF_BASURA)

    with pytest.raises(FacturaDistribuidoraIlegibleError):
        pfd._extraer_texto(str(ruta))
    with pytest.raises(FacturaDistribuidoraIlegibleError):
        pfd._extraer_texto_desde_bytes(PDF_BASURA)


def test_archivo_inexistente_sigue_dando_factura_ilegible(tmp_path):
    with pytest.raises(FacturaDistribuidoraIlegibleError):
        pfd._extraer_texto(str(tmp_path / "no_existe.pdf"))


def test_error_inesperado_se_propaga_sin_envolverse(monkeypatch):
    # Decisión de #457: un error que no es de lectura de PDF no se presenta como factura ilegible.
    def _abrir_con_bug(*args, **kwargs):
        raise ValueError("bug interno del parser")

    monkeypatch.setattr(pfd.pdfplumber, "open", _abrir_con_bug)

    with pytest.raises(ValueError, match="bug interno"):
        pfd._extraer_texto_desde_bytes(PDF_BASURA)


def test_factory_detectar_y_crear_propaga_el_timeout(monkeypatch, tmp_path):
    monkeypatch.setattr(pfd.pdfplumber, "open", _abrir_que_agota_el_tiempo)
    ruta = tmp_path / "factura.pdf"
    ruta.write_bytes(PDF_BASURA)

    with pytest.raises(TimeoutError) as info:
        FacturaParserFactory.detectar_y_crear(ruta)

    assert not isinstance(info.value, FacturaDistribuidoraIlegibleError)


def test_cammesa_parsear_propaga_el_timeout(monkeypatch, tmp_path):
    monkeypatch.setattr(pfd.pdfplumber, "open", _abrir_que_agota_el_tiempo)
    ruta = tmp_path / "factura.pdf"
    ruta.write_bytes(PDF_BASURA)

    with pytest.raises(TimeoutError) as info:
        pfd.ParserFacturaEnergiaCammesa().parsear(str(ruta), "planta-test")

    assert not isinstance(info.value, FacturaDistribuidoraIlegibleError)


def test_cammesa_pdf_sin_paginas_sigue_siendo_factura_ilegible(monkeypatch, tmp_path):
    class _PdfSinPaginas:
        pages = ()

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    monkeypatch.setattr(pfd.pdfplumber, "open", lambda *a, **k: _PdfSinPaginas())
    ruta = tmp_path / "vacio.pdf"
    ruta.write_bytes(PDF_BASURA)

    with pytest.raises(FacturaDistribuidoraIlegibleError, match="vacío"):
        pfd.ParserFacturaEnergiaCammesa().parsear(str(ruta), "planta-test")


class _PdfQueAgotaElTiempoAlLeerPagina:
    """pdfplumber envuelve en PdfminerException el error de procesar la página (page.layout)."""

    pages = ()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _pagina_que_envuelve_timeout():
    from pdfplumber.utils.exceptions import PdfminerException

    class _Pagina:
        def extract_text(self):
            raise PdfminerException(TimeoutError("Test excedió el timeout de seguridad de 120s (#380)"))

        def extract_words(self):
            raise PdfminerException(TimeoutError("Test excedió el timeout de seguridad de 120s (#380)"))

    return _Pagina()


def _pdf_con_pagina_que_envuelve_timeout():
    pdf = _PdfQueAgotaElTiempoAlLeerPagina()
    pdf.pages = (_pagina_que_envuelve_timeout(),)
    return pdf


def test_timeout_envuelto_por_pdfplumber_llega_como_timeout_en_la_lectura_de_texto(monkeypatch):
    monkeypatch.setattr(pfd.pdfplumber, "open", lambda *a, **k: _pdf_con_pagina_que_envuelve_timeout())

    with pytest.raises(TimeoutError) as info:
        pfd._extraer_texto_desde_bytes(PDF_BASURA)

    assert not isinstance(info.value, FacturaDistribuidoraIlegibleError)


def test_timeout_envuelto_por_pdfplumber_llega_como_timeout_en_extraccion_de_palabras(monkeypatch, tmp_path):
    monkeypatch.setattr(pfd.pdfplumber, "open", lambda *a, **k: _pdf_con_pagina_que_envuelve_timeout())
    ruta = tmp_path / "factura.pdf"
    ruta.write_bytes(PDF_BASURA)

    with pytest.raises(TimeoutError) as info:
        pfd.ParserFacturaEnergiaCammesa().parsear(str(ruta), "planta-test")

    assert not isinstance(info.value, FacturaDistribuidoraIlegibleError)


def test_timeout_envuelto_por_pdfplumber_llega_como_timeout_en_la_fabrica(monkeypatch, tmp_path):
    monkeypatch.setattr(pfd.pdfplumber, "open", lambda *a, **k: _pdf_con_pagina_que_envuelve_timeout())
    ruta = tmp_path / "factura.pdf"
    ruta.write_bytes(PDF_BASURA)

    with pytest.raises(TimeoutError) as info:
        FacturaParserFactory.detectar_y_crear(ruta)

    assert not isinstance(info.value, FacturaDistribuidoraIlegibleError)


def test_pdf_ilegible_envuelto_en_pdfminer_sigue_siendo_factura_ilegible(monkeypatch):
    from pdfplumber.utils.exceptions import PdfminerException

    def _pdf_corrupto(*args, **kwargs):
        raise PdfminerException(ValueError("estructura de PDF no válida"))

    monkeypatch.setattr(pfd.pdfplumber, "open", _pdf_corrupto)

    with pytest.raises(FacturaDistribuidoraIlegibleError):
        pfd._extraer_texto_desde_bytes(PDF_BASURA)
