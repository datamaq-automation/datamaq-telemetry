"""src/domain/automate/value_objects.py — Vocabulario del Automate 24V-4M (issue #289)."""

from enum import Enum


class FuenteEstadoAutomate(str, Enum):
    """Por qué subtópico llegó la lectura del canal. Solo cambia la prioridad al deduplicar, no la lógica de flancos."""

    INST = "inst"
    RT = "rt"
    DATALOGGER = "datalogger"


class OrigenTransicionConectividad(str, Enum):
    """Causa que originó el registro de la transición de conectividad."""

    LWT = "lwt"
    STATUS = "status"
    TIMEOUT = "timeout"
    HEARTBEAT = "heartbeat"
