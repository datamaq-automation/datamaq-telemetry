"""src/domain/asistencia/ports_mensajes.py — Puerto de las conversaciones de asistencia (#325)."""

from abc import ABC, abstractmethod
from collections.abc import Collection, Sequence
from datetime import datetime

from src.domain.asistencia.conversacion import Conversacion
from src.domain.asistencia.entities import MensajeAsistencia, OpcionMensaje, PedidoMensaje
from src.domain.asistencia.guion import EstadoGuion


class RepositorioConversacionesPort(ABC):
    """Salvo `marcar_leido`, no confirma la transacción: la confirma la auditoría, en la misma sesión."""

    @abstractmethod
    def de_caso(self, caso_id: str) -> str | None:
        """Id de la conversación del caso. `None` si todavía nadie escribió."""

    @abstractmethod
    def abrir_para_caso(self, caso_id: str, usuario_id: str, momento: datetime) -> str:
        """Devuelve la del caso y, si no existe, la crea a nombre de quien abrió el caso. La atiende una persona."""

    @abstractmethod
    def obtener(self, conversacion_id: str, bloquear: bool = False) -> Conversacion | None:
        """`bloquear` serializa los turnos: dos pestañas no pueden contestar la misma pregunta a la vez."""

    @abstractmethod
    def en_curso(self, usuario_id: str) -> Conversacion | None:
        """La que el usuario no terminó y todavía no tiene caso. Hay una como máximo."""

    @abstractmethod
    def abrir(self, usuario_id: str, guion: EstadoGuion, momento: datetime) -> Conversacion:
        """Devuelve la que está en curso si otro pedido la abrió recién."""

    @abstractmethod
    def guardar(self, conversacion: Conversacion) -> None:
        """Con caso o cerrada, deja de estar en curso."""

    @abstractmethod
    def agregar_del_asistente(
        self,
        conversacion_id: str,
        texto: str,
        opciones: Sequence[OpcionMensaje],
        momento: datetime,
        pedido: tuple[str, str] | None = None,
    ) -> None:
        """`pedido` es usuario y clave de envío, cuando no hay un mensaje del cliente que guarde esa clave."""

    @abstractmethod
    def confirmar(self) -> None: ...

    @abstractmethod
    def agregar(self, pedido: PedidoMensaje, momento: datetime) -> MensajeAsistencia:
        """Guarda el mensaje como pendiente y deja la conversación en la cola de envío.

        Lanza `CasoDuplicadoError` si el usuario ya usó esa clave, también en pedidos simultáneos.
        """

    @abstractmethod
    def obtener_por_clave(self, usuario_id: str, clave_envio: str) -> MensajeAsistencia | None: ...

    @abstractmethod
    def listar(self, conversacion_id: str) -> list[MensajeAsistencia]:
        """Del más viejo al más nuevo."""

    @abstractmethod
    def envios_desde(self, usuario_id: str, desde: datetime) -> list[datetime]:
        """Horas de los mensajes del usuario desde ese momento, de la más vieja a la más nueva."""

    @abstractmethod
    def marcar_leido(self, conversacion_id: str, usuario_id: str, hasta_mensaje_id: int) -> None:
        """Nunca retrocede. Un id ajeno a la conversación se toma como el último anterior que sí es suyo. Confirma."""

    @abstractmethod
    def sin_leer(self, casos: Sequence[str], usuario_id: str, desde: datetime) -> dict[str, int]:
        """Respuestas de personas posteriores a `desde` que el usuario no leyó, por caso. Sin ellas, el caso no va."""

    @abstractmethod
    def casos_sin_leer(self, plantas: Collection[str], usuario_id: str, desde: datetime) -> int:
        """Incluye la conversación en curso del usuario si le contestó una persona antes de haber caso."""
