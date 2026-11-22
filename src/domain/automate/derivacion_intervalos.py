"""src/domain/automate/derivacion_intervalos.py — Intervalos de marcha a partir de los cambios de un contactor (issue #292).

Lógica pura: sin base de datos, sin reloj del sistema. La entrada son los estados de un canal (cambios de nivel
con su `t_utc`); la salida, los intervalos `[inicio, fin)` en los que la máquina estuvo en marcha.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta

REBOTE_MIN_S_POR_DEFECTO = 1.0


@dataclass(frozen=True)
class PoliticaDerivacion:
    """Parámetros de la derivación. `rebote_min_s` es el filtro de rebote del contacto (propuesta: 1,0 s).

    Un pulso activo más corto se descarta. Un hueco inactivo más corto que este valor entre dos pulsos activos
    se considera rebote y los une en un solo intervalo.
    """

    rebote_min_s: float = REBOTE_MIN_S_POR_DEFECTO

    def __post_init__(self) -> None:
        if self.rebote_min_s < 0:
            raise ValueError("rebote_min_s no puede ser negativo.")


@dataclass(frozen=True)
class IntervaloMarcha:
    """Un intervalo `[inicio_utc, fin_utc)` en marcha, con sus marcas de calidad."""

    inicio_utc: datetime
    fin_utc: datetime
    abierto_al_cierre: bool = False  # la máquina seguía en marcha al cerrar la ventana: se truncó en `hasta`
    con_hueco: bool = False  # el inicio no está observado (bajada sin subida previa): se usó el inicio de la ventana

    def __post_init__(self) -> None:
        if self.inicio_utc.tzinfo is None or self.fin_utc.tzinfo is None:
            raise ValueError("Los instantes del intervalo deben tener zona UTC.")
        if self.fin_utc <= self.inicio_utc:
            raise ValueError("fin_utc debe ser posterior a inicio_utc.")

    @property
    def duracion(self) -> timedelta:
        return self.fin_utc - self.inicio_utc


@dataclass(frozen=True)
class ResultadoDerivacion:
    intervalos: tuple[IntervaloMarcha, ...] = ()
    huecos: int = 0  # bajadas sin subida previa observada, cada una cuenta una vez
    duplicados_descartados: int = 0
    rebotes_descartados: int = 0
