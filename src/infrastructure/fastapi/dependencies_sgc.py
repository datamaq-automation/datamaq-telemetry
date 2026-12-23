"""src/infrastructure/fastapi/dependencies_sgc.py — Dependencias FastAPI para SGC ISO 9001:2015 (#337)."""

from typing import Annotated

from fastapi import Depends
from sqlalchemy.orm import Session

from src.application.use_cases.gestionar_auditoria import RegistrarEventoAuditoriaUseCase
from src.application.use_cases.gestionar_puesta_en_servicio import GestionarPuestaEnServicioUseCase
from src.application.use_cases.gestionar_registros_sgc import GestionarRegistrosSgcUseCase
from src.infrastructure.sqlalchemy.database import get_db_session
from src.infrastructure.sqlalchemy.repositories.auditoria_cambios_ti_repository import AuditoriaCambiosTIRepository
from src.infrastructure.sqlalchemy.repositories.auditoria_repository import MySQLAuditoriaRepository
from src.infrastructure.sqlalchemy.repositories.sgc_puestas_repository import (
    MySQLOrdenesCambioSgcRepository,
    MySQLPuestasEnServicioRepository,
)
from src.infrastructure.sqlalchemy.repositories.sgc_registros_repository import MySQLRegistrosSgcRepository


def get_sgc_use_case(db: Annotated[Session, Depends(get_db_session)]) -> GestionarPuestaEnServicioUseCase:
    return GestionarPuestaEnServicioUseCase(
        MySQLPuestasEnServicioRepository(db),
        repo_auditoria_ti=AuditoriaCambiosTIRepository(db),
        repo_ordenes_cambio=MySQLOrdenesCambioSgcRepository(db),
    )


def get_registros_sgc_use_case(db: Annotated[Session, Depends(get_db_session)]) -> GestionarRegistrosSgcUseCase:
    # La auditoría comparte la sesión a propósito: es la que confirma la escritura del registro.
    return GestionarRegistrosSgcUseCase(
        MySQLRegistrosSgcRepository(db), RegistrarEventoAuditoriaUseCase(MySQLAuditoriaRepository(db))
    )
