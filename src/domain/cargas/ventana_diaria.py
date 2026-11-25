"""src/domain/cargas/ventana_diaria.py — Ventana UTC del día operativo argentino.

La telemetría se guarda en UTC, pero el día que le importa al negocio es el calendario
de Buenos Aires. Argentina no usa horario de verano desde 2009, así que el desfase es
fijo (UTC-3) y no hace falta una base de zonas horarias.

La ventana es semiabierta, `[D 03:00Z, D+1 03:00Z)`: una lectura justo a medianoche
local cae en un solo día, y dos días consecutivos no se pisan.
"""

from datetime import date, datetime, timedelta, timezone

ZONA_HORARIA_NILM = "America/Argentina/Buenos_Aires"
_DESFASE_LOCAL_HORAS = 3


def ventana_dia_argentina(fecha: date) -> tuple[datetime, datetime]:
    """Devuelve `(desde, hasta)` en UTC, con `hasta` excluido."""
    desde = datetime(fecha.year, fecha.month, fecha.day, _DESFASE_LOCAL_HORAS, tzinfo=timezone.utc)
    return desde, desde + timedelta(days=1)
