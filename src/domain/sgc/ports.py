"""src/domain/sgc/ports.py — Puertos de persistencia para SGC ISO 9001:2015 (#337)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Sequence

from src.domain.sgc.entities import OrdenCambioSgc, PuestaEnServicio
from src.domain.sgc.plantillas_registros import TipoRegistroSgc
from src.domain.sgc.registros import EstadoRegistroSgc, RegistroSgc


class RepositorioPuestasEnServicioPort(ABC):
    """Contrato de persistencia para el agregado PuestaEnServicio."""

    @abstractmethod
    def guardar(self, puesta: PuestaEnServicio, *, sha256_acta: str | None = None) -> PuestaEnServicio:
        """Crea o actualiza una puesta en servicio."""

    @abstractmethod
    def obtener(self, puesta_id: str) -> tuple[PuestaEnServicio, str | None] | None:
        """Obtiene (PuestaEnServicio, sha256_acta) por identificador o None."""

    @abstractmethod
    def listar_por_planta(self, planta_id: str) -> list[tuple[PuestaEnServicio, str | None]]:
        """Lista las puestas en servicio asociadas a una planta."""


class RepositorioOrdenesCambioSgcPort(ABC):
    """Contrato de persistencia para órdenes de cambio SGC."""

    @abstractmethod
    def guardar(self, orden: OrdenCambioSgc) -> OrdenCambioSgc:
        """Persiste una orden de cambio."""

    @abstractmethod
    def obtener(self, orden_id: str) -> OrdenCambioSgc | None:
        """Obtiene una orden de cambio por identificador o None."""


class RepositorioRegistrosSgcPort(ABC):
    """Contrato de persistencia de registros SGC. No hay borrado: un registro cerrado se conserva.

    `agregar` y `actualizar` no confirman la transacción: la confirma el registro de auditoría, en la misma sesión,
    para que no exista una escritura sin su evento.
    """

    @abstractmethod
    def agregar(self, registro: RegistroSgc) -> None:
        """Agrega un registro nuevo a la transacción en curso."""

    @abstractmethod
    def actualizar(self, registro: RegistroSgc) -> None:
        """Vuelca el estado del registro en la transacción en curso."""

    @abstractmethod
    def obtener(self, registro_id: str, *, bloquear: bool = False) -> RegistroSgc | None:
        """Obtiene un registro. Con `bloquear`, retiene la fila hasta confirmar, para leer y escribir sin carreras."""

    @abstractmethod
    def listar(
        self,
        *,
        tipo: TipoRegistroSgc | None = None,
        estado: EstadoRegistroSgc | None = None,
        planta_id: str | None = None,
        dispositivo_id: str | None = None,
        limite: int = 50,
        offset: int = 0,
    ) -> list[RegistroSgc]:
        """Lista registros, del más nuevo al más viejo."""

    @abstractmethod
    def reemplazos_de(self, registro_ids: Sequence[str]) -> dict[str, str]:
        """Mapa id original → id del registro que lo reemplaza."""
