"""src/application/use_cases/ingesta/casillero_persistencia.py — Downsampling de la ingesta por casillero (#599).

Se persiste una lectura por casillero de reloj.

No se exige una separación mínima entre lecturas: con la hora en :00/:01, o con un mensaje demorado, llegan lecturas a
menos de `granularidad_segundos` de la anterior y se perderían.
"""

from datetime import datetime

# Una lectura hasta 5 s antes del borde cuenta para el casillero que empieza.
MARGEN_CASILLERO_S = 5


def abre_casillero_nuevo(ultima: datetime | None, actual: datetime, granularidad_segundos: int) -> bool:
    """True si `actual` cae en un casillero posterior al de la última lectura persistida.

    Sin lectura previa o sin downsampling (`granularidad_segundos <= 0`) siempre es True. Una lectura atrasada, de un
    casillero igual o anterior, es False: no se persiste.
    """
    if ultima is None or granularidad_segundos <= 0:
        return True
    casillero = (actual.timestamp() + MARGEN_CASILLERO_S) // granularidad_segundos
    return casillero > (ultima.timestamp() + MARGEN_CASILLERO_S) // granularidad_segundos
