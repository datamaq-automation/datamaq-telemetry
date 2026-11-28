"""src/infrastructure/ocr/preprocesador_imagen.py — limpia una página rasterizada antes de pasarla al OCR.

Un OCR rinde mucho mejor sobre una imagen limpia y con buen contraste. Este módulo aplica, con Pillow
solamente (sin OpenCV ni NumPy), estos pasos sobre una página ya convertida a imagen:

1. Escala de grises: el color no aporta información para leer texto.
2. Autocontraste: estira el histograma para aprovechar todo el rango de grises (0-255).
3. Reducción de ruido: un filtro de mediana elimina puntos aislados sin borrar los trazos del texto.
4. (Opcional) Binarización con Otsu: cada píxel pasa a negro o blanco según un umbral que se calcula
   automáticamente con el método de Otsu. NO se aplica por defecto: es un umbral global y, cuando la
   iluminación es desigual (por ejemplo, una sombra sobre la hoja), puede dejar zonas enteras en negro y
   destruir el texto. En una prueba local con una única factura sintética degradada con sombra, los pasos
   1 a 3 leyeron mejor que los pasos 1 a 4; el resultado es preliminar y no permite generalizar. Se
   mantiene disponible para poder compararlo (`aplicar_otsu=True`).

Hay además dos pasos EXPERIMENTALES, opcionales y apagados por defecto, pendientes de evaluar con facturas
reales (con los valores por defecto el resultado es exactamente el de los pasos 1 a 3):

- Corrección de inclinación (`corregir_inclinacion=True`): endereza la página si estima que está girada.
  Se aplica después del autocontraste y antes del filtro de mediana. Ver `correccion_inclinacion.py`.
- Binarización adaptativa (`binarizacion_adaptativa=True`): alternativa a Otsu que compara cada píxel con el
  promedio de su entorno, en lugar de usar un único umbral para toda la página. Resiste mejor las sombras,
  pero puede dejar ruido (ver `binarizar_adaptativa`).

Es independiente de la distribuidora: solo recibe y devuelve imágenes.
"""

import math

from PIL import Image, ImageChops, ImageFilter, ImageOps

from src.infrastructure.ocr.correccion_inclinacion import calcular_angulo_correccion, girar_imagen

# Ventana (impar) del filtro de mediana: 3x3 elimina puntos aislados sin borrar trazos finos.
_TAMANO_VENTANA_RUIDO = 3
_NIVEL_NEGRO = 0
_NIVEL_BLANCO = 255
_NIVELES_DE_GRIS = 256

# Binarización adaptativa. Valores iniciales PROVISIONALES, pensados para una página a 300 DPI (un carácter mide
# unas decenas de píxeles): el radio debe ser algo mayor que un carácter. Pendientes de calibrar con facturas reales.
RADIO_ADAPTATIVO_PX = 25.0
MARGEN_ADAPTATIVO = 18  # cuántos niveles de gris más oscuro que su entorno debe ser un píxel para pasar a negro


def calcular_umbral_otsu(histograma: list[int]) -> int:
    """Calcula el umbral de Otsu a partir del histograma de una imagen en escala de grises.

    El método de Otsu prueba cada nivel de gris como umbral posible, divide los píxeles en dos grupos
    (los que quedan por debajo y los que quedan por encima) y elige el nivel que mejor los separa, es decir,
    el que maximiza la varianza entre ambos grupos. Funciona bien cuando la imagen tiene dos poblaciones
    claras: fondo claro y tinta oscura.

    `histograma` tiene 256 posiciones: cuántos píxeles hay de cada nivel de gris. Si todos los píxeles
    tienen el mismo nivel (o el histograma está vacío) no hay nada que separar y devuelve 0.
    """
    total = sum(histograma)
    suma_total = sum(nivel * cantidad for nivel, cantidad in enumerate(histograma))

    peso_fondo = 0
    suma_fondo = 0.0
    mejor_varianza = -1.0
    umbral = 0
    for nivel, cantidad in enumerate(histograma):
        peso_fondo += cantidad
        if peso_fondo == 0:
            continue
        peso_frente = total - peso_fondo
        if peso_frente == 0:
            break
        suma_fondo += nivel * cantidad
        media_fondo = suma_fondo / peso_fondo
        media_frente = (suma_total - suma_fondo) / peso_frente
        varianza_entre_grupos = peso_fondo * peso_frente * (media_fondo - media_frente) ** 2
        if varianza_entre_grupos > mejor_varianza:
            mejor_varianza = varianza_entre_grupos
            umbral = nivel
    return umbral


def binarizar(imagen: Image.Image, umbral: int) -> Image.Image:
    """Convierte una imagen en escala de grises (modo "L") a blanco y negro puro.

    Los píxeles con nivel mayor que `umbral` pasan a blanco (255); el resto, a negro (0).
    """
    tabla = [_NIVEL_BLANCO if nivel > umbral else _NIVEL_NEGRO for nivel in range(_NIVELES_DE_GRIS)]
    return imagen.point(tabla)


def binarizar_adaptativa(
    imagen: Image.Image, *, radio: float = RADIO_ADAPTATIVO_PX, margen: int = MARGEN_ADAPTATIVO
) -> Image.Image:
    """Convierte una imagen en escala de grises a blanco y negro puro comparando cada píxel con su entorno.

    Otsu usa un único umbral para toda la página; si hay una sombra, una mitad de la hoja queda toda negra. Aquí
    cada píxel se compara con el promedio de los píxeles que lo rodean (un desenfoque gaussiano de `radio`
    píxeles): pasa a negro solo si es al menos `margen` niveles más oscuro que ese promedio; si no, a blanco.

    Ojo con el ruido: en una zona sin texto, el grano o el borde de una sombra pueden superar el margen y dejar
    manchas negras, y los trazos muy gruesos pueden quedar huecos. Un `margen` más alto deja menos ruido y
    pierde trazos tenues; un `radio` más chico sigue mejor los cambios de luz y vacía los trazos gruesos.

    Devuelve siempre modo "L" con solo los valores 0 y 255. No modifica la imagen recibida. Lanza `ValueError`
    si `radio` no es un número finito mayor que 0 o `margen` no está entre 0 y 255 (error de uso).
    """
    if not math.isfinite(radio) or radio <= 0:
        raise ValueError(f"radio debe ser un número finito mayor que 0, se recibió {radio}.")
    if not 0 <= margen <= _NIVEL_BLANCO:
        raise ValueError(f"margen debe estar entre 0 y {_NIVEL_BLANCO}, se recibió {margen}.")
    gris = ImageOps.grayscale(imagen)
    entorno = gris.filter(ImageFilter.GaussianBlur(radius=radio))
    mas_oscuro_que_el_entorno = ImageChops.subtract(entorno, gris)  # se satura en 0 donde el píxel es más claro
    tabla = [_NIVEL_NEGRO if nivel > margen else _NIVEL_BLANCO for nivel in range(_NIVELES_DE_GRIS)]
    return mas_oscuro_que_el_entorno.point(tabla)


def preprocesar_pagina(
    imagen: Image.Image,
    *,
    aplicar_otsu: bool = False,
    corregir_inclinacion: bool = False,
    binarizacion_adaptativa: bool = False,
    radio_adaptativo: float = RADIO_ADAPTATIVO_PX,
    margen_adaptativo: int = MARGEN_ADAPTATIVO,
) -> Image.Image:
    """Devuelve una copia de la página lista para Tesseract, siempre en modo "L" (escala de grises).

    Por defecto aplica escala de grises, autocontraste y filtro de mediana: la imagen conserva sus
    tonos de gris. Con `aplicar_otsu=True` agrega además la binarización con el umbral de Otsu y la
    imagen queda solo con los valores 0 y 255. Todas las opciones se pasan siempre por nombre, para que no
    se activen por accidente con un argumento posicional.

    Opciones experimentales (apagadas por defecto; con todas apagadas el resultado es el de siempre):
    - `corregir_inclinacion`: endereza la página (después del autocontraste y antes de la mediana) si estima que
      está girada; si no está segura, la deja como está. Ver `correccion_inclinacion.calcular_angulo_correccion`.
    - `binarizacion_adaptativa`: binariza comparando cada píxel con su entorno (`binarizar_adaptativa`, con
      `radio_adaptativo` y `margen_adaptativo`). Es excluyente con `aplicar_otsu`.

    No modifica la imagen recibida. Acepta cualquier modo de color de Pillow (RGB, RGBA, L, 1, P).
    Lanza `ValueError` si se piden a la vez `aplicar_otsu` y `binarizacion_adaptativa` (son dos formas de
    binarizar, no se combinan) o si los parámetros adaptativos están fuera de rango.
    """
    if aplicar_otsu and binarizacion_adaptativa:
        raise ValueError("aplicar_otsu y binarizacion_adaptativa son excluyentes: elija una sola binarización.")
    gris = ImageOps.grayscale(imagen)
    contrastada = ImageOps.autocontrast(gris)
    if corregir_inclinacion:
        contrastada = girar_imagen(contrastada, calcular_angulo_correccion(contrastada))
    sin_ruido = contrastada.filter(ImageFilter.MedianFilter(size=_TAMANO_VENTANA_RUIDO))
    if binarizacion_adaptativa:
        return binarizar_adaptativa(sin_ruido, radio=radio_adaptativo, margen=margen_adaptativo)
    if not aplicar_otsu:
        return sin_ruido
    umbral = calcular_umbral_otsu(sin_ruido.histogram())
    return binarizar(sin_ruido, umbral)
