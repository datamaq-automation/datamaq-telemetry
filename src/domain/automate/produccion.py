"""src/domain/automate/produccion.py — Producción derivada de un contador acumulado (#546).

SUPUESTOS que las muestras no prueban, ninguna tiene la máquina produciendo (specs/integracion-automate-plc.md):
- el total solo crece mientras el contador no se reinicie;
- lo contado sin conexión queda incluido en la primera lectura posterior al corte.
"""

from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from itertools import groupby

from src.domain.automate.entities import LecturaVariableAutomate

# Una baja a menos de esta fracción del valor anterior se toma como reinicio desde cero; una baja menor, como
# un retroceso (p. ej. memoria retentiva atrasada), que no se cuenta ni baja la referencia: se vuelve a sumar
# recién cuando el contador supera el máximo anterior.
FRACCION_MAXIMA_DE_REINICIO = 0.5


@dataclass(frozen=True)
class PuntoContador:
    valor: float
    t_utc: datetime


@dataclass(frozen=True)
class ProduccionDerivada:
    """Resultado de una ventana.

    - `unidades`: None si ninguna lectura de la ventana tuvo otra anterior contra la que compararse (no se sabe);
      0 solo si hubo comparación y no hubo incremento.
    - `base`: lectura desde la que se cuenta: la última anterior a la ventana o, si no hay, la primera de adentro.
    - `lecturas`: las de la ventana. Incluye la base si cae adentro; no la incluye si es anterior.
    """

    unidades: float | None = None
    reinicios: int = 0
    retrocesos: int = 0
    lecturas: int = 0
    base: PuntoContador | None = None


@dataclass(frozen=True)
class PasoContador:
    """Una lectura con lo que aportó a la cuenta. `unidades` es None en la primera: no hay con qué compararla."""

    lectura: LecturaVariableAutomate
    unidades: float | None
    reinicio: bool = False
    retroceso: bool = False
    atrasada: bool = False  # por debajo del máximo, tras un retroceso: lo contado en ese tramo no se conoce


@dataclass(frozen=True)
class DetalleProduccion:
    """Producción de una ventana con su serie por día UTC, para informes que además controlan los huecos (#324)."""

    total: ProduccionDerivada
    por_dia: dict[date, float] = field(default_factory=dict)  # solo días con lectura ese día y el anterior
    atrasadas: int = 0  # lecturas de la ventana por debajo del máximo
    ultima_en: datetime | None = None  # última lectura de la ventana


def recorrer_contador(lecturas: Iterable[LecturaVariableAutomate]) -> Iterator[PasoContador]:
    """Aporte de cada lectura, en el orden de conteo."""
    referencia: float | None = None  # máximo desde el último reinicio: un retroceso no la baja (#603)
    anterior = 0.0
    for lectura in _en_secuencia(lecturas):
        valor = lectura.valor
        if referencia is None:
            yield PasoContador(lectura, None)
            referencia = valor
        elif valor >= referencia:
            yield PasoContador(lectura, valor - referencia)
            referencia = valor
        elif valor < referencia * FRACCION_MAXIMA_DE_REINICIO:
            yield PasoContador(lectura, valor, reinicio=True)
            referencia = valor
        else:
            yield PasoContador(lectura, 0.0, retroceso=valor < anterior, atrasada=True)
        anterior = valor


def calcular_produccion(lecturas: Iterable[LecturaVariableAutomate], desde: datetime) -> ProduccionDerivada:
    """Suma los incrementos del contador atribuidos a lecturas con `t_utc >= desde`.

    Las anteriores a `desde` solo fijan la base. Cada incremento se asigna a la lectura posterior, así dos
    ventanas contiguas suman lo mismo que la ventana completa.
    """
    unidades = 0.0
    reinicios = retrocesos = contadas = comparadas = 0
    base: PuntoContador | None = None
    for paso in recorrer_contador(lecturas):
        dentro = paso.lectura.t_utc >= desde
        if base is None or (not dentro and not paso.atrasada):
            base = PuntoContador(paso.lectura.valor, paso.lectura.t_utc)
        if not dentro:
            continue
        contadas += 1
        reinicios += paso.reinicio
        retrocesos += paso.retroceso
        if paso.unidades is not None:
            comparadas += 1
            unidades += paso.unidades
    return ProduccionDerivada(unidades if comparadas else None, reinicios, retrocesos, contadas, base)


def calcular_detalle(lecturas: Sequence[LecturaVariableAutomate], desde: datetime) -> DetalleProduccion:
    """El mismo total que `calcular_produccion` y su reparto por día UTC.

    Un día sin lectura ese día o el anterior no va en `por_dia`: el incremento abarca más de un día.
    """
    por_dia: dict[date, float] = {}
    atrasadas = 0
    ultima_en: datetime | None = None
    dias_con_lectura: set[date] = set()
    for paso in recorrer_contador(lecturas):
        momento = paso.lectura.t_utc
        dias_con_lectura.add(momento.date())
        if momento < desde:
            continue
        ultima_en = momento
        atrasadas += paso.atrasada
        por_dia[momento.date()] = por_dia.get(momento.date(), 0.0) + (paso.unidades or 0.0)
    completos = {dia: u for dia, u in por_dia.items() if dia - timedelta(days=1) in dias_con_lectura}
    return DetalleProduccion(calcular_produccion(lecturas, desde), completos, atrasadas, ultima_en)


def ultima_del_contador(lecturas: Iterable[LecturaVariableAutomate]) -> LecturaVariableAutomate | None:
    """Última lectura en el mismo orden con que se cuenta (importa si comparten la marca de tiempo)."""
    ultima = None
    for lectura in _en_secuencia(lecturas):
        ultima = lectura
    return ultima


def _en_secuencia(lecturas: Iterable[LecturaVariableAutomate]) -> Iterator[LecturaVariableAutomate]:
    previo: float | None = None
    for _, grupo in groupby(sorted(lecturas, key=lambda x: x.t_utc), key=lambda x: x.t_utc):
        por_valor = {x.valor: x for x in grupo}
        for valor in _en_orden_de_conteo(list(por_valor), previo):
            yield por_valor[valor]
            previo = valor


def _en_orden_de_conteo(valores: list[float], previo: float | None) -> list[float]:
    """Orden de varios valores con la misma marca (resolución de 1 s): no depende del orden de llegada.

    Primero los que continúan la cuenta anterior, de menor a mayor; después los menores, que solo pueden ser
    posteriores a un reinicio ocurrido en ese mismo segundo.
    """
    ordenados = sorted(valores)
    if previo is None:
        return ordenados
    return [v for v in ordenados if v >= previo] + [v for v in ordenados if v < previo]
