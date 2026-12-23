"""src/infrastructure/fastapi/dependencies_asistencia.py — Cableado de la asistencia técnica (#321)."""

from typing import Annotated

from fastapi import Depends
from sqlalchemy.orm import Session

from src.application.use_cases.asistencia.diagnosticar import DiagnosticarUseCase
from src.domain.asistencia.services import DiagnosticadorAsistencia
from src.domain.telemetria.ports import RepositorioDispositivosPort
from src.infrastructure.fastapi.dependencies import get_dispositivos_repository
from src.infrastructure.settings.config import Settings, get_settings
from src.infrastructure.sqlalchemy.database import get_db_session
from src.infrastructure.sqlalchemy.repositories.telemetria_repository import MySQLTelemetriaRepository


def get_diagnosticar_use_case(
    db: Annotated[Session, Depends(get_db_session)],
    dispositivos: Annotated[RepositorioDispositivosPort, Depends(get_dispositivos_repository)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> DiagnosticarUseCase:
    # Mismo umbral que pasa un equipo a OFFLINE: el diagnóstico no puede contradecir a la app.
    diagnosticador = DiagnosticadorAsistencia(segundos_sin_datos=settings.DISPOSITIVO_OFFLINE_TIMEOUT_S)
    return DiagnosticarUseCase(dispositivos, MySQLTelemetriaRepository(db), diagnosticador)
