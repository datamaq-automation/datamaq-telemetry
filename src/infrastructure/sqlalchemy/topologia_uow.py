"""src/infrastructure/sqlalchemy/topologia_uow.py — Implementación SQLAlchemy del patrón Unit of Work."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from sqlalchemy.orm import Session

from src.domain.topologia.ports import (
    ActivoUnifilarRepositoryPort,
    OrganizacionRepositoryPort,
    PlantaRepositoryPort,
    UnitOfWorkPort,
)
from src.infrastructure.sqlalchemy.repositories.topologia_repositories import (
    MySQLActivoUnifilarRepository,
    MySQLOrganizacionesRepository,
    MySQLPlantasRepository,
)


class MySQLUnitOfWork(UnitOfWorkPort):
    """Unit of Work gobernando transacciones atómicas con SQLAlchemy."""

    organizaciones: OrganizacionRepositoryPort
    plantas: PlantaRepositoryPort
    activos_unifilar: ActivoUnifilarRepositoryPort

    def __init__(self, session_or_factory: Session | Callable[[], Session]) -> None:
        self._session_or_factory = session_or_factory
        self._session: Session | None = None
        self._owns_session: bool = False

        if isinstance(session_or_factory, Session):
            self._session = session_or_factory
            self.organizaciones = MySQLOrganizacionesRepository(self._session)
            self.plantas = MySQLPlantasRepository(self._session)
            self.activos_unifilar = MySQLActivoUnifilarRepository(self._session)
        else:
            self._owns_session = True

    def __enter__(self) -> MySQLUnitOfWork:
        if self._session is None:
            if not callable(self._session_or_factory):
                raise TypeError("Se esperaba una fábrica de sesiones invocable.")
            self._session = self._session_or_factory()
            self.organizaciones = MySQLOrganizacionesRepository(self._session)
            self.plantas = MySQLPlantasRepository(self._session)
            self.activos_unifilar = MySQLActivoUnifilarRepository(self._session)
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: Any,
    ) -> None:
        if self._session is not None:
            try:
                if exc_type is not None:
                    self.rollback()
            finally:
                if self._owns_session:
                    self._session.close()
                    self._session = None

    def commit(self) -> None:
        if self._session is not None:
            self._session.commit()

    def rollback(self) -> None:
        if self._session is not None:
            self._session.rollback()

    @property
    def session(self) -> Session:
        if self._session is None:
            raise RuntimeError("El Unit of Work no se encuentra dentro de un contexto activo (__enter__).")
        return self._session
