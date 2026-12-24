"""src/infrastructure/pdfplumber/coherencia_factura.py — advertencias internas de coherencia de una factura EDELAP.

Una factura EDELAP imprime varias veces la misma información (el total y los subtotales que lo componen, la lectura
del medidor y la demanda o el consumo que resulta de ella). Si el texto, sobre todo el que sale de un OCR, no cierra con
esas redundancias, algún dígito pudo leerse mal. Este módulo comprueba tres de ellas y REGISTRA una advertencia: no
rechaza la factura, no corrige ni infiere ningún valor y no cambia lo que se extrajo. Es independiente de las
validaciones técnicas del Step 6.1 (`formatos_factura`), que sí rechazan lo mal formado.

Reglas (solo EDELAP; comprobadas con facturas reales; los 3 fixtures del repo copian su formato con datos inventados):

- R1: el total a pagar es la suma de `SUBTOTAL POR SERVICIO ELECTRICO`, `SUBTOTAL IMPUESTOS` y
  `SUBTOTAL CARGOS VARIOS EXENTOS`. Tolerancia de $1, la misma del proyecto (`FacturaDesbalanceadaError` y los tests
  con facturas reales). Si falta alguna de las tres líneas o no se puede convertir, la regla no se aplica.
- R4: la demanda registrada de una fila `Potencia punta|resto|valle L1 L2 CONSTANTE DEMANDA R` es `L2 x CONSTANTE`
  redondeada al entero más cercano (por ejemplo 563 x 1,800 = 1013,4 es 1013).
- R5: el consumo de una fila `Energia activa|reactiva franja ANTERIOR ACTUAL CONSTANTE CONSUMO R` es
  `(ACTUAL - ANTERIOR) x CONSTANTE`.

R4 y R5 comparan con una tolerancia de 0,5, el redondeo a la unidad entera (el proyecto ya usa 0,5 kWh en
`verificador_facturas`). Cada fila se verifica por separado, así que las filas duplicadas por un cambio de medidor (con
consumo 0) cumplen la regla por sí solas. Solo se verifican las filas completas, con marca `R` y con números bien
formados; una fila con la lectura actual menor que la anterior (puede ser que el contador diera la vuelta) tampoco se
verifica: no hay evidencia para decidir si es un error. Lo que no se puede verificar queda sin verificar.

Los logs identifican solo la regla, el campo y cuántas filas no cierran: nunca valores leídos, importes, lecturas ni
datos de la factura (el texto puede venir del OCR y tener datos privados). Si el propio verificador fallara, se registra
únicamente el tipo de la excepción y su ubicación (archivo, función y línea), nunca su mensaje ni el traceback.
"""

import logging
import re
import traceback
from dataclasses import dataclass
from pathlib import Path

from src.domain.telemetria.exceptions import FacturaDistribuidoraIlegibleError
from src.infrastructure.pdfplumber.formatos_factura import _numero_ar, _numero_entero, _numero_kw
from src.infrastructure.pdfplumber.parser_factura_distribuidora import (
    _RE_SUBTOTAL_EXENTOS,
    _RE_SUBTOTAL_IMPUESTOS,
    _RE_SUBTOTAL_NETO,
)

logger = logging.getLogger(__name__)

TOLERANCIA_TOTAL_ARS = 1.0  # el mismo $1 de `FacturaDesbalanceadaError` y de los tests con facturas reales
TOLERANCIA_REDONDEO = 0.5  # redondeo al entero más cercano; es la de `verificador_facturas` (kWh enteros)

# Filas con todos los elementos y la marca de lectura real `R`. Capturan lecturas y constante, que los regex del
# parser descartan; por eso no se reutilizan.
_RE_FILA_POTENCIA = re.compile(r"Potencia (punta|resto|valle) \d+ (\d+) ([\d.]+) (\d+) R")
_RE_FILA_ENERGIA_LECTURAS = re.compile(
    r"^\d+ Energia (activa|reactiva) (punta|resto|valle) (\d+) (\d+) ([\d.]+) (\d+) R(?: |$)", re.IGNORECASE
)


@dataclass(frozen=True)
class Incoherencia:
    """Una redundancia de la factura que no cierra. Solo describe qué regla y qué campo, nunca los valores."""

    regla: str  # "R1", "R4" o "R5"
    campo: str  # por ejemplo "total_a_pagar", "potencia_registrada_punta" o "energia_reactiva_resto"
    filas: int = 1  # cuántas filas (o líneas) de ese campo no cierran


def _cierra(calculado: float, impreso: float, tolerancia: float) -> bool:
    return round(abs(calculado - impreso), 6) <= tolerancia


def _incoherencia_total(texto: str, total_a_pagar: float) -> list[Incoherencia]:
    """R1: el total contra la suma de los tres subtotales impresos. No se aplica si falta alguno o está mal formado."""
    lineas = [r.search(texto) for r in (_RE_SUBTOTAL_NETO, _RE_SUBTOTAL_IMPUESTOS, _RE_SUBTOTAL_EXENTOS)]
    if any(linea is None for linea in lineas):
        return []
    try:
        suma = sum(_numero_ar(linea.group(1)) for linea in lineas if linea is not None)
    except FacturaDistribuidoraIlegibleError:
        return []
    if round(abs(total_a_pagar - suma), 2) > TOLERANCIA_TOTAL_ARS:
        return [Incoherencia("R1", "total_a_pagar")]
    return []


def _incoherencias_potencia(texto: str) -> list[Incoherencia]:
    """R4: demanda impresa contra lectura actual x constante, fila por fila."""
    discrepancias: dict[str, int] = {}
    for franja, lectura, constante, demanda in _RE_FILA_POTENCIA.findall(texto):
        try:
            calculada = _numero_entero(lectura) * _numero_kw(constante)
            impresa = _numero_entero(demanda)
        except FacturaDistribuidoraIlegibleError:
            continue
        if not _cierra(calculada, impresa, TOLERANCIA_REDONDEO):
            discrepancias[franja.lower()] = discrepancias.get(franja.lower(), 0) + 1
    return [Incoherencia("R4", f"potencia_registrada_{franja}", n) for franja, n in discrepancias.items()]


def _incoherencias_energia(texto: str) -> list[Incoherencia]:
    """R5: consumo impreso contra (lectura actual - anterior) x constante, fila por fila, activa y reactiva."""
    discrepancias: dict[tuple[str, str], int] = {}
    for linea in texto.splitlines():
        fila = _RE_FILA_ENERGIA_LECTURAS.match(linea)
        if fila is None:
            continue
        tipo, franja, anterior, actual, constante, consumo = fila.groups()
        try:
            lectura_anterior, lectura_actual = _numero_entero(anterior), _numero_entero(actual)
            factor = _numero_kw(constante)
            impreso = _numero_entero(consumo)
        except FacturaDistribuidoraIlegibleError:
            continue
        if lectura_actual < lectura_anterior:  # posible vuelta del contador: no hay evidencia para decidir
            continue
        calculado = (lectura_actual - lectura_anterior) * factor
        if not _cierra(calculado, impreso, TOLERANCIA_REDONDEO):
            clave = (tipo.lower(), franja.lower())
            discrepancias[clave] = discrepancias.get(clave, 0) + 1
    return [Incoherencia("R5", f"energia_{tipo}_{franja}", n) for (tipo, franja), n in discrepancias.items()]


def detectar_incoherencias(texto: str, total_a_pagar: float) -> list[Incoherencia]:
    """Aplica R1, R4 y R5 al texto de una factura EDELAP y devuelve las redundancias que no cierran.

    `total_a_pagar` es el total ya extraído. No modifica nada ni lanza por una discrepancia; lo que no se puede
    verificar (líneas ausentes o mal formadas) no genera resultados.
    """
    return [*_incoherencia_total(texto, total_a_pagar), *_incoherencias_potencia(texto), *_incoherencias_energia(texto)]


def _ubicacion_del_fallo(error: BaseException) -> str:
    """Archivo (solo el nombre), función y línea del frame más interno donde falló `error`.

    Es información técnica de ubicación y nada más: no incluye el mensaje de la excepción (podría traer texto de la
    factura), ni el código fuente de la línea, ni el traceback completo. Nunca lanza.
    """
    try:
        marco = traceback.extract_tb(error.__traceback__)[-1]
        return f"{Path(marco.filename).name}:{marco.name}:{marco.lineno}"
    except Exception:
        return "desconocida"


def advertir_incoherencias(texto: str, total_a_pagar: float) -> None:
    """Registra una advertencia por cada redundancia que no cierra. NUNCA lanza ni cambia lo extraído.

    Un fallo interno se registra solo con el tipo de la excepción y su ubicación (archivo, función y línea): el mensaje
    podría traer texto de la factura. Ayuda a ubicar un error de programación sin exponer datos.
    """
    try:
        for incoherencia in detectar_incoherencias(texto, total_a_pagar):
            logger.warning(
                "Incoherencia en la factura: regla=%s campo=%s filas=%d",
                incoherencia.regla,
                incoherencia.campo,
                incoherencia.filas,
            )
    except Exception as e:  # una advertencia jamás debe romper la extracción
        logger.warning(
            "No se pudo verificar la coherencia de la factura: error=%s ubicacion=%s",
            type(e).__name__,
            _ubicacion_del_fallo(e),
        )
