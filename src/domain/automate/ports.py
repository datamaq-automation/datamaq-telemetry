"""src/domain/automate/ports.py — Puerto de persistencia de estados de entradas del autómata (issue #289)."""

from abc import ABC, abstractmethod

from src.domain.automate.entities import EstadoEntradaAutomate


class RepositorioEstadosEntradaAutomatePort(ABC):
    @abstractmethod
    def guardar(self, estado: EstadoEntradaAutomate) -> bool:
        """Guarda el estado. Devuelve False si ya había una fila para ese (dispositivo, canal, t_utc)."""

    @abstractmethod
    def ultimo_estado(self, dispositivo_id: str, canal: int) -> EstadoEntradaAutomate | None:
        """Estado más reciente por `t_utc` del canal, o None si no hay ninguno."""
