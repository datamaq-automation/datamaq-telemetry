"""src/infrastructure/fastapi/dependencies_sgc.py — Dependencias FastAPI para SGC ISO 9001:2015 (#337)."""

from typing import Annotated

from fastapi import Depends
from sqlalchemy.orm import Session

from src.application.use_cases.gestionar_puesta_en_servicio import GestionarPuestaEnServicioUseCase
from src.infrastructure.sqlalchemy.database import get_db_session
from src.infrastructure.sqlalchemy.repositories.auditoria_cambios_ti_repository import AuditoriaCambiosTIRepository
from src.infrastructure.sqlalchemy.repositories.sgc_puestas_repository import (
    MySQLOrdenesCambioSgcRepository,
    MySQLPuestasEnServicioRepository,
)


def get_sgc_use_case(db: Annotated[Session, Depends(get_db_session)]) -> GestionarPuestaEnServicioUseCase:
    return GestionarPuestaEnServicioUseCase(
        MySQLPuestasEnServicioRepository(db),
        repo_auditoria_ti=AuditoriaCambiosTIRepository(db),
        repo_ordenes_cambio=MySQLOrdenesCambioSgcRepository(db),
    )
