"""tests/integration/ocr/test_tesseract_real.py — Tests de integración del OCR con el Tesseract REAL.

Los tests de `tests/infrastructure/ocr/` simulan Tesseract. Estos NO: ejecutan el binario instalado para comprobar
lo que una simulación no puede demostrar (que el formato de salida, la lista de idiomas y los tiempos máximos
se comporten como suponen el extractor y el verificador).

Reglas del módulo:
- Si `tesseract` no está en el PATH, todo el módulo se OMITE (con el motivo).
- Si existe pero no responde, o le falta el idioma `spa`, los tests FALLAN: es una instalación rota y no debe
  quedar oculta como un salto. Tampoco se oculta un error de `verificar_tesseract`: la sonda de instalación es
  independiente (usa `subprocess` directamente) y se compara con lo que ve el verificador.
- Solo se usan imágenes y PDFs sintéticos, dibujados con la fuente que trae Pillow (no hace falta ninguna del
  sistema). Los resultados del OCR se comparan con tolerancia (sin distinguir mayúsculas y con un recall mínimo),
  porque el reconocimiento puede variar levemente entre versiones de Tesseract.

H3 (pendiente, no corregido aquí): si Tesseract devolviera un TSV sin filas, `pytesseract` entregaría `{}` y
`_reconstruir_lineas` lanzaría `KeyError`. Con el motor real no se observa (ver el último test del módulo).
"""

import io
import re
import shutil
import subprocess

import pdfplumber
import pytesseract
import pytest
from PIL import Image, ImageDraw, ImageFont

from src.domain.telemetria.exceptions import (
    FacturaDistribuidoraIlegibleError,
    OcrNoDisponibleError,
    OcrTiempoExcedidoError,
)
from src.infrastructure.ocr.extractor_texto_ocr import _reconstruir_lineas, extraer_texto_ocr
from src.infrastructure.ocr.preprocesador_imagen import preprocesar_pagina
from src.infrastructure.ocr.rasterizador_pdf import rasterizar_pdf
from src.infrastructure.ocr.verificador_tesseract import verificar_tesseract

_RUTA_TESSERACT = shutil.which("tesseract")

pytestmark = pytest.mark.skipif(
    _RUTA_TESSERACT is None,
    reason="Tesseract no está instalado (no figura en el PATH): no se pueden ejecutar los tests con el motor real.",
)

COLUMNAS_ESPERADAS = {
    "level",
    "page_num",
    "block_num",
    "par_num",
    "line_num",
    "word_num",
    "left",
    "top",
    "width",
    "height",
    "conf",
    "text",
}
LINEAS_FACTURA = (
    "FACTURA DE ENERGIA ELECTRICA",
    "Cliente numero 12345678 Periodo octubre 2026",
    "Potencia contratada 150 kW Potencia registrada 132 kW",
    "Total a pagar 1500 pesos vencimiento 15 de noviembre",
)
RECALL_MINIMO = 0.8  # fracción mínima de las palabras esperadas que deben aparecer en el texto reconocido
TAMANOS_DE_LETRA = (24, 40, 56)


# --- Datos sintéticos y utilidades -----------------------------------------------------------------------------


def _imagen_factura(tamano_letra: int) -> Image.Image:
    """Dibuja `LINEAS_FACTURA` en negro sobre fondo blanco, con la fuente escalable que incorpora Pillow."""
    imagen = Image.new("RGB", (1700, 140 + 90 * len(LINEAS_FACTURA)), "white")
    lapiz = ImageDraw.Draw(imagen)
    fuente = ImageFont.load_default(size=tamano_letra)
    for numero, linea in enumerate(LINEAS_FACTURA):
        lapiz.text((60, 60 + 90 * numero), linea, fill="black", font=fuente)
    return imagen


def _pagina_preprocesada(tamano_letra: int = 40) -> Image.Image:
    return preprocesar_pagina(_imagen_factura(tamano_letra))


def _pdf_solo_imagen(resolucion: int = 200) -> bytes:
    """PDF de una página que contiene solo una imagen, como un escaneo: no tiene texto nativo."""
    contenido = io.BytesIO()
    _imagen_factura(40).save(contenido, format="PDF", resolution=resolucion)
    return contenido.getvalue()


def _palabras(texto: str) -> list[str]:
    return re.findall(r"\w+", texto.lower())


def _recall(texto: str) -> float:
    """Fracción de las palabras de `LINEAS_FACTURA` que aparecen en `texto` (sin distinguir mayúsculas)."""
    esperadas = _palabras(" ".join(LINEAS_FACTURA))
    obtenidas = set(_palabras(texto))
    return sum(palabra in obtenidas for palabra in esperadas) / len(esperadas)


def _verificar_texto_reconocido(texto: str) -> None:
    assert isinstance(texto, str)
    assert _recall(texto) >= RECALL_MINIMO, f"recall {_recall(texto):.2f} menor que {RECALL_MINIMO}"
    assert "12345678" in texto and "1500" in texto  # los dígitos deben salir exactos
    assert len(texto.splitlines()) >= 3  # el orden de lectura conserva las líneas (hay 4 dibujadas)


# --- Instalación de Tesseract (sonda independiente del código bajo prueba) --------------------------------------


@pytest.fixture(scope="module", autouse=True)
def idiomas_instalados() -> set[str]:
    """Consulta `tesseract --list-langs` SIN usar `verificar_tesseract`, y falla si la instalación no sirve."""
    try:
        resultado = subprocess.run([_RUTA_TESSERACT, "--list-langs"], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as e:
        pytest.fail(f"Tesseract está en el PATH pero no se pudo ejecutar ({type(e).__name__}): instalación rota.")
    if resultado.returncode != 0:
        pytest.fail(f"`tesseract --list-langs` terminó con código {resultado.returncode}: instalación rota.")
    codigos = set((resultado.stdout + "\n" + resultado.stderr).split())
    if "spa" not in codigos:
        pytest.fail("Tesseract está instalado pero falta el idioma 'spa' (en Ubuntu: paquete tesseract-ocr-spa).")
    return codigos


@pytest.fixture(scope="module")
def datos_reales() -> dict:
    """Salida real de `image_to_data` sobre la imagen sintética (una sola ejecución por módulo)."""
    return pytesseract.image_to_data(_pagina_preprocesada(), lang="spa", output_type=pytesseract.Output.DICT)


# --- R1: contrato real de `image_to_data` -----------------------------------------------------------------------


def test_image_to_data_trae_las_columnas_con_largos_y_tipos_esperados(datos_reales):
    assert COLUMNAS_ESPERADAS <= set(datos_reales)  # puede haber columnas nuevas, pero no faltar las que usamos
    assert len({len(valores) for valores in datos_reales.values()}) == 1  # todas las columnas del mismo largo
    assert all(isinstance(texto, str) for texto in datos_reales["text"])
    assert all(isinstance(conf, int) and -1 <= conf <= 100 for conf in datos_reales["conf"])


def test_las_filas_sin_texto_tienen_confianza_menos_uno_y_las_palabras_una_valida(datos_reales):
    filas = list(zip(datos_reales["text"], datos_reales["conf"], strict=True))

    assert all(conf == -1 for texto, conf in filas if not texto.strip())
    confianzas_de_palabras = [conf for texto, conf in filas if texto.strip()]
    assert confianzas_de_palabras
    assert all(conf >= 0 for conf in confianzas_de_palabras)


def test_la_salida_real_se_reconstruye_en_lineas(datos_reales):
    lineas = _reconstruir_lineas(datos_reales)

    assert len(lineas) >= 3
    assert "12345678" in " ".join(lineas)


# --- R2: verificación real de idiomas ---------------------------------------------------------------------------


def test_verificar_tesseract_acepta_el_idioma_espanol():
    assert verificar_tesseract("spa") is None


def test_verificar_tesseract_acepta_cada_idioma_que_ve_la_sonda(idiomas_instalados):
    for codigo in sorted(idiomas_instalados & {"eng", "osd", "spa"}):
        assert verificar_tesseract(codigo) is None, codigo


def test_un_idioma_inexistente_se_rechaza_nombrandolo():
    with pytest.raises(OcrNoDisponibleError, match="'zzz'"):
        verificar_tesseract("zzz")


def test_con_varios_idiomas_se_nombra_solo_el_que_falta():
    with pytest.raises(OcrNoDisponibleError) as error:
        verificar_tesseract("spa+zzz")

    assert "'zzz'" in error.value.mensaje
    assert "'spa'" not in error.value.mensaje


# --- R3: OCR real de una imagen sintética -----------------------------------------------------------------------


@pytest.mark.parametrize("tamano_letra", TAMANOS_DE_LETRA)
def test_ocr_de_una_imagen_sintetica_reconoce_el_texto(tamano_letra):
    texto = extraer_texto_ocr([_pagina_preprocesada(tamano_letra)])

    _verificar_texto_reconocido(texto)


# --- R4: PDF sin texto nativo -> rasterizado -> OCR real --------------------------------------------------------


def test_el_pdf_sintetico_no_tiene_texto_nativo():
    with pdfplumber.open(io.BytesIO(_pdf_solo_imagen())) as documento:
        pagina = documento.pages[0]
        assert not (pagina.extract_text() or "").strip()
        assert len(pagina.images) == 1


def test_un_pdf_sin_texto_nativo_se_rasteriza_y_se_reconoce():
    paginas = rasterizar_pdf(_pdf_solo_imagen(200), dpi=200)

    texto = extraer_texto_ocr([preprocesar_pagina(pagina) for pagina in paginas])

    assert len(paginas) == 1
    _verificar_texto_reconocido(texto)


# --- R5: tiempos máximos reales ---------------------------------------------------------------------------------


def test_el_tiempo_maximo_por_pagina_se_agota_con_el_motor_real():
    with pytest.raises(OcrTiempoExcedidoError) as error:
        extraer_texto_ocr([_pagina_preprocesada()], timeout_pagina_s=0.001)

    assert error.value.mensaje == "El OCR de la página 1 superó el tiempo máximo de 0.001 s."
    # Fija el texto con el que `pytesseract` avisa el timeout: si cambiara, el extractor dejaría de reconocerlo.
    assert isinstance(error.value.__cause__, RuntimeError)
    assert str(error.value.__cause__) == "Tesseract process timeout"


def test_el_tiempo_total_se_agota_con_el_motor_real():
    with pytest.raises(OcrTiempoExcedidoError) as error:
        extraer_texto_ocr([_pagina_preprocesada()], timeout_total_s=0.001)

    # Si el total ya venció antes de empezar la página, el mensaje cambia el final; en ambos casos informa el total.
    assert error.value.mensaje.startswith("El OCR superó el tiempo total máximo de 0.001 s")


# --- R6: página en blanco ---------------------------------------------------------------------------------------


@pytest.mark.parametrize("fondo", [255, 0], ids=["blanca", "negra"])
def test_una_pagina_en_blanco_se_informa_como_sin_texto(fondo):
    pagina = Image.new("L", (800, 600), fondo)

    with pytest.raises(FacturaDistribuidoraIlegibleError, match="no reconoció texto"):
        extraer_texto_ocr([preprocesar_pagina(pagina)])


def test_el_motor_real_devuelve_al_menos_una_fila_aun_en_una_pagina_en_blanco():
    """Aviso para H3: mientras esto se cumpla, `{}` (TSV sin filas) no aparece con el motor real."""
    datos = pytesseract.image_to_data(Image.new("L", (800, 600), 255), lang="spa", output_type=pytesseract.Output.DICT)

    assert COLUMNAS_ESPERADAS <= set(datos)
    assert len(datos["text"]) >= 1
