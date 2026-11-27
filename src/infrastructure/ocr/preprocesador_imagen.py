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

Hay además un paso EXPERIMENTAL, opcional y apagado por defecto, pendiente de evaluar con facturas reales
(con los valores por defecto el resultado es exactamente el de los pasos 1 a 3):

- Corrección de inclinación (`corregir_inclinacion=True`): endereza la página si estima que está girada.
  Se aplica después del autocontraste y antes del filtro de mediana. Ver `correccion_inclinacion.py`.

Es independiente de la distribuidora: solo recibe y devuelve imágenes.
"""

from PIL import Image, ImageFilter, ImageOps

from src.infrastructure.ocr.correccion_inclinacion import calcular_angulo_correccion, girar_imagen

# Ventana (impar) del filtro de mediana: 3x3 elimina puntos aislados sin borrar trazos finos.
_TAMANO_VENTANA_RUIDO = 3
_NIVEL_NEGRO = 0
_NIVEL_BLANCO = 255
_NIVELES_DE_GRIS = 256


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


def preprocesar_pagina(
    imagen: Image.Image,
    *,
    aplicar_otsu: bool = False,
    corregir_inclinacion: bool = False,
) -> Image.Image:
    """Devuelve una copia de la página lista para Tesseract, siempre en modo "L" (escala de grises).

    Por defecto aplica escala de grises, autocontraste y filtro de mediana: la imagen conserva sus
    tonos de gris. Con `aplicar_otsu=True` agrega además la binarización con el umbral de Otsu y la
    imagen queda solo con los valores 0 y 255. Todas las opciones se pasan siempre por nombre, para que no
    se activen por accidente con un argumento posicional.

    Opciones experimentales (apagadas por defecto; con todas apagadas el resultado es el de siempre):
    - `corregir_inclinacion`: endereza la página (después del autocontraste y antes de la mediana) si estima que
      está girada; si no está segura, la deja como está. Ver `correccion_inclinacion.calcular_angulo_correccion`.

    No modifica la imagen recibida. Acepta cualquier modo de color de Pillow (RGB, RGBA, L, 1, P).
    """
    gris = ImageOps.grayscale(imagen)
    contrastada = ImageOps.autocontrast(gris)
    if corregir_inclinacion:
        contrastada = girar_imagen(contrastada, calcular_angulo_correccion(contrastada))
    sin_ruido = contrastada.filter(ImageFilter.MedianFilter(size=_TAMANO_VENTANA_RUIDO))
    if not aplicar_otsu:
        return sin_ruido
    umbral = calcular_umbral_otsu(sin_ruido.histogram())
    return binarizar(sin_ruido, umbral)
