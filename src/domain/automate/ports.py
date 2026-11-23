"""src/domain/automate/ports.py — Puerto de persistencia de estados de entradas del autómata (issue #289)."""

from abc import ABC, abstractmethod
from collections.abc import Sequence
from datetime import datetime

from src.domain.automate.entities import EstadoEntradaAutomate, LecturaProduccionAutomate


class RepositorioEstadosEntradaAutomatePort(ABC):
    @abstractmethod
    def guardar(self, estado: EstadoEntradaAutomate) -> bool:
        """Guarda el estado. Devuelve False si ya había una fila para ese (dispositivo, canal, t_utc)."""

    @abstractmethod
    def ultimo_estado(self, dispositivo_id: str, canal: int) -> EstadoEntradaAutomate | None:
        """Estado más reciente por `t_utc` del canal, o None si no hay ninguno."""

    @abstractmethod
    def estado_previo(self, dispositivo_id: str, canal: int, antes_de: datetime) -> EstadoEntradaAutomate | None:
        """Estado más reciente anterior a `antes_de` para ese (dispositivo, canal), o None si no existe."""

    @abstractmethod
    def listar_por_ventana(
        self, dispositivo_id: str, canal: int, desde: datetime, hasta: datetime
    ) -> Sequence[EstadoEntradaAutomate]:
        """Lista los estados ordenados cronológicamente en el intervalo cerrado `[desde, hasta]`."""


class RepositorioProduccionAutomatePort(ABC):
    @abstractmethod
    def guardar(self, lectura: LecturaProduccionAutomate) -> bool:
        """Guarda el conteo. Devuelve False si ya había una fila para ese (dispositivo, canal, t_utc)."""

    @abstractmethod
    def ultimo_acumulado(self, dispositivo_id: str, canal: int) -> int | None:
        """Acumulado más reciente del canal (por `t_utc`), o None si no hay conteos."""
