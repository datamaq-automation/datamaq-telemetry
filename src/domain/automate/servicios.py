"""src/domain/automate/servicios.py — Lectura del formato del Automate 24V-4M (issue #289).

Funciones puras: sin base de datos, sin reloj del sistema.
"""

from datetime import datetime, timezone

# Epoch en segundos por debajo de este valor es un número de prueba o basura, no una marca de tiempo real.
_EPOCH_MINIMO_S = 1e9
# Por encima de este valor el equipo mandó milisegundos.
_EPOCH_MILISEGUNDOS = 1e11


def parsear_marca_de_tiempo(valor: object) -> datetime | None:
    """Devuelve la marca de tiempo del equipo en UTC con zona, o None si no se puede leer.

    El contrato nuevo (decisión del padre, issue #289) es UTC con milisegundos. Acepta:
    - ISO 8601 con `Z` u offset; si no trae zona se asume UTC.
    - Epoch en segundos o en milisegundos (numérico, sin bool).
    """
    if valor is None or isinstance(valor, bool):
        return None
    if isinstance(valor, (int, float)):
        segundos = float(valor) / 1000.0 if valor > _EPOCH_MILISEGUNDOS else float(valor)
        if segundos < _EPOCH_MINIMO_S:
            return None
        return datetime.fromtimestamp(segundos, tz=timezone.utc)
    if isinstance(valor, str):
        try:
            instante = datetime.fromisoformat(valor.strip().replace("Z", "+00:00"))
        except ValueError:
            return None
        if instante.tzinfo is None:
            instante = instante.replace(tzinfo=timezone.utc)
        return instante.astimezone(timezone.utc)
    return None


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
