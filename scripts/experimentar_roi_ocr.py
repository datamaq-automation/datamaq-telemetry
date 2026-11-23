#!/usr/bin/env python3
"""experimentar_roi_ocr.py — compara el OCR de página completa con el OCR por regiones (ROI) con el Tesseract real.

EXPERIMENTAL: no forma parte del flujo productivo ni de la suite de tests. Con páginas SINTÉTICAS y degradaciones
reproducibles (semillas fijas) mide si leer cada campo por separado (`leer_region`) acierta más que tomar lo que
el OCR de la página completa leyó en esa misma zona. Los números dependen de la página sintética, de la versión de
Tesseract y de la máquina: NO son evidencia de rendimiento sobre facturas reales, y la muestra es chica: se
informan conteos y discordancias, no pruebas estadísticas.

Cómo se compara, por cada página y cada campo (total, fecha y número de cliente):
1. Se degrada la página y se la preprocesa como en producción (`preprocesar_pagina`). Se hace OCR de la página
   completa (la "primera pasada") y con esas palabras el localizador ubica la región de cada campo. Si no encuentra
   la etiqueta, el campo cuenta como fallido para TODOS los métodos (el ROI no recupera lo que la primera pasada
   no vio) y queda como "no localizado".
2. "pagina completa": el texto de las palabras de la primera pasada cuyo centro cae dentro de la región. No cuesta
   nada extra. OJO: aceptar una palabra por su centro tolera una región que la corta; el ROI, en cambio, solo ve lo
   que hay dentro de la región. Por eso cada campo se clasifica por GEOMETRÍA: "completo" si la caja del valor
   dibujado queda entera dentro de la región y "cortado" si no. Ambas categorías se informan por separado.
3. "ROI ...": `leer_region` sobre la misma región, recortada de la página degradada (sin preprocesar la página
   entera; el recorte se preprocesa solo), con tres configuraciones: modo de una línea (la de por defecto), modo de
   bloque y modo de una línea con lista blanca numérica. La lista blanca coincide exactamente con el alfabeto de los
   valores sintéticos (todos numéricos): es una cota optimista, no un resultado realista.

Se compara con el valor dibujado. Acierto = igualdad exacta ignorando los espacios. Además: similitud (0 a 1, de
`difflib`; no es una tasa de error de caracteres) y confianza media de Tesseract, ambas solo sobre campos localizados.

Tiempos, por PÁGINA. El OCR tradicional es la primera pasada. El flujo ROI = primera pasada + localización + una
lectura por cada campo localizado: la primera pasada es imprescindible para localizar, así que el ROI es un costo
ADICIONAL, no un reemplazo. Los campos no localizados no ejecutan ROI y no suman tiempo. Tesseract se verifica una
vez por página (en la primera pasada); las lecturas de ROI no lo repiten.

Cada página usa valores y ruido distintos (semilla derivada de la semilla base, la degradación y el número de
página). Las imágenes de ejemplo y los CSV se guardan en `--salida`, que DEBE estar fuera del repositorio. El script
solo usa datos sintéticos.

Uso (desde la raíz del repo):
    PYTHONPATH=. .venv/bin/python scripts/experimentar_roi_ocr.py --salida ~/ws/experimentos-roi
"""

import argparse
import csv
import difflib
import math
import random
import shutil
import statistics
import sys
import time
from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from src.infrastructure.ocr.extractor_texto_ocr import reconocer_palabras
from src.infrastructure.ocr.lector_regiones import MODO_BLOQUE, ConfiguracionLectura, leer_region
from src.infrastructure.ocr.localizador_regiones import (
    Caja,
    ConfiguracionCampo,
    Direccion,
    RegionCampo,
    localizar_regiones,
)
from src.infrastructure.ocr.palabras_ocr import PalabraOcr
from src.infrastructure.ocr.preprocesador_imagen import preprocesar_pagina

RAIZ_DEL_REPO = Path(__file__).resolve().parents[1]
ANCHO, ALTO = 1240, 1754  # A4 a 150 DPI
TAMANO_LETRA = 28
TAMANO_LETRA_PEQUENA = 16
RENGLONES_RELLENO = 10
GIRO_GRADOS = 3
PAGINAS_POR_DEFECTO = 12
SEMILLA_POR_DEFECTO = 197

CAMPOS = (
    ConfiguracionCampo("total", ("total a pagar",), Direccion.DERECHA, largo_en_alturas=12),
    ConfiguracionCampo("fecha", ("fecha de emision",), Direccion.DEBAJO, largo_en_alturas=3, margen_en_alturas=1),
    ConfiguracionCampo("cliente", ("numero de cliente",), Direccion.DERECHA, largo_en_alturas=8),
)
PAGINA_COMPLETA = "pagina completa"
METODOS_ROI: dict[str, ConfiguracionLectura] = {
    "ROI psm7 (defecto)": ConfiguracionLectura(),
    "ROI psm6": ConfiguracionLectura(modo_segmentacion=MODO_BLOQUE),
    "ROI psm7 + lista blanca": ConfiguracionLectura(caracteres_permitidos="0123456789.,/"),
}
METODO_PRINCIPAL = "ROI psm7 (defecto)"
COMPLETO, CORTADO, NO_LOCALIZADO = "completo", "cortado", "no localizado"


@dataclass(frozen=True)
class Fila:
    """Una medición: un campo de una página leído con un método. `segundos` solo existe para el ROI."""

    degradacion: str
    pagina: int
    campo: str
    geometria: str
    metodo: str
    esperado: str
    leido: str
    acierto: bool
    similitud: float | None
    confianza: float | None
    segundos: float | None

    @property
    def localizado(self) -> bool:
        return self.geometria != NO_LOCALIZADO


@dataclass(frozen=True)
class TiempoPagina:
    """Lo que cuesta una página en el flujo de un método ROI, en segundos."""

    degradacion: str
    pagina: int
    metodo: str
    localizados: int
    primera_pasada: float  # OCR de la página completa: lo que cuesta el OCR tradicional
    localizacion: float
    roi: float  # suma de las lecturas de los campos localizados


@dataclass(frozen=True)
class Contexto:
    degradacion: str
    pagina: int
    campo: str
    geometria: str
    esperado: str


# --- páginas y degradaciones ------------------------------------------------------------------------------------


def _valores(rng: random.Random) -> dict[str, str]:
    """Valores variados: totales de 6 a 12 caracteres, fechas con ceros a la izquierda y clientes de 6 a 9 dígitos."""
    if rng.random() < 0.5:
        enteros = f"{rng.randint(1, 9)}.{rng.randint(0, 999):03d}.{rng.randint(0, 999):03d}"
    else:
        enteros = f"{rng.randint(1, 999)}.{rng.randint(0, 999):03d}"
    digitos = rng.randint(6, 9)
    return {
        "total": f"{enteros},{rng.randint(0, 99):02d}",
        "fecha": f"{rng.randint(1, 28):02d}/{rng.randint(1, 12):02d}/{rng.randint(2025, 2027)}",
        "cliente": str(rng.randint(10 ** (digitos - 1), 10**digitos - 1)),
    }


def _pagina(valores: dict[str, str], tamano: int) -> tuple[Image.Image, dict[str, Caja]]:
    """Dibuja la página y devuelve también la caja de tinta de cada valor dibujado (la verdad de referencia)."""
    fuente = ImageFont.load_default(size=tamano)
    pagina = Image.new("L", (ANCHO, ALTO), 255)
    lapiz = ImageDraw.Draw(pagina)
    cajas: dict[str, Caja] = {}

    def texto(origen: tuple[int, int], contenido: str, campo: str | None = None) -> None:
        lapiz.text(origen, contenido, fill=0, font=fuente)
        if campo is not None:
            cajas[campo] = Caja(*lapiz.textbbox(origen, contenido, font=fuente))

    etiqueta_cliente = "Numero de cliente  "
    texto((100, 120), "EMPRESA DISTRIBUIDORA SINTETICA")
    texto((100, 220), etiqueta_cliente)
    texto((100 + round(fuente.getlength(etiqueta_cliente)), 220), valores["cliente"], "cliente")
    texto((700, 300), "Fecha de emision")
    texto((700, 300 + round(tamano * 60 / TAMANO_LETRA)), valores["fecha"], "fecha")
    for numero in range(RENGLONES_RELLENO):
        texto((100, 500 + 90 * numero), "Cargo variable por energia consumida en el periodo 123 456")
    etiqueta_total = "TOTAL A PAGAR  "
    texto((100, 1500), etiqueta_total)
    texto((100 + round(fuente.getlength(etiqueta_total)), 1500), valores["total"], "total")
    return pagina, cajas


def _ruido(pagina: Image.Image, rng: random.Random) -> Image.Image:
    capa = Image.frombytes("L", pagina.size, rng.randbytes(pagina.width * pagina.height))
    return Image.blend(pagina, capa, 0.3)


def _baja_resolucion(pagina: Image.Image, _rng: random.Random) -> Image.Image:
    mitad = pagina.resize((pagina.width // 2, pagina.height // 2), Image.Resampling.LANCZOS)
    return mitad.resize(pagina.size, Image.Resampling.BILINEAR)


def _caja_girada(caja: Caja, tamano: tuple[int, int], grados: float) -> Caja:
    """Caja que contiene a `caja` después de `Image.rotate(grados)` (antihorario, alrededor del centro).

    Es la caja envolvente del rectángulo girado, así que es algo mayor que la tinta real: un valor puede figurar
    como "cortado" por ese margen, pero nunca como "completo" sin estarlo.
    """
    cx, cy = tamano[0] / 2, tamano[1] / 2
    coseno, seno = math.cos(math.radians(grados)), math.sin(math.radians(grados))
    esquinas = [
        (cx + (x - cx) * coseno + (y - cy) * seno, cy - (x - cx) * seno + (y - cy) * coseno)
        for x in (caja.izquierda, caja.derecha)
        for y in (caja.arriba, caja.abajo)
    ]
    xs, ys = zip(*esquinas, strict=True)
    return Caja(math.floor(min(xs)), math.floor(min(ys)), math.ceil(max(xs)), math.ceil(max(ys)))


@dataclass(frozen=True)
class Degradacion:
    tamano_letra: int
    aplicar: Callable[[Image.Image, random.Random], Image.Image]
    giro_grados: float = 0.0  # si la degradación gira la página, hay que girar también las cajas de referencia


# Todas conservan el tamaño de la página para que las cajas sigan siendo válidas.
DEGRADACIONES: dict[str, Degradacion] = {
    "limpia": Degradacion(TAMANO_LETRA, lambda p, _r: p),
    "letra pequena": Degradacion(TAMANO_LETRA_PEQUENA, lambda p, _r: p),
    "baja resolucion": Degradacion(TAMANO_LETRA, _baja_resolucion),
    "ruido": Degradacion(TAMANO_LETRA, _ruido),
    "desenfoque": Degradacion(TAMANO_LETRA, lambda p, _r: p.filter(ImageFilter.GaussianBlur(2.0))),
    "bajo contraste": Degradacion(TAMANO_LETRA, lambda p, _r: p.point(lambda v: 150 + v * 60 // 255)),
    "inclinacion 3 grados": Degradacion(
        TAMANO_LETRA,
        lambda p, _r: p.rotate(GIRO_GRADOS, resample=Image.Resampling.BICUBIC, fillcolor=255),
        giro_grados=GIRO_GRADOS,
    ),
}


# --- medición ---------------------------------------------------------------------------------------------------


def _sin_espacios(texto: str) -> str:
    return "".join(texto.split())


def _fila(ctx: Contexto, metodo: str, leido: str, confianza: float | None, segundos: float | None) -> Fila:
    localizado = ctx.geometria != NO_LOCALIZADO
    normal = _sin_espacios(leido)
    similitud = None
    if localizado:
        similitud = difflib.SequenceMatcher(None, ctx.esperado, normal).ratio() if normal else 0.0
    return Fila(
        ctx.degradacion,
        ctx.pagina,
        ctx.campo,
        ctx.geometria,
        metodo,
        ctx.esperado,
        leido,
        normal == ctx.esperado,
        similitud,
        confianza,
        segundos,
    )


def _palabras_en(palabras: list[PalabraOcr], caja: Caja) -> list[PalabraOcr]:
    """Las palabras de la primera pasada cuyo centro cae dentro de `caja`, en orden de lectura."""
    return [
        p
        for p in palabras
        if caja.izquierda <= (p.izquierda + p.derecha) / 2 < caja.derecha
        and caja.arriba <= (p.arriba + p.abajo) / 2 < caja.abajo
    ]


def _media(palabras: list[PalabraOcr]) -> float | None:
    return statistics.fmean(p.confianza for p in palabras) if palabras else None


def _geometria(region: RegionCampo | None, valor: Caja) -> str:
    """Si el valor dibujado queda entero dentro de la región localizada ("completo") o no ("cortado")."""
    if region is None:
        return NO_LOCALIZADO
    r = region.region
    entero = r.izquierda <= valor.izquierda and valor.derecha <= r.derecha
    entero = entero and r.arriba <= valor.arriba and valor.abajo <= r.abajo
    return COMPLETO if entero else CORTADO


def _medir_pagina(
    nombre: str, numero: int, degradada: Image.Image, valores: dict[str, str], cajas: dict[str, Caja]
) -> tuple[list[Fila], list[TiempoPagina]]:
    """Mide todos los campos de una página con todos los métodos, y su costo en tiempo por método."""
    inicio = time.perf_counter()
    palabras = reconocer_palabras(preprocesar_pagina(degradada))  # primera pasada; verifica Tesseract una vez
    primera_pasada = time.perf_counter() - inicio
    inicio = time.perf_counter()
    resultados = localizar_regiones(palabras, CAMPOS, degradada.size)
    localizacion = time.perf_counter() - inicio

    filas: list[Fila] = []
    roi_total = dict.fromkeys(METODOS_ROI, 0.0)
    localizados = 0
    for campo in CAMPOS:
        region = resultados[campo.nombre].region
        ctx = Contexto(nombre, numero, campo.nombre, _geometria(region, cajas[campo.nombre]), valores[campo.nombre])
        if region is None:  # la primera pasada no leyó la etiqueta: ningún método puede recuperarlo, y no hay ROI
            filas += [_fila(ctx, m, "", None, None) for m in (PAGINA_COMPLETA, *METODOS_ROI)]
            continue
        localizados += 1
        en_region = _palabras_en(palabras, region.region)
        filas.append(_fila(ctx, PAGINA_COMPLETA, " ".join(p.texto for p in en_region), _media(en_region), None))
        for metodo, configuracion in METODOS_ROI.items():
            inicio = time.perf_counter()
            lectura = leer_region(degradada, region, configuracion=configuracion, verificar=False)
            segundos = time.perf_counter() - inicio
            roi_total[metodo] += segundos
            filas.append(_fila(ctx, metodo, lectura.texto, lectura.confianza, segundos))
    tiempos = [
        TiempoPagina(nombre, numero, metodo, localizados, primera_pasada, localizacion, roi)
        for metodo, roi in roi_total.items()
    ]
    return filas, tiempos


def _medir_todo(paginas: int, semilla: int, salida: Path) -> tuple[list[Fila], list[TiempoPagina]]:
    filas: list[Fila] = []
    tiempos: list[TiempoPagina] = []
    for indice, (nombre, degradacion) in enumerate(DEGRADACIONES.items()):
        for numero in range(paginas):
            rng = random.Random(semilla * 1_000_003 + indice * 10_007 + numero)  # distinta por degradación y página
            valores = _valores(rng)
            limpia, cajas = _pagina(valores, degradacion.tamano_letra)
            degradada = degradacion.aplicar(limpia, rng)
            if degradacion.giro_grados:
                cajas = {c: _caja_girada(b, degradada.size, degradacion.giro_grados) for c, b in cajas.items()}
            if numero == 0:
                degradada.save(salida / f"ejemplo_{nombre.replace(' ', '_')}.png")
            nuevas_filas, nuevos_tiempos = _medir_pagina(nombre, numero, degradada, valores, cajas)
            filas += nuevas_filas
            tiempos += nuevos_tiempos
        print(f"  medida la degradacion '{nombre}'", file=sys.stderr)
    return filas, tiempos


# --- informe ----------------------------------------------------------------------------------------------------


def _tabla(encabezados: list[str], filas: Iterable[list[str]]) -> list[str]:
    return [
        "| " + " | ".join(encabezados) + " |",
        "|" + "---|" * len(encabezados),
        *("| " + " | ".join(fila) + " |" for fila in filas),
    ]


def _media_de(valores: Iterable[float | None]) -> float | None:
    presentes = [v for v in valores if v is not None]
    return statistics.fmean(presentes) if presentes else None


def _fmt(valor: float | None, decimales: int = 2) -> str:
    return "-" if valor is None else f"{valor:.{decimales}f}"


def _agrupar(filas: Iterable[Fila], clave: Callable[[Fila], tuple[str, ...]]) -> dict[tuple[str, ...], list[Fila]]:
    grupos: dict[tuple[str, ...], list[Fila]] = defaultdict(list)
    for fila in filas:
        grupos[clave(fila)].append(fila)
    return grupos


def _tabla_precision(filas: list[Fila], titulo: str, clave: Callable[[Fila], tuple[str, ...]]) -> list[str]:
    encabezados = [titulo, "método", "campos", "localizados", "aciertos", "aciertos/localizados", "similitud", "conf."]
    cuerpo = []
    for k, grupo in _agrupar(filas, clave).items():
        loc = [f for f in grupo if f.localizado]
        aciertos = sum(f.acierto for f in grupo)
        sobre_loc = f"{aciertos / len(loc):.2f}" if loc else "-"
        cuerpo.append(
            [
                *k,
                str(len(grupo)),
                str(len(loc)),
                str(aciertos),
                sobre_loc,
                _fmt(_media_de(f.similitud for f in grupo)),
                _fmt(_media_de(f.confianza for f in grupo), 0),
            ]
        )
    return _tabla(encabezados, cuerpo)


def _discordancias(filas: list[Fila]) -> list[str]:
    """Conteo de campos localizados donde página completa y ROI no coinciden, por geometría (a favor de cada uno)."""
    indice = {(f.degradacion, f.pagina, f.campo, f.metodo): f for f in filas}
    grupos: dict[tuple[str, str, str], list[int]] = defaultdict(lambda: [0, 0, 0, 0])
    for (degradacion, pagina, campo, metodo), roi in indice.items():
        if metodo == PAGINA_COMPLETA or not roi.localizado:
            continue
        completa = indice[(degradacion, pagina, campo, PAGINA_COMPLETA)]
        # Posición en el conteo: 0 ambos ok, 1 solo el ROI mal, 2 solo la página mal, 3 ambos mal.
        celda = 2 * (not completa.acierto) + (not roi.acierto)
        for ambito in (degradacion, "TOTAL"):
            if ambito == "TOTAL" or metodo == METODO_PRINCIPAL:
                grupos[(ambito, metodo, roi.geometria)][celda] += 1
    cuerpo = [
        [ambito, metodo, geometria, str(c[0]), str(c[1]), str(c[2]), str(c[3])]
        for (ambito, metodo, geometria), c in sorted(grupos.items(), key=lambda kv: (kv[0][0] == "TOTAL", kv[0]))
    ]
    encabezados = [
        "ámbito",
        "método ROI",
        "valor en región",
        "ambos ok",
        "pág. ok / ROI mal",
        "pág. mal / ROI ok",
        "ambos mal",
    ]
    return _tabla(encabezados, cuerpo)


def _tabla_tiempos(tiempos: list[TiempoPagina]) -> list[str]:
    """Tiempos por página: OCR tradicional (primera pasada) contra el flujo ROI completo."""
    encabezados = [
        "ámbito",
        "método ROI",
        "páginas",
        "OCR página (s/pág)",
        "localización+ROI (s/pág)",
        "flujo ROI (s/pág)",
        "flujo ÷ página",
        "ROI ejecutados",
        "s por ROI",
    ]
    grupos: dict[tuple[str, str], list[TiempoPagina]] = defaultdict(list)
    for t in tiempos:
        grupos[(t.degradacion, t.metodo)].append(t)
        grupos[("TOTAL", t.metodo)].append(t)
    cuerpo = []
    for (ambito, metodo), grupo in sorted(grupos.items(), key=lambda kv: (kv[0][0] == "TOTAL", kv[0])):
        primera = statistics.fmean(t.primera_pasada for t in grupo)
        extra = statistics.fmean(t.localizacion + t.roi for t in grupo)
        ejecutados = sum(t.localizados for t in grupo)
        por_roi = sum(t.roi for t in grupo) / ejecutados if ejecutados else None
        cuerpo.append(
            [
                ambito,
                metodo,
                str(len(grupo)),
                f"{primera:.2f}",
                f"{extra:.2f}",
                f"{primera + extra:.2f}",
                f"{(primera + extra) / primera:.2f}",
                str(ejecutados),
                _fmt(por_roi),
            ]
        )
    return _tabla(encabezados, cuerpo)


def _informe(filas: list[Fila], tiempos: list[TiempoPagina]) -> str:
    secciones = [
        ("Precisión por degradación", _tabla_precision(filas, "degradación", lambda f: (f.degradacion, f.metodo))),
        ("Precisión por campo", _tabla_precision(filas, "campo", lambda f: (f.campo, f.metodo))),
        (
            "Precisión por geometría (el valor dibujado queda entero dentro de la región, o cortado)",
            _tabla_precision(filas, "valor en región", lambda f: (f.geometria, f.metodo)),
        ),
        ("Precisión total", _tabla_precision(filas, "conjunto", lambda f: ("TODAS", f.metodo))),
        ("Discordancias página completa vs ROI (campos localizados)", _discordancias(filas)),
        ("Tiempos por página: OCR tradicional vs flujo ROI completo", _tabla_tiempos(tiempos)),
    ]
    return "\n\n".join(f"### {titulo}\n" + "\n".join(lineas) for titulo, lineas in secciones)


def _guardar_csv(registros: list[Fila] | list[TiempoPagina], destino: Path) -> None:
    with destino.open("w", newline="", encoding="utf-8") as archivo:
        escritor = csv.DictWriter(archivo, fieldnames=list(asdict(registros[0])))
        escritor.writeheader()
        escritor.writerows(asdict(r) for r in registros)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--salida", type=Path, required=True, help="carpeta (FUERA del repo) para los CSV y ejemplos")
    parser.add_argument("--paginas", type=int, default=PAGINAS_POR_DEFECTO, help="páginas por degradación (12)")
    parser.add_argument("--semilla", type=int, default=SEMILLA_POR_DEFECTO, help="semilla base de datos y ruido (197)")
    argumentos = parser.parse_args()

    salida = argumentos.salida.expanduser().resolve()
    if salida.is_relative_to(RAIZ_DEL_REPO):
        print(f"--salida no puede estar dentro del repositorio ({RAIZ_DEL_REPO}).", file=sys.stderr)
        return 2
    if argumentos.paginas < 1:
        print("--paginas debe ser al menos 1.", file=sys.stderr)
        return 2
    if shutil.which("tesseract") is None:
        print("Tesseract no está instalado: no se puede ejecutar el experimento.", file=sys.stderr)
        return 2
    salida.mkdir(parents=True, exist_ok=True)

    filas, tiempos = _medir_todo(argumentos.paginas, argumentos.semilla, salida)
    _guardar_csv(filas, salida / "mediciones.csv")
    _guardar_csv(tiempos, salida / "tiempos_por_pagina.csv")
    campos = len(filas) // (1 + len(METODOS_ROI))
    print(f"Páginas por degradación: {argumentos.paginas} | semilla: {argumentos.semilla} | campos medidos: {campos}")
    print("Datos SINTÉTICOS y muestra chica: conteos y discordancias, no evidencia sobre facturas reales.\n")
    print(_informe(filas, tiempos))
    print(f"\nCSV y ejemplos guardados en {salida}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
