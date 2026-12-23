"""src/infrastructure/fastapi/dependencies_asistencia.py — Cableado de la asistencia técnica (#321)."""

from typing import Annotated

from fastapi import Depends
from sqlalchemy.orm import Session

from src.application.use_cases.asistencia.diagnosticar import DiagnosticarUseCase
from src.application.use_cases.asistencia.gestionar_casos import (
    CambiarEstadoCasoUseCase,
    ConsultarCasosUseCase,
    CrearCasoUseCase,
)
from src.application.use_cases.gestionar_auditoria import RegistrarEventoAuditoriaUseCase
from src.domain.asistencia.services import DiagnosticadorAsistencia
from src.domain.telemetria.ports import RepositorioDispositivosPort
from src.infrastructure.fastapi.dependencies import get_dispositivos_repository
from src.infrastructure.settings.config import Settings, get_settings
from src.infrastructure.sqlalchemy.database import get_db_session
from src.infrastructure.sqlalchemy.repositories.asistencia_casos_repository import MySQLCasosAsistenciaRepository
from src.infrastructure.sqlalchemy.repositories.auditoria_repository import MySQLAuditoriaRepository
from src.infrastructure.sqlalchemy.repositories.telemetria_repository import MySQLTelemetriaRepository

Db = Annotated[Session, Depends(get_db_session)]
Dispositivos = Annotated[RepositorioDispositivosPort, Depends(get_dispositivos_repository)]
Config = Annotated[Settings, Depends(get_settings)]


def get_diagnosticar_use_case(db: Db, dispositivos: Dispositivos, settings: Config) -> DiagnosticarUseCase:
    # Mismo umbral que pasa un equipo a OFFLINE: el diagnóstico no puede contradecir a la app.
    diagnosticador = DiagnosticadorAsistencia(segundos_sin_datos=settings.DISPOSITIVO_OFFLINE_TIMEOUT_S)
    return DiagnosticarUseCase(dispositivos, MySQLTelemetriaRepository(db), diagnosticador)


def _auditoria(db: Session) -> RegistrarEventoAuditoriaUseCase:
    # Comparte la sesión a propósito: es la que confirma la escritura del caso.
    return RegistrarEventoAuditoriaUseCase(MySQLAuditoriaRepository(db))


def get_crear_caso_use_case(
    db: Db,
    dispositivos: Dispositivos,
    diagnosticar: Annotated[DiagnosticarUseCase, Depends(get_diagnosticar_use_case)],
) -> CrearCasoUseCase:
    return CrearCasoUseCase(MySQLCasosAsistenciaRepository(db), diagnosticar, dispositivos, _auditoria(db))


def get_consultar_casos_use_case(db: Db) -> ConsultarCasosUseCase:
    return ConsultarCasosUseCase(MySQLCasosAsistenciaRepository(db))


def get_cambiar_estado_caso_use_case(db: Db) -> CambiarEstadoCasoUseCase:
    return CambiarEstadoCasoUseCase(MySQLCasosAsistenciaRepository(db), _auditoria(db))
