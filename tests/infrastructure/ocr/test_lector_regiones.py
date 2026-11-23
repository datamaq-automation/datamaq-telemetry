"""tests/infrastructure/ocr/test_lector_regiones.py — recorte y lectura de regiones, con Tesseract simulado."""

import pytest
from PIL import Image

from src.domain.telemetria.exceptions import OcrNoDisponibleError, OcrTiempoExcedidoError
from src.infrastructure.ocr import extractor_texto_ocr as extractor
from src.infrastructure.ocr import lector_regiones as lector
from src.infrastructure.ocr.extractor_texto_ocr import TIMEOUT_PAGINA_S
from src.infrastructure.ocr.lector_regiones import (
    ConfiguracionLectura,
    LecturaRegion,
    leer_region,
    recortar_region,
)
from src.infrastructure.ocr.localizador_regiones import Caja, RegionCampo
from src.infrastructure.ocr.palabras_ocr import PalabraOcr


def _imagen_con_pixeles_distintos(ancho: int = 40, alto: int = 30, modo: str = "L") -> Image.Image:
    """Cada píxel (x, y) vale un número distinto y determinista, para comprobar el recorte exacto."""
    imagen = Image.new("L", (ancho, alto))
    imagen.putdata([(x * 7 + y * 13) % 256 for y in range(alto) for x in range(ancho)])
    return imagen.convert(modo)


class ReconocedorFalso:
    """Reemplaza a `reconocer_palabras`: anota lo que recibe y devuelve (o lanza) lo que se le indicó."""

    def __init__(self, resultado):
        self.resultado = resultado
        self.llamadas = []

    def __call__(self, imagen, **kwargs):
        self.llamadas.append((imagen, kwargs))
        if isinstance(self.resultado, BaseException):
            raise self.resultado
        return self.resultado


@pytest.fixture
def reconocedor(monkeypatch):
    falso = ReconocedorFalso([])
    monkeypatch.setattr(lector, "reconocer_palabras", falso)
    return falso


def _palabra(texto, izquierda, arriba, ancho, alto, confianza, linea=1):
    return PalabraOcr(texto, izquierda, arriba, ancho, alto, confianza, 1, 1, linea)


# --- recortar_region --------------------------------------------------------------------------------------------


def test_el_recorte_tiene_exactamente_los_pixeles_de_la_caja():
    imagen = _imagen_con_pixeles_distintos()

    recorte, efectiva = recortar_region(imagen, Caja(5, 3, 15, 10))

    assert efectiva == Caja(5, 3, 15, 10)
    assert recorte.size == (10, 7)
    assert recorte.getpixel((0, 0)) == imagen.getpixel((5, 3))
    assert recorte.getpixel((9, 6)) == imagen.getpixel((14, 9))
    assert recorte.tobytes() == bytes(imagen.getpixel((x, y)) for y in range(3, 10) for x in range(5, 15))


def test_el_recorte_es_una_copia_y_no_modifica_la_imagen_original():
    imagen = _imagen_con_pixeles_distintos()
    antes = imagen.tobytes()

    recorte, _ = recortar_region(imagen, Caja(0, 0, 10, 10))
    recorte.putpixel((0, 0), 255 - recorte.getpixel((0, 0)))

    assert imagen.tobytes() == antes


def test_una_caja_que_sobresale_se_acota_a_la_imagen_y_se_informa_la_caja_efectiva():
    imagen = _imagen_con_pixeles_distintos(40, 30)

    recorte, efectiva = recortar_region(imagen, Caja(-5, -2, 50, 10))

    assert efectiva == Caja(0, 0, 40, 10)
    assert recorte.size == (40, 10)


@pytest.mark.parametrize(
    "caja",
    [
        Caja(10, 10, 10, 20),  # ancho cero
        Caja(10, 10, 20, 10),  # alto cero
        Caja(20, 10, 10, 20),  # invertida en x
        Caja(10, 20, 20, 10),  # invertida en y
    ],
)
def test_una_caja_vacia_o_invertida_se_rechaza(caja):
    with pytest.raises(ValueError, match="positivos"):
        recortar_region(_imagen_con_pixeles_distintos(), caja)


@pytest.mark.parametrize(
    "caja", [Caja(40, 0, 50, 10), Caja(0, 30, 10, 40), Caja(-20, -20, 0, 0), Caja(100, 100, 120, 120)]
)
def test_una_caja_totalmente_fuera_de_la_imagen_se_rechaza(caja):
    with pytest.raises(ValueError, match="fuera de la imagen"):
        recortar_region(_imagen_con_pixeles_distintos(40, 30), caja)


def test_una_imagen_sin_dimensiones_positivas_se_rechaza():
    with pytest.raises(ValueError, match="ancho y alto positivos"):
        recortar_region(Image.new("L", (0, 0)), Caja(0, 0, 10, 10))


# --- ConfiguracionLectura ---------------------------------------------------------------------------------------


def test_los_valores_por_defecto_son_los_aprobados():
    configuracion = ConfiguracionLectura()

    assert configuracion.escala == 3
    assert configuracion.modo_segmentacion == 7
    assert configuracion.caracteres_permitidos is None  # la lista blanca está apagada
    assert configuracion.borde_px == 20
    assert configuracion.opciones_tesseract == "--psm 7"


def test_la_lista_blanca_se_agrega_a_las_opciones_de_tesseract():
    configuracion = ConfiguracionLectura(modo_segmentacion=6, caracteres_permitidos="0123456789,.")

    assert configuracion.opciones_tesseract == "--psm 6 -c tessedit_char_whitelist=0123456789,."


@pytest.mark.parametrize(
    "argumentos",
    [
        {"escala": 0},
        {"escala": 9},
        {"escala": 2.5},
        {"escala": True},
        {"escala": "3"},
        {"modo_segmentacion": 2},
        {"modo_segmentacion": 14},
        {"modo_segmentacion": 7.0},
        {"borde_px": -1},
        {"borde_px": 201},
        {"borde_px": None},
        {"caracteres_permitidos": ""},
        {"caracteres_permitidos": 123},
        {"caracteres_permitidos": "0 1"},
        {"caracteres_permitidos": "0'1"},
        {"caracteres_permitidos": 'a"b'},
        {"caracteres_permitidos": "a\\b"},
        {"caracteres_permitidos": "12\x003"},  # NUL: rompería la ejecución de Tesseract
        {"caracteres_permitidos": "12\n3"},
        {"caracteres_permitidos": "12\t3"},
        {"caracteres_permitidos": "12\x073"},  # carácter de control
        {"caracteres_permitidos": "12​3"},  # espacio de ancho cero: invisible
    ],
)
def test_una_configuracion_invalida_se_rechaza(argumentos):
    with pytest.raises(ValueError):
        ConfiguracionLectura(**argumentos)


@pytest.mark.parametrize(
    "argumentos",
    [
        {"escala": 1},
        {"escala": 8},
        {"borde_px": 0},
        {"borde_px": 200},
        {"caracteres_permitidos": "0123456789.,/-"},
        {"caracteres_permitidos": "áéñ°$%"},  # imprimibles no ASCII
    ],
)
def test_los_limites_de_la_configuracion_son_validos(argumentos):
    ConfiguracionLectura(**argumentos)


# --- leer_region ------------------------------------------------------------------------------------------------


def test_a_tesseract_llega_la_imagen_ampliada_con_borde_y_las_opciones_esperadas(reconocedor):
    imagen = _imagen_con_pixeles_distintos(100, 60)

    leer_region(imagen, Caja(10, 10, 50, 30), configuracion=ConfiguracionLectura(escala=3, borde_px=20))

    ((enviada, kwargs),) = reconocedor.llamadas
    assert enviada.mode == "L"
    assert enviada.size == (40 * 3 + 2 * 20, 20 * 3 + 2 * 20)
    assert kwargs["configuracion"] == "--psm 7"
    assert kwargs["idioma"] == "spa"
    assert kwargs["timeout_s"] == TIMEOUT_PAGINA_S


def test_el_borde_agregado_es_blanco(reconocedor):
    imagen = Image.new("L", (100, 60), 0)  # recorte totalmente negro: cualquier blanco sale del borde

    leer_region(imagen, Caja(10, 10, 50, 30), configuracion=ConfiguracionLectura(escala=2, borde_px=5))

    enviada = reconocedor.llamadas[0][0]
    ancho, alto = enviada.size
    assert enviada.getpixel((0, 0)) == 255
    assert enviada.getpixel((ancho - 1, alto - 1)) == 255
    assert enviada.getpixel((ancho // 2, alto // 2)) == 0


def test_sin_escala_ni_borde_se_envia_el_recorte_con_su_tamano(reconocedor):
    leer_region(
        _imagen_con_pixeles_distintos(), Caja(5, 3, 15, 10), configuracion=ConfiguracionLectura(escala=1, borde_px=0)
    )

    assert reconocedor.llamadas[0][0].size == (10, 7)


@pytest.mark.parametrize("modo", ["L", "RGB", "RGBA", "P", "1"])
def test_acepta_imagenes_de_distintos_modos_de_color(reconocedor, modo):
    leer_region(_imagen_con_pixeles_distintos(modo=modo), Caja(0, 0, 20, 10))

    assert reconocedor.llamadas[0][0].mode == "L"


def test_pasa_el_idioma_el_tiempo_y_la_lista_blanca(reconocedor):
    configuracion = ConfiguracionLectura(modo_segmentacion=8, caracteres_permitidos="0123456789")

    leer_region(
        _imagen_con_pixeles_distintos(), Caja(0, 0, 20, 10), configuracion=configuracion, idioma="eng", timeout_s=5
    )

    kwargs = reconocedor.llamadas[0][1]
    assert kwargs == {
        "idioma": "eng",
        "timeout_s": 5,
        "configuracion": "--psm 8 -c tessedit_char_whitelist=0123456789",
        "verificar": True,
    }


def test_por_defecto_se_verifica_tesseract_y_se_puede_omitir(reconocedor):
    imagen = _imagen_con_pixeles_distintos()

    leer_region(imagen, Caja(0, 0, 20, 10))
    leer_region(imagen, Caja(0, 0, 20, 10), verificar=False)

    assert [llamada[1]["verificar"] for llamada in reconocedor.llamadas] == [True, False]


def test_une_el_texto_en_orden_y_promedia_la_confianza(reconocedor):
    reconocedor.resultado = [
        _palabra("TOTAL", 60, 60, 120, 60, 90.0),
        _palabra("1500", 210, 60, 90, 60, 80.0),
    ]

    lectura = leer_region(_imagen_con_pixeles_distintos(100, 60), Caja(10, 10, 50, 30))

    assert lectura.texto == "TOTAL 1500"
    assert lectura.confianza == pytest.approx(85.0)


def test_las_palabras_vuelven_en_coordenadas_del_recorte_original(reconocedor):
    # Con escala 3 y borde 20: una palabra en (80, 50) de 60x30 en la imagen enviada está en (20, 10) de 20x10.
    reconocedor.resultado = [_palabra("abc", 80, 50, 60, 30, 70.0, linea=2)]

    lectura = leer_region(_imagen_con_pixeles_distintos(100, 60), Caja(10, 10, 50, 30))

    assert lectura.palabras == (PalabraOcr("abc", 20, 10, 20, 10, 70.0, 1, 1, 2),)


# Recorte de 40x20 px (Caja(10, 10, 50, 30) sobre una imagen de 100x60), escala 3 y borde 20: Tesseract ve una imagen
# de 160x100, y el recorte original ocupa x de 20 a 140 e y de 20 a 80 (el resto es borde blanco).
def _leer_una_palabra(reconocedor, izquierda, arriba, ancho, alto):
    reconocedor.resultado = [_palabra("x", izquierda, arriba, ancho, alto, 70.0)]
    lectura = leer_region(_imagen_con_pixeles_distintos(100, 60), Caja(10, 10, 50, 30))
    return lectura.palabras[0]


def test_una_palabra_diminuta_conserva_una_caja_con_area(reconocedor):
    palabra = _leer_una_palabra(reconocedor, 80, 50, 1, 1)  # 1x1 px en la imagen ampliada: menos de un píxel original

    assert (palabra.izquierda, palabra.arriba, palabra.ancho, palabra.alto) == (20, 10, 1, 1)
    assert palabra.tiene_caja_valida


def test_una_palabra_que_invade_el_borde_izquierdo_queda_acotada_al_recorte(reconocedor):
    palabra = _leer_una_palabra(reconocedor, 10, 50, 30, 30)  # arranca 10 px antes del recorte

    assert (palabra.izquierda, palabra.ancho) == (0, 7)  # de 0 a ceil((40 - 20) / 3)


def test_una_palabra_que_invade_el_borde_superior_queda_acotada_al_recorte(reconocedor):
    palabra = _leer_una_palabra(reconocedor, 80, 5, 30, 30)

    assert (palabra.arriba, palabra.alto) == (0, 5)  # de 0 a ceil((35 - 20) / 3)


def test_una_palabra_que_invade_el_borde_derecho_e_inferior_queda_acotada_al_recorte(reconocedor):
    palabra = _leer_una_palabra(reconocedor, 130, 70, 60, 60)  # llega a x=190 e y=130; el recorte acaba en 140 y 80

    assert (palabra.izquierda, palabra.derecha) == (36, 40)  # el recorte mide 40 px de ancho
    assert (palabra.arriba, palabra.abajo) == (16, 20)  # y 20 de alto


@pytest.mark.parametrize(
    ("izquierda", "arriba"),
    [(2, 50), (150, 50), (80, 2), (80, 90)],  # entera sobre el borde izquierdo, derecho, superior e inferior
)
def test_una_palabra_entera_sobre_el_borde_agregado_queda_con_caja_vacia_dentro_del_recorte(
    reconocedor, izquierda, arriba
):
    palabra = _leer_una_palabra(reconocedor, izquierda, arriba, 10, 10)

    assert palabra.ancho == 0 or palabra.alto == 0
    assert 0 <= palabra.izquierda <= 40 and 0 <= palabra.arriba <= 20
    assert not palabra.tiene_caja_valida


def test_con_escala_1_y_sin_borde_las_coordenadas_no_cambian(reconocedor):
    reconocedor.resultado = [_palabra("x", 3, 4, 5, 6, 70.0)]
    configuracion = ConfiguracionLectura(escala=1, borde_px=0)

    lectura = leer_region(_imagen_con_pixeles_distintos(100, 60), Caja(10, 10, 50, 30), configuracion=configuracion)

    assert (lectura.palabras[0].izquierda, lectura.palabras[0].arriba) == (3, 4)
    assert (lectura.palabras[0].ancho, lectura.palabras[0].alto) == (5, 6)


def test_un_recorte_sin_texto_no_es_un_error(reconocedor):
    reconocedor.resultado = []

    lectura = leer_region(_imagen_con_pixeles_distintos(), Caja(0, 0, 20, 10))

    assert lectura == LecturaRegion("", Caja(0, 0, 20, 10), "", None, ())


def test_una_region_del_localizador_conserva_el_nombre_del_campo_y_usa_la_caja_de_la_region(reconocedor):
    region = RegionCampo("total", etiqueta=Caja(0, 0, 5, 5), region=Caja(5, 3, 15, 10))

    lectura = leer_region(_imagen_con_pixeles_distintos(), region)

    assert lectura.campo == "total"
    assert lectura.caja == Caja(5, 3, 15, 10)
    assert reconocedor.llamadas[0][0].size == (10 * 3 + 40, 7 * 3 + 40)


def test_la_caja_informada_es_la_efectiva_cuando_se_acota(reconocedor):
    lectura = leer_region(_imagen_con_pixeles_distintos(40, 30), Caja(30, 20, 60, 50))

    assert lectura.caja == Caja(30, 20, 40, 30)


def test_no_modifica_la_imagen_original(reconocedor):
    imagen = _imagen_con_pixeles_distintos()
    antes = imagen.tobytes()

    leer_region(imagen, Caja(0, 0, 20, 10))

    assert imagen.tobytes() == antes
    assert imagen.size == (40, 30)


@pytest.fixture
def sin_preprocesar(monkeypatch):
    """Hace fallar cualquier intento de preprocesar: prueba que una validación ocurre ANTES de procesar nada."""

    def no_deberia_llamarse(*args, **kwargs):
        raise AssertionError("se preprocesó una imagen que debía rechazarse antes")

    monkeypatch.setattr(lector, "preprocesar_pagina", no_deberia_llamarse)


def test_un_recorte_de_lado_excesivo_se_rechaza_antes_de_procesar(reconocedor, sin_preprocesar):
    imagen = Image.new("L", (3000, 100), 255)

    with pytest.raises(ValueError, match="lado máximo"):
        leer_region(imagen, Caja(0, 0, 3000, 100), configuracion=ConfiguracionLectura(escala=8))  # 24 040 px de ancho

    assert reconocedor.llamadas == []


def test_un_recorte_de_area_excesiva_se_rechaza_aunque_ningun_lado_lo_sea(reconocedor, sin_preprocesar):
    imagen = Image.new("L", (2000, 1000), 255)

    with pytest.raises(ValueError, match="área máxima"):
        leer_region(
            imagen, Caja(0, 0, 2000, 1000)
        )  # escala 3 y borde 20: 6040x3040 = 18,4 MP, con lados menores a 10 000

    assert reconocedor.llamadas == []


def test_una_region_razonable_no_se_ve_afectada_por_los_limites(reconocedor):
    leer_region(Image.new("L", (1240, 1754), 255), Caja(100, 1500, 400, 1560))  # 300x60: unos 0,2 MP ya ampliado

    assert reconocedor.llamadas[0][0].size == (300 * 3 + 40, 60 * 3 + 40)


def test_el_area_maxima_se_mide_sobre_la_imagen_final_con_escala_y_borde(monkeypatch, reconocedor):
    monkeypatch.setattr(lector, "AREA_MAXIMA_PX", 1_000)
    imagen = Image.new("L", (100, 100), 255)
    sin_ampliar = ConfiguracionLectura(escala=1, borde_px=0)

    leer_region(imagen, Caja(0, 0, 40, 25), configuracion=sin_ampliar)  # 40x25 = 1000: justo en el límite
    with pytest.raises(ValueError, match="área máxima"):
        leer_region(imagen, Caja(0, 0, 40, 26), configuracion=sin_ampliar)  # 1040
    with pytest.raises(ValueError, match="área máxima"):
        leer_region(imagen, Caja(0, 0, 20, 13), configuracion=ConfiguracionLectura(escala=2, borde_px=0))  # 40x26
    with pytest.raises(ValueError, match="área máxima"):
        leer_region(
            imagen, Caja(0, 0, 20, 20), configuracion=ConfiguracionLectura(escala=1, borde_px=10)
        )  # 40x40 = 1600


def test_el_lado_maximo_se_mide_sobre_la_imagen_final_y_admite_el_limite_exacto(monkeypatch, reconocedor):
    monkeypatch.setattr(lector, "LADO_MAXIMO_PX", 100)
    imagen = Image.new("L", (200, 200), 255)

    leer_region(imagen, Caja(0, 0, 60, 10), configuracion=ConfiguracionLectura(escala=1, borde_px=20))  # 100x50
    with pytest.raises(ValueError, match="lado máximo"):
        leer_region(imagen, Caja(0, 0, 61, 10), configuracion=ConfiguracionLectura(escala=1, borde_px=20))  # 101x50


@pytest.mark.parametrize("timeout", [0, -1, float("inf"), float("nan")])
def test_un_tiempo_maximo_invalido_se_rechaza_antes_de_recortar_o_procesar(reconocedor, sin_preprocesar, timeout):
    fuera_de_la_imagen = Caja(500, 500, 600, 600)  # si se validara después, el error sería otro

    with pytest.raises(ValueError, match="timeout_s"):
        leer_region(_imagen_con_pixeles_distintos(), fuera_de_la_imagen, timeout_s=timeout)

    assert reconocedor.llamadas == []


def test_una_caja_invalida_se_rechaza_antes_de_ejecutar_tesseract(reconocedor):
    with pytest.raises(ValueError):
        leer_region(_imagen_con_pixeles_distintos(), Caja(50, 50, 60, 60))

    assert reconocedor.llamadas == []


@pytest.mark.parametrize("error", [OcrNoDisponibleError("sin tesseract"), OcrTiempoExcedidoError("tiempo agotado")])
def test_los_errores_de_tesseract_se_propagan(reconocedor, error):
    reconocedor.resultado = error

    with pytest.raises(type(error)):
        leer_region(_imagen_con_pixeles_distintos(), Caja(0, 0, 20, 10))


def test_no_registra_el_texto_leido_en_ninguna_capa(monkeypatch, caplog):
    """Se simula solo `pytesseract`: el lector y `reconocer_palabras` reales corren, así que un log del texto en
    cualquiera de los dos (a cualquier nivel) haría fallar el test. Se comprueba que la captura sí funciona."""
    datos = {
        "text": ["", "SECRETO"],
        "left": [0, 60],
        "top": [0, 60],
        "width": [160, 80],
        "height": [100, 30],
        "conf": [-1, 91],
        "block_num": [1, 1],
        "par_num": [0, 1],
        "line_num": [0, 1],
    }
    monkeypatch.setattr(extractor, "verificar_tesseract", lambda idioma: None)
    monkeypatch.setattr(extractor.pytesseract, "image_to_data", lambda imagen, **kwargs: datos)

    with caplog.at_level("DEBUG"):
        extractor.logger.info("control de la captura de logs")
        lectura = leer_region(_imagen_con_pixeles_distintos(), Caja(0, 0, 20, 10))

    assert lectura.texto == "SECRETO"  # el texto sí se leyó...
    assert "control de la captura de logs" in caplog.text  # ...y la captura de logs está activa...
    assert "SECRETO" not in caplog.text  # ...pero ningún log lo contiene.
