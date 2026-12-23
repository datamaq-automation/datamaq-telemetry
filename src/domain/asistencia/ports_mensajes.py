"""src/domain/asistencia/ports_mensajes.py — Puerto de las conversaciones de asistencia (#325)."""

from abc import ABC, abstractmethod
from collections.abc import Collection, Sequence
from datetime import datetime

from src.domain.asistencia.entities import MensajeAsistencia, PedidoMensaje


class RepositorioConversacionesPort(ABC):
    """Salvo `marcar_leido`, no confirma la transacción: la confirma la auditoría, en la misma sesión."""

    @abstractmethod
    def de_caso(self, caso_id: str) -> str | None:
        """Id de la conversación del caso. `None` si todavía nadie escribió."""

    @abstractmethod
    def abrir_para_caso(self, caso_id: str, usuario_id: str, momento: datetime) -> str:
        """Devuelve la del caso y, si no existe, la crea a nombre de quien abrió el caso. La atiende una persona."""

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
    def casos_sin_leer(self, plantas: Collection[str], usuario_id: str, desde: datetime) -> int: ...
