"""tests/infrastructure/ocr/test_rasterizador_pdf.py — Tests del rasterizado de PDF a imágenes PIL en memoria."""

import gc
import io
import tempfile
from concurrent.futures import ThreadPoolExecutor

import pytest
from PIL import Image
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

from src.domain.telemetria.exceptions import FacturaDistribuidoraIlegibleError
from src.infrastructure.ocr.rasterizador_pdf import (
    DPI_MAXIMO,
    DPI_POR_DEFECTO,
    MAX_PAGINAS_POR_DEFECTO,
    rasterizar_paginas_pdf,
    rasterizar_pdf,
)


def _pdf(paginas: int = 1, tamano: tuple[float, float] = A4) -> bytes:
    """PDF sintético de `paginas` páginas, cada una con un texto distinto. Se genera en memoria."""
    buffer = io.BytesIO()
    lienzo = canvas.Canvas(buffer, pagesize=tamano)
    for numero in range(1, paginas + 1):
        lienzo.setFont("Helvetica", 24)
        lienzo.drawString(72, tamano[1] - 100, f"Pagina {numero} de prueba")
        lienzo.showPage()
    lienzo.save()
    return buffer.getvalue()


def _assert_tamano_a4(imagen: Image.Image, dpi: int) -> None:
    """Una A4 mide 595,28 x 841,89 puntos; a `dpi` puntos por pulgada, píxeles = puntos * dpi / 72 (±1 px)."""
    assert abs(imagen.width - A4[0] * dpi / 72) <= 1.0
    assert abs(imagen.height - A4[1] * dpi / 72) <= 1.0


def test_rasteriza_pdf_de_una_pagina_como_imagen_pil_rgb_de_tamano_a4():
    paginas = rasterizar_pdf(_pdf(1))

    assert len(paginas) == 1
    assert isinstance(paginas[0], Image.Image)
    assert paginas[0].mode == "RGB"
    _assert_tamano_a4(paginas[0], DPI_POR_DEFECTO)


def test_la_imagen_tiene_fondo_blanco_y_texto_negro():
    imagen = rasterizar_pdf(_pdf(1), dpi=72)[0]

    minimo, maximo = imagen.convert("L").getextrema()
    assert maximo == 255  # el fondo de la hoja es blanco
    assert minimo < 128  # hay tinta oscura: el texto se dibujó


def test_rasteriza_pdf_de_varias_paginas_en_orden():
    paginas = rasterizar_pdf(_pdf(3), dpi=72)

    assert len(paginas) == 3
    assert all(isinstance(p, Image.Image) for p in paginas)
    assert len({p.size for p in paginas}) == 1  # todas del mismo tamaño
    assert paginas[0].tobytes() != paginas[1].tobytes()  # cada página dice algo distinto
    assert paginas[1].tobytes() != paginas[2].tobytes()


def test_rasteriza_solo_paginas_seleccionadas_y_conserva_indices():
    paginas = rasterizar_paginas_pdf(_pdf(6), [4, 0, 2], dpi=72)
    assert list(paginas) == [4, 0, 2]
    assert all(isinstance(imagen, Image.Image) for imagen in paginas.values())
    assert paginas[4].tobytes() != paginas[0].tobytes()
    assert paginas[0].tobytes() != paginas[2].tobytes()


def test_rasteriza_cantidad_seleccionada_sin_limitar_total_del_pdf():
    paginas = rasterizar_paginas_pdf(_pdf(6), [5], dpi=72)
    assert list(paginas) == [5]
    assert paginas[5].mode == "RGB"
    _assert_tamano_a4(paginas[5], 72)


def test_rechaza_mas_paginas_seleccionadas_que_el_limite_ocr():
    with pytest.raises(FacturaDistribuidoraIlegibleError, match="límite"):
        rasterizar_paginas_pdf(_pdf(6), [0, 1, 2, 3, 4, 5], dpi=72)


def test_rechaza_indice_seleccionado_fuera_de_rango():
    with pytest.raises(ValueError, match="fuera de rango"):
        rasterizar_paginas_pdf(_pdf(3), [3], dpi=72)


@pytest.mark.parametrize("indices", [[-1], [1, 1], [True]])
def test_rechaza_indices_seleccionados_invalidos(indices):
    with pytest.raises(ValueError):
        rasterizar_paginas_pdf(_pdf(3), indices, dpi=72)


@pytest.mark.parametrize("dpi", [72, 150, 300])
def test_el_dpi_es_configurable_y_cambia_el_tamano(dpi):
    _assert_tamano_a4(rasterizar_pdf(_pdf(1), dpi=dpi)[0], dpi)


def test_pdf_vacio_lanza_error_claro():
    with pytest.raises(FacturaDistribuidoraIlegibleError, match="vacío"):
        rasterizar_pdf(b"")


@pytest.mark.parametrize("contenido", [b"esto no es un pdf", b"%PDF-1.4\nbasura sin estructura"])
def test_bytes_que_no_son_un_pdf_lanzan_error_claro(contenido):
    with pytest.raises(FacturaDistribuidoraIlegibleError, match="No se pudo abrir"):
        rasterizar_pdf(contenido)


def test_el_limite_por_defecto_es_de_5_paginas():
    assert MAX_PAGINAS_POR_DEFECTO == 5
    assert len(rasterizar_pdf(_pdf(5), dpi=72)) == 5  # justo en el límite: se acepta

    with pytest.raises(FacturaDistribuidoraIlegibleError, match="límite"):
        rasterizar_pdf(_pdf(6), dpi=72)


def test_el_limite_de_paginas_es_configurable():
    assert len(rasterizar_pdf(_pdf(3), dpi=72, max_paginas=3)) == 3

    with pytest.raises(FacturaDistribuidoraIlegibleError, match="3 páginas"):
        rasterizar_pdf(_pdf(3), dpi=72, max_paginas=2)


def test_una_pagina_gigante_se_rechaza_sin_renderizarla():
    pdf_gigante = _pdf(1, tamano=(14400, 14400))  # el máximo que admite el formato PDF

    with pytest.raises(FacturaDistribuidoraIlegibleError, match="demasiado grande"):
        rasterizar_pdf(pdf_gigante)


@pytest.mark.parametrize("dpi", [0, -72, DPI_MAXIMO + 1])
def test_dpi_fuera_de_rango_es_un_error_de_uso(dpi):
    with pytest.raises(ValueError, match="dpi"):
        rasterizar_pdf(_pdf(1), dpi=dpi)


def test_max_paginas_menor_a_uno_es_un_error_de_uso():
    with pytest.raises(ValueError, match="max_paginas"):
        rasterizar_pdf(_pdf(1), max_paginas=0)


def test_las_imagenes_siguen_siendo_validas_despues_de_liberar_pdfium():
    paginas = rasterizar_pdf(_pdf(2), dpi=72)
    gc.collect()  # fuerza la liberación de cualquier recurso que hubiera quedado

    for pagina in paginas:
        datos = pagina.tobytes()
        assert len(datos) == pagina.width * pagina.height * 3
        assert datos == pagina.tobytes()  # el contenido es estable


def test_funciona_solo_en_memoria_sin_archivos_temporales(monkeypatch, tmp_path):
    def _prohibido(*args, **kwargs):
        raise AssertionError("el rasterizador no debe usar archivos temporales")

    for nombre in ("NamedTemporaryFile", "TemporaryFile", "mkstemp", "mkdtemp"):
        monkeypatch.setattr(tempfile, nombre, _prohibido)
    monkeypatch.chdir(tmp_path)

    assert len(rasterizar_pdf(_pdf(1), dpi=72)) == 1
    assert list(tmp_path.iterdir()) == []  # tampoco dejó archivos en la carpeta de trabajo


def test_es_seguro_usarlo_desde_varios_hilos_a_la_vez():
    pdf = _pdf(2)

    with ThreadPoolExecutor(max_workers=4) as pool:
        resultados = list(pool.map(lambda _: rasterizar_pdf(pdf, dpi=72), range(8)))

    assert all(len(paginas) == 2 for paginas in resultados)
