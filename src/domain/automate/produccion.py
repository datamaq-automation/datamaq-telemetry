"""src/domain/automate/produccion.py — Producción derivada de un contador acumulado (#546).

SUPUESTOS que las muestras no prueban, ninguna tiene la máquina produciendo (specs/integracion-automate-plc.md):
- el total solo crece mientras el contador no se reinicie;
- lo contado sin conexión queda incluido en la primera lectura posterior al corte.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from itertools import groupby

from src.domain.automate.entities import LecturaVariableAutomate

# Una baja a menos de esta fracción del valor anterior se toma como reinicio desde cero; una baja menor, como
# un retroceso (p. ej. memoria retentiva atrasada), que no se cuenta para no sumar el total entero otra vez.
FRACCION_MAXIMA_DE_REINICIO = 0.5


@dataclass(frozen=True)
class ProduccionDerivada:
    unidades: float = 0.0
    reinicios: int = 0
    retrocesos: int = 0
    lecturas: int = 0


def calcular_produccion(lecturas: Iterable[LecturaVariableAutomate], desde: datetime) -> ProduccionDerivada:
    """Suma los incrementos del contador atribuidos a lecturas con `t_utc >= desde`.

    Las anteriores a `desde` solo fijan la base. Cada incremento se asigna a la lectura posterior, así dos
    ventanas contiguas suman lo mismo que la ventana completa.
    """
    unidades = 0.0
    reinicios = retrocesos = contadas = 0
    previo: float | None = None
    for t_utc, grupo in groupby(sorted(lecturas, key=lambda x: x.t_utc), key=lambda x: x.t_utc):
        for valor in _en_orden_de_conteo([x.valor for x in grupo], previo):
            if t_utc >= desde:
                contadas += 1
                if previo is not None:
                    if valor >= previo:
                        unidades += valor - previo
                    elif valor < previo * FRACCION_MAXIMA_DE_REINICIO:
                        reinicios += 1
                        unidades += valor
                    else:
                        retrocesos += 1
            previo = valor
    return ProduccionDerivada(unidades, reinicios, retrocesos, contadas)


def _en_orden_de_conteo(valores: list[float], previo: float | None) -> list[float]:
    """Orden de varios valores con la misma marca (resolución de 1 s): no depende del orden de llegada.

    Primero los que continúan la cuenta anterior, de menor a mayor; después los menores, que solo pueden ser
    posteriores a un reinicio ocurrido en ese mismo segundo.
    """
    ordenados = sorted(valores)
    if previo is None:
        return ordenados
    return [v for v in ordenados if v >= previo] + [v for v in ordenados if v < previo]
