"""src/domain/topologia/ports.py — Puertos abstractos del dominio de topología (DIP estricto)."""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from src.domain.topologia.entities import ActivoUnifilar, Organizacion, Planta
from src.domain.topologia.value_objects import CUIT


@runtime_checkable
class OrganizacionRepositoryPort(Protocol):
    """Puerto para la persistencia y consulta de Organizaciones."""

    def guardar(self, organizacion: Organizacion) -> None:
        """Persiste o actualiza la entidad Organización."""
        ...

    def obtener_por_id(self, organizacion_id: str) -> Organizacion | None:
        """Recupera una organización por su identificador único."""
        ...

    def obtener_por_cuit(self, cuit: CUIT) -> Organizacion | None:
        """Recupera una organización por su CUIT único."""
        ...

    def listar_todas(self) -> list[Organizacion]:
        """Devuelve todas las organizaciones registradas."""
        ...


@runtime_checkable
class PlantaRepositoryPort(Protocol):
    """Puerto para la persistencia y consulta de Plantas."""

    def guardar(self, planta: Planta) -> None:
        """Persiste o actualiza el agregado Planta con sus zonas y layouts."""
        ...

    def obtener_por_id(self, planta_id: str) -> Planta | None:
        """Recupera una planta por su identificador único."""
        ...

    def obtener_por_slug(self, slug: str) -> Planta | None:
        """Recupera una planta por su slug identificador."""
        ...

    def listar_por_organizacion(self, organizacion_id: str) -> list[Planta]:
        """Devuelve todas las plantas asociadas a una organización."""
        ...


@runtime_checkable
class ActivoUnifilarRepositoryPort(Protocol):
    """Puerto para la persistencia y consulta de Activos Unifilares."""

    def guardar(self, activo: ActivoUnifilar) -> None:
        """Persiste o actualiza un activo unifilar."""
        ...

    def obtener_por_id(self, activo_id: str) -> ActivoUnifilar | None:
        """Recupera un activo unifilar por su identificador."""
        ...

    def listar_por_planta(self, planta_id: str) -> list[ActivoUnifilar]:
        """Devuelve todos los nodos unifilares de una planta."""
        ...

    def eliminar(self, activo_id: str) -> None:
        """Elimina un activo unifilar por su identificador."""
        ...


@runtime_checkable
class UnitOfWorkPort(Protocol):
    """Puerto Unit of Work para delimitar fronteras transaccionales atómicas."""

    organizaciones: OrganizacionRepositoryPort
    plantas: PlantaRepositoryPort
    activos_unifilar: ActivoUnifilarRepositoryPort

    def __enter__(self) -> UnitOfWorkPort:
        """Inicia el contexto transaccional."""
        ...

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: object | None,
    ) -> None:
        """Cierra el contexto, ejecutando rollback automático si ocurrió una excepción no capturada."""
        ...

    def commit(self) -> None:
        """Confirma todos los cambios acumulados de forma atómica."""
        ...

    def rollback(self) -> None:
        """Revierte todos los cambios acumulados durante la transacción."""
        ...
