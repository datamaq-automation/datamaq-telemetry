"""src/domain/asistencia/canal.py — Puertos para que una persona de DataMaq conteste desde afuera (#325)."""

from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import Enum

from src.domain.asistencia.conversacion import Conversacion
from src.domain.asistencia.entities import MensajeAsistencia
from src.domain.asistencia.value_objects import AutorMensaje


class EstadoRemoto(str, Enum):
    ATIENDE_ASISTENTE = "pending"
    ABIERTA = "open"
    RESUELTA = "resolved"
    POSPUESTA = "snoozed"


@dataclass(frozen=True)
class MensajeRemoto:
    """`autor=None`: automático del canal, que el cliente no tiene que ver."""

    id: int
    autor: AutorMensaje | None
    texto: str
    creado_en: datetime
    eliminado: bool = False


@dataclass(frozen=True)
class ConversacionRemota:
    estado: EstadoRemoto
    mensajes: tuple[MensajeRemoto, ...]


@dataclass(frozen=True)
class Enlace:
    """Lo guardado de una conversación y su par en el canal. `ficha_id`: mensaje con los datos del pedido."""

    conversacion: Conversacion
    numero: int | None = None
    estado_visto: EstadoRemoto | None = None
    ficha_id: int | None = None
    fallos: int = 0


class CanalCaidoError(Exception):
    """El canal no responde o rechaza la credencial: no tiene sentido probar con otra conversación."""


class PedidoRechazadoError(Exception):
    """Falla de esta conversación. Las demás pueden seguir."""


class CanalAtencionPort(ABC):
    """`conversacion_id` es siempre el nuestro. El número lo da el canal al abrir y nunca sale de un dato del cliente."""

    @property
    @abstractmethod
    def tiene_asistente(self) -> bool: ...

    @abstractmethod
    def abrir(self, conversacion_id: str, usuario_id: str) -> int:
        """Repetirlo devuelve la misma conversación."""

    @abstractmethod
    def leer(self, conversacion_id: str, numero: int) -> ConversacionRemota:
        """Falla si ese número no es de esa conversación: por eso va antes de escribir como asistente."""

    @abstractmethod
    def escribir_como_cliente(self, conversacion_id: str, numero: int, texto: str) -> int: ...

    @abstractmethod
    def escribir_como_asistente(self, numero: int, texto: str, privada: bool = False) -> int: ...

    @abstractmethod
    def anotar_planta(self, numero: int, planta: str) -> None: ...

    @abstractmethod
    def cambiar_estado(self, numero: int, estado: EstadoRemoto) -> None: ...


class RepositorioEnlacesPort(ABC):
    """Cada escritura confirma: entre una y otra hay pedidos al canal, y no se espera con una transacción abierta."""

    @abstractmethod
    def cerrar_abandonadas(self, sin_mensajes_desde: datetime, momento: datetime) -> int: ...

    @abstractmethod
    def vencidas(self, momento: datetime, limite: int) -> list[str]: ...

    @abstractmethod
    def reclamar(self, conversacion_id: str, momento: datetime, hasta: datetime) -> bool:
        """Falso si otro proceso la tomó primero."""

    @abstractmethod
    def programar(self, conversacion_id: str, proximo: datetime, fallos: int) -> None: ...

    @abstractmethod
    def liberar(self, conversacion_id: str, reserva: datetime) -> None:
        """Terminó bien. Si durante la reserva llegó un mensaje o un pedido de relectura, queda para otra vuelta."""

    @abstractmethod
    def pedir_relectura(self, conversacion_id: str, momento: datetime) -> None:
        """Con fallos previos se respeta la espera, para no insistirle a un canal caído."""

    @abstractmethod
    def pedir_relectura_de_no_resueltas(self, momento: datetime) -> None: ...

    @abstractmethod
    def buscar_por_numero(self, numero: int) -> Enlace | None: ...

    @abstractmethod
    def obtener(self, conversacion_id: str) -> Enlace: ...

    @abstractmethod
    def anotar(
        self,
        conversacion_id: str,
        *,
        numero: int | None = None,
        estado_visto: EstadoRemoto | None = None,
        ficha_id: int | None = None,
    ) -> None:
        """Guarda solo lo que viene con valor."""

    @abstractmethod
    def pendientes(self, conversacion_id: str) -> list[MensajeAsistencia]:
        """Los que el canal todavía no recibió, del más viejo al más nuevo. No confirma: se usa con la conversación bloqueada."""

    @abstractmethod
    def marcar_entregado(self, mensaje_id: int, remoto_id: int) -> None: ...

    @abstractmethod
    def remotos_conocidos(self, conversacion_id: str) -> set[int]: ...

    @abstractmethod
    def agregar_de_persona(self, conversacion_id: str, mensajes: Sequence[MensajeRemoto]) -> None: ...

    @abstractmethod
    def quitar(self, conversacion_id: str, remoto_id: int) -> None:
        """La persona eliminó su mensaje."""
