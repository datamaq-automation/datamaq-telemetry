"""src/domain/sgc/ports.py — Puertos de persistencia para SGC ISO 9001:2015 (#337)."""

from __future__ import annotations

from abc import ABC, abstractmethod

from src.domain.sgc.entities import OrdenCambioSgc, PuestaEnServicio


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
