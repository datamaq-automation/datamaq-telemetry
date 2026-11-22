"""src/application/mappers/csv_lecturas_nilm_mapper.py — CSV de lecturas diarias para `datamaq-ml`.

Columnas fijas: `instante,potencia_kw,reactiva_kvar,energia_kwh`. El instante va en UTC
con sufijo `Z`. Un valor ausente se escribe vacío, nunca como 0: un 0 de reactiva
significaría "medí cero", y no es lo mismo que "no hubo dato".

El nombre del archivo lo fija `datamaq-ml`: `<device-id>_<AAAA-MM-DD>.csv`.
"""

from collections.abc import Iterable, Iterator
from datetime import date, timezone

from src.application.use_cases.extraer_lecturas_nilm import FilaLecturaNilm

CABECERA_CSV_NILM = "instante,potencia_kw,reactiva_kvar,energia_kwh"


def nombre_archivo_mediciones(dispositivo_id: str, fecha: date) -> str:
    """Nombre que espera `datamaq-ml` para un medidor y un día local: `<device-id>_<AAAA-MM-DD>.csv`."""
    return f"{dispositivo_id}_{fecha.isoformat()}.csv"


def _numero(valor: float | None, decimales: int) -> str:
    return "" if valor is None else f"{valor:.{decimales}f}"


def formatear_csv_lecturas_nilm(filas: Iterable[FilaLecturaNilm]) -> Iterator[str]:
    yield CABECERA_CSV_NILM + "\n"
    for fila in filas:
        instante_utc = fila.instante.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        yield (
            f"{instante_utc},{_numero(fila.potencia_kw, 3)},"
            f"{_numero(fila.reactiva_kvar, 3)},{_numero(fila.energia_kwh, 4)}\n"
        )
