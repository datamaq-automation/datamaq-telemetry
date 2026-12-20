"""src/infrastructure/fastapi/dependencies_sge.py — Dependencias FastAPI para SGE ISO 50001."""

from typing import Annotated

from fastapi import Depends
from sqlalchemy.orm import Session

from src.domain.sge.ports import RepositorioPlanesAccionSgePort, RepositorioRegistroCapacitacionesSgePort
from src.infrastructure.sqlalchemy.database import get_db_session
from src.infrastructure.sqlalchemy.repositories.planes_accion_sge_repository import MySQLPlanesAccionSgeRepository
from src.infrastructure.sqlalchemy.repositories.registro_capacitaciones_sge_repository import (
    MySQLRegistroCapacitacionesSgeRepository,
)


def get_planes_accion_sge_repository(
    db: Annotated[Session, Depends(get_db_session)],
) -> RepositorioPlanesAccionSgePort:
    return MySQLPlanesAccionSgeRepository(db)


def get_registro_capacitaciones_repository(
    db: Annotated[Session, Depends(get_db_session)],
) -> RepositorioRegistroCapacitacionesSgePort:
    return MySQLRegistroCapacitacionesSgeRepository(db)
