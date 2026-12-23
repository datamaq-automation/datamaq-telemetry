"""src/domain/telemetria/ports_avisos.py — Correos de medidor sin comunicación pendientes de envío (#322)."""

from abc import ABC, abstractmethod

from src.domain.telemetria.entities import AlertaDispositivo
from src.domain.telemetria.value_objects import EstadoAvisoCorte


class RepositorioAvisosCortePort(ABC):
    @abstractmethod
    def listar_pendientes(self, limite: int = 50) -> list[AlertaDispositivo]:
        """Alertas con un correo por mandar, de la más vieja a la más nueva.

        Un corte pendiente de una alerta cerrada a mano no se lista: si el equipo sigue sin transmitir, el monitor
        abre otra alerta y el aviso sale por esa.
        """

    @abstractmethod
    def cambiar_estado(self, alerta_id: int, desde: EstadoAvisoCorte, hasta: EstadoAvisoCorte) -> bool:
        """Cambia solo el estado del aviso, y solo si sigue en `desde`. Devuelve si lo cambió.

        No guarda la alerta entera: mientras se manda el correo, la ingesta puede haberla resuelto.
        """
