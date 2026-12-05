"""src/domain/automate/value_objects.py — Vocabulario del Automate 24V-4M (issue #289)."""

from dataclasses import dataclass
from enum import Enum

from src.domain.cargas.value_objects import CANAL_AUTOMATE_MAX, CANAL_AUTOMATE_MIN


class FuenteEstadoAutomate(str, Enum):
    """Por qué subtópico llegó la lectura del canal. `data_up` no alimenta el conteo legado por flancos (#546)."""

    INST = "inst"
    RT = "rt"
    DATALOGGER = "datalogger"
    DATA_UP = "data_up"


class OrigenTransicionConectividad(str, Enum):
    """Causa que originó el registro de la transición de conectividad."""

    LWT = "lwt"
    STATUS = "status"
    TIMEOUT = "timeout"
    HEARTBEAT = "heartbeat"


@dataclass(frozen=True)
class VariablesAutomate:
    """Qué significa cada `id` de `data/up/v1`: es el id de la variable en el diagrama del equipo, no el puerto.

    SUPUESTO (#540): 101 es el acumulado total y 105 el diario del diagrama cargado hoy. Las muestras traen esos
    dos ids, pero no prueban qué cuentan. Cambiar el diagrama puede renumerarlos, por eso se configuran.
    `digitales` mapea variable de evento digital -> canal (puerto) y está vacío hasta conocer los ids.
    """

    total: int = 101
    diario: int = 105
    digitales: tuple[tuple[int, int], ...] = ()

    def __post_init__(self) -> None:
        ids = [self.total, self.diario, *(variable for variable, _ in self.digitales)]
        if len(ids) != len(set(ids)):
            raise ValueError("Cada variable del Automate puede tener un solo significado.")
        if any(not CANAL_AUTOMATE_MIN <= canal <= CANAL_AUTOMATE_MAX for _, canal in self.digitales):
            raise ValueError(f"El canal debe estar entre {CANAL_AUTOMATE_MIN} y {CANAL_AUTOMATE_MAX}.")

    @staticmethod
    def interpretar_digitales(texto: str) -> tuple[tuple[int, int], ...]:
        """Lee `variable:canal` separados por coma, por ejemplo `7:3,8:4`."""
        pares: list[tuple[int, int]] = []
        for parte in (p.strip() for p in texto.split(",")):
            if not parte:
                continue
            variable, separador, canal = parte.partition(":")
            if not separador:
                raise ValueError(f"Se esperaba variable:canal y llegó {parte!r}.")
            pares.append((int(variable), int(canal)))
        return tuple(pares)

    def canal_de(self, variable_id: int) -> int | None:
        return dict(self.digitales).get(variable_id)

    def es_acumulado(self, variable_id: int) -> bool:
        return variable_id in (self.total, self.diario)
