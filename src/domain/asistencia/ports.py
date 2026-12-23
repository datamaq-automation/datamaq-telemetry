"""src/domain/asistencia/ports.py — Puertos de la asistencia técnica (#321)."""

from abc import ABC, abstractmethod
from collections.abc import Collection
from datetime import datetime

from src.domain.asistencia.entities import CasoAsistencia
from src.domain.asistencia.value_objects import EstadoCaso, MotivoAsistencia, ResultadoAviso


class RepositorioCasosPort(ABC):
    """Las altas y los cambios de estado no confirman la transacción: la confirma la auditoría, en la misma sesión."""

    @abstractmethod
    def agregar(self, caso: CasoAsistencia) -> None:
        """Lanza `CasoDuplicadoError` si el usuario ya usó esa clave de envío, también en pedidos simultáneos."""

    @abstractmethod
    def obtener(self, caso_id: str) -> CasoAsistencia | None: ...

    @abstractmethod
    def obtener_por_clave(self, usuario_id: str, clave_envio: str) -> CasoAsistencia | None: ...

    @abstractmethod
    def listar(self, plantas: Collection[str] | None, estado: EstadoCaso | None, limite: int) -> list[CasoAsistencia]:
        """Del más nuevo al más viejo. `plantas=None` no filtra; una colección vacía no devuelve nada."""

    @abstractmethod
    def altas_desde(self, usuario_id: str, desde: datetime) -> list[datetime]:
        """Horas de las altas del usuario desde ese momento, de la más vieja a la más nueva."""

    @abstractmethod
    def cambiar_estado(self, caso_id: str, estado: EstadoCaso, momento: datetime) -> None: ...

    @abstractmethod
    def registrar_aviso(self, caso_id: str, resultado: ResultadoAviso) -> None:
        """Confirma la transacción: corre después de responder, sin auditoría."""


class AvisoCasoPort(ABC):
    @abstractmethod
    def avisar(self, caso_id: str, planta_nombre: str, motivo: MotivoAsistencia) -> ResultadoAviso:
        """Avisa a DataMaq. Solo planta, motivo y enlace: ni la descripción ni las mediciones."""
