"""src/domain/telemetria/ports_avisos.py — Correos internos: medidor sin comunicación (#322) y alarmas de TI (#327)."""

from abc import ABC, abstractmethod
from collections.abc import Collection, Sequence
from datetime import datetime

from src.domain.telemetria.entities import AlertaDispositivo, Dispositivo
from src.domain.telemetria.servicios.episodios_ti import CorreoTIEnviado, EpisodioTI
from src.domain.telemetria.value_objects import EstadoAvisoCorte, ResultadoEnvioCorreo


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


class RepositorioAvisosTIPort(ABC):
    @abstractmethod
    def alarmas(self, desde: datetime) -> list[AlertaDispositivo]:
        """Alarmas de TI abiertas, o cerradas después de `desde`."""

    @abstractmethod
    def enviados(self, desde: datetime) -> dict[str, list[CorreoTIEnviado]]:
        """Correos ya mandados, por equipo."""

    @abstractmethod
    def registrar_envio(self, dispositivo_id: str, tipos: Collection[str], momento: datetime) -> None:
        """Queda en la base: un reinicio no repite el correo."""


class CorreoAlarmasTIPort(ABC):
    @abstractmethod
    def enviar(self, dispositivo: Dispositivo, episodios: Sequence[EpisodioTI]) -> ResultadoEnvioCorreo:
        """Un solo correo con todas las alarmas de TI vigentes del equipo."""
