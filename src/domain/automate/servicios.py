"""src/domain/automate/servicios.py — Lectura del formato del Automate 24V-4M (issue #289).

Funciones puras: sin base de datos, sin reloj del sistema.
"""

from dataclasses import dataclass
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

# Epoch en segundos por debajo de este valor es un número de prueba o basura, no una marca de tiempo real.
_EPOCH_MINIMO_S = 1e9
# Por encima de este valor el equipo mandó milisegundos.
_EPOCH_MILISEGUNDOS = 1e11


@dataclass(frozen=True)
class MarcaDeTiempo:
    """Instante en UTC y si es confiable.

    `confiable=False` cuando el equipo mandó hora sin zona: el instante se interpretó en `AUTOMATE_TZ`,
    y si el equipo está configurado en otra zona, la hora queda corrida sin que el sistema lo note.
    """

    instante: datetime
    confiable: bool


def interpretar_marca_de_tiempo(valor: object, zona: str) -> MarcaDeTiempo | None:
    """Lee la marca `t` del equipo. Devuelve None si no se puede leer.

    - Epoch numérico en segundos o en milisegundos: confiable (el epoch no tiene zona).
    - ISO 8601 con `Z` u offset: confiable.
    - ISO 8601 sin zona (p. ej. `2026-09-11 11:00:00`, como en la documentación del protocolo): se
      interpreta como hora local en `zona` (`AUTOMATE_TZ`) y se marca como no confiable.
    """
    if valor is None or isinstance(valor, bool):
        return None
    if isinstance(valor, (int, float)):
        segundos = float(valor) / 1000.0 if valor > _EPOCH_MILISEGUNDOS else float(valor)
        if segundos < _EPOCH_MINIMO_S:
            return None
        return MarcaDeTiempo(datetime.fromtimestamp(segundos, tz=timezone.utc), confiable=True)
    if isinstance(valor, str):
        try:
            instante = datetime.fromisoformat(valor.strip().replace("Z", "+00:00"))
        except ValueError:
            return None
        if instante.tzinfo is None:
            instante = instante.replace(tzinfo=ZoneInfo(zona))
            return MarcaDeTiempo(instante.astimezone(timezone.utc), confiable=False)
        return MarcaDeTiempo(instante.astimezone(timezone.utc), confiable=True)
    return None


def parsear_marca_de_tiempo(valor: object) -> datetime | None:
    """Compatibilidad: solo el instante en UTC, con `AUTOMATE_TZ` = UTC para lo que no trae zona."""
    marca = interpretar_marca_de_tiempo(valor, "UTC")
    return marca.instante if marca else None


def a_nivel(valor: object) -> bool | None:
    """Nivel crudo de una entrada digital: 1 o 0 (también True/False). Cualquier otra cosa es None.

    Es el nivel tal como llega, no el estado lógico: el estado depende del cableado del contacto NA
    (ver `nivel_activo` por canal).
    """
    if isinstance(valor, bool):
        return valor
    if isinstance(valor, (int, float)) and valor in (0, 1):
        return bool(valor)
    return None
