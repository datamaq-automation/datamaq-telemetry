"""src/infrastructure/ocr/correccion_inclinacion.py — estima y corrige la inclinación (deskew) de una página.

Un escáner o una foto puede dejar la página girada unos grados. Las líneas de texto dejan de ser horizontales y
el OCR rinde peor. Este módulo, con Pillow solamente (sin OpenCV ni NumPy), estima ese giro y permite deshacerlo.

Cómo se estima (perfil de proyección): si el texto está horizontal, al sumar los píxeles de cada fila se obtienen
filas muy oscuras (líneas de texto) alternadas con filas muy claras (el espacio entre líneas): el perfil varía
mucho. Si la página está girada, las líneas se "reparten" entre varias filas y el perfil se aplana. Entonces se
prueban varios giros sobre una copia reducida de la página y se elige el que más contraste le da al perfil.

El módulo es conservador: ante la duda NO corrige (devuelve 0), porque rotar siempre suaviza un poco el texto y
una corrección equivocada empeora la página. Es independiente de la distribuidora: solo recibe y devuelve imágenes.

Convención de signos: los ángulos son los de `Image.rotate` de Pillow (positivo = giro antihorario). El valor
que devuelve `calcular_angulo_correccion` es el que hay que pasar a `girar_imagen` para enderezar la página: si la
página fue girada +2°, devuelve -2°.
"""

from PIL import Image, ImageOps

ANCHO_DE_ANALISIS_PX = 600  # la estimación se hace sobre una copia reducida: es mucho más rápida y alcanza
RANGO_MAXIMO_GRADOS = 5.0  # solo se corrigen inclinaciones de hasta ±5°: más allá no se confía en la estimación
FACTOR_DE_DETECCION = 3  # se busca hasta 3 veces el rango (±15°) para reconocer las inclinaciones fuera de él
PASO_GRUESO_GRADOS = 0.5  # primera pasada, sobre todo el rango
PASO_FINO_GRADOS = 0.1  # segunda pasada, alrededor del mejor ángulo de la primera
_CANDIDATOS_FINOS_POR_LADO = 5  # la pasada fina prueba ±0,5° alrededor del mejor ángulo grueso
INCLINACION_MINIMA_GRADOS = 0.3  # por debajo de esto la corrección no vale lo que cuesta (suaviza el texto)
MEJORA_MINIMA = 1.05  # el puntaje del mejor ángulo debe superar en un 5 % al de la página sin girar
CONTENIDO_MINIMO = 0.002  # fracción mínima de píxeles de "tinta" (el color minoritario) para fiarse del perfil

_NIVEL_BLANCO = 255
_UMBRAL_TINTA = 128


def calcular_angulo_correccion(
    imagen: Image.Image,
    *,
    rango_maximo: float = RANGO_MAXIMO_GRADOS,
    inclinacion_minima: float = INCLINACION_MINIMA_GRADOS,
    mejora_minima: float = MEJORA_MINIMA,
) -> float:
    """Devuelve el ángulo (en grados) con el que hay que girar `imagen` para enderezarla, o 0.0 si no conviene.

    Devuelve 0.0 (no corregir) cuando:
    - la página tiene muy poco contenido (en blanco, negra, uniforme o con apenas unas marcas);
    - el mejor ángulo queda fuera de `rango_maximo`, o en el borde de la zona explorada (hasta
      `FACTOR_DE_DETECCION` veces el rango): la inclinación real es mayor y la estimación no es fiable;
    - el mejor ángulo es menor que `inclinacion_minima`;
    - el mejor ángulo no mejora el puntaje de la página sin girar en al menos el factor `mejora_minima`.

    No modifica la imagen. Lanza `ValueError` si algún parámetro está fuera de rango (error de uso).
    """
    if rango_maximo <= 0:
        raise ValueError(f"rango_maximo debe ser mayor que 0, se recibió {rango_maximo}.")
    if inclinacion_minima < 0:
        raise ValueError(f"inclinacion_minima no puede ser negativa, se recibió {inclinacion_minima}.")
    if mejora_minima < 1:
        raise ValueError(f"mejora_minima debe ser al menos 1, se recibió {mejora_minima}.")

    reducida = _reducir_para_analisis(imagen)
    if not _tiene_contenido_suficiente(reducida):
        return 0.0
    puntaje_sin_girar = _puntaje(reducida, 0.0)
    if puntaje_sin_girar <= 0:
        return 0.0

    # La búsqueda gruesa explora un rango MAYOR que el que se corrige: si la inclinación real está fuera del rango,
    # el mejor ángulo cae fuera (o en el borde) y no se corrige. Si se buscara solo dentro del rango, una página
    # muy inclinada podría dar un máximo falso adentro (las líneas de texto, al repetirse, "calzan" con otro ángulo).
    pasos = int(rango_maximo * FACTOR_DE_DETECCION / PASO_GRUESO_GRADOS)
    limite_de_busqueda = pasos * PASO_GRUESO_GRADOS
    gruesos = [round(i * PASO_GRUESO_GRADOS, 4) for i in range(-pasos, pasos + 1)]
    mejor_grueso = max(gruesos, key=lambda angulo: _puntaje(reducida, angulo))
    if abs(mejor_grueso) > rango_maximo or abs(mejor_grueso) >= limite_de_busqueda:
        return 0.0

    finos = [
        round(mejor_grueso + i * PASO_FINO_GRADOS, 4)
        for i in range(-_CANDIDATOS_FINOS_POR_LADO, _CANDIDATOS_FINOS_POR_LADO + 1)
    ]
    mejor = max(finos, key=lambda angulo: _puntaje(reducida, angulo))
    if abs(mejor) > rango_maximo or abs(mejor) < inclinacion_minima:
        return 0.0
    if _puntaje(reducida, mejor) / puntaje_sin_girar < mejora_minima:
        return 0.0
    return mejor


def girar_imagen(imagen: Image.Image, angulo: float) -> Image.Image:
    """Devuelve una copia de `imagen` girada `angulo` grados (positivo = antihorario), con el fondo en blanco.

    Conserva el tamaño y el modo de color. Se usa remuestreo bicúbico, que suaviza menos el texto que el
    bilineal. Con `angulo == 0` devuelve una copia idéntica, sin remuestrear. No modifica la imagen recibida.
    """
    if angulo == 0:
        return imagen.copy()
    bandas = len(imagen.getbands())
    relleno = _NIVEL_BLANCO if bandas == 1 else (_NIVEL_BLANCO,) * bandas
    return imagen.rotate(angulo, resample=Image.Resampling.BICUBIC, fillcolor=relleno)


def _reducir_para_analisis(imagen: Image.Image) -> Image.Image:
    gris = ImageOps.grayscale(imagen)
    if gris.width > ANCHO_DE_ANALISIS_PX:
        alto = max(1, round(gris.height * ANCHO_DE_ANALISIS_PX / gris.width))
        gris = gris.resize((ANCHO_DE_ANALISIS_PX, alto), Image.Resampling.BILINEAR)
    return ImageOps.autocontrast(gris)


def _tiene_contenido_suficiente(reducida: Image.Image) -> bool:
    """Hay "tinta" si el color minoritario (oscuro o claro) ocupa al menos `CONTENIDO_MINIMO` de la página."""
    histograma = reducida.histogram()
    total = sum(histograma)
    oscuros = sum(histograma[:_UMBRAL_TINTA])
    return min(oscuros, total - oscuros) / total >= CONTENIDO_MINIMO


def _puntaje(reducida: Image.Image, angulo: float) -> float:
    """Varianza del perfil de filas de la página girada `angulo` grados: más alta cuanto más horizontal el texto."""
    girada = (
        reducida.rotate(angulo, resample=Image.Resampling.BILINEAR, fillcolor=_NIVEL_BLANCO) if angulo else reducida
    )
    # Reducir a una sola columna promedia cada fila: queda el perfil de filas, sin NumPy.
    perfil = list(girada.resize((1, girada.height), Image.Resampling.BOX).tobytes())
    media = sum(perfil) / len(perfil)
    return sum((valor - media) ** 2 for valor in perfil) / len(perfil)
