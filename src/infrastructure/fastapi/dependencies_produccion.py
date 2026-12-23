"""src/infrastructure/fastapi/dependencies_produccion.py — Inyección del resumen de producción (#547)."""

from typing import Annotated

from fastapi import Depends
from sqlalchemy.orm import Session

from src.application.use_cases.calcular_produccion_automate import CalcularProduccionAutomateUseCase
from src.application.use_cases.consultar_resumen_produccion import ConsultarResumenProduccionUseCase
from src.infrastructure.fastapi.dependencies import repo_dispositivos_resuelto, repo_organizaciones_resuelto
from src.infrastructure.settings.config import get_settings
from src.infrastructure.sqlalchemy.database import get_db_session
from src.infrastructure.sqlalchemy.mysql_repositories import MySQLMaquinasRepository
from src.infrastructure.sqlalchemy.repositories.lecturas_variable_automate_repository import (
    MySQLLecturasVariableAutomateRepository,
)


def get_calculo_produccion(db: Annotated[Session, Depends(get_db_session)]) -> CalcularProduccionAutomateUseCase:
    """El mismo cálculo para el resumen y para los reportes ISO 50001 (#324)."""
    return CalcularProduccionAutomateUseCase(
        MySQLLecturasVariableAutomateRepository(db), get_settings().variables_automate
    )


def get_resumen_produccion_use_case(
    db: Annotated[Session, Depends(get_db_session)],
) -> ConsultarResumenProduccionUseCase:
    return ConsultarResumenProduccionUseCase(
        MySQLMaquinasRepository(db),
        repo_dispositivos_resuelto(db),
        repo_organizaciones_resuelto(db),
        get_calculo_produccion(db),
    )
