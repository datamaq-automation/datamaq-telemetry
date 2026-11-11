"""src/infrastructure/fastapi/actuadores_dependencies.py."""

from functools import lru_cache
from typing import Annotated, Any

from fastapi import Depends
from sqlalchemy.orm import Session

from src.domain.notificaciones.ports import RepositorioActuadoresPort
from src.infrastructure.fastapi.dependencies import (
    get_db_session,
    global_telemetria_buffer,
)
from src.infrastructure.settings.config import get_settings
from src.infrastructure.sqlalchemy.mysql_repositories import MySQLTelemetriaRepository
from src.infrastructure.yaml.repositories.organizaciones_repository import (
    YamlOrganizacionesRepository,
)


@lru_cache(maxsize=1)
def get_tuya_publisher() -> Any:
    """Instancia singleton de TuyaPublisher para control de actuadores."""
    from src.infrastructure.tuya.tuya_publisher import TuyaPublisher

    return TuyaPublisher()


def get_actuadores_repository(
    db: Annotated[Session, Depends(get_db_session)],
) -> RepositorioActuadoresPort:
    """Repositorio SQLAlchemy para entidades de actuadores IoT."""
    from src.infrastructure.sqlalchemy.repositories.actuadores_repository import (
        SQLAlchemyActuadoresRepository,
    )

    return SQLAlchemyActuadoresRepository(db)


def get_monitorear_potencia_use_case(
    db: Annotated[Session, Depends(get_db_session)],
) -> Any:
    """Caso de uso de monitoreo de potencia y disparo de actuadores por alerta."""
    from src.application.use_cases.monitorear_potencia_y_alarma import (
        MonitorearPotenciaYAlarmaUseCase,
    )
    from src.infrastructure.sqlalchemy.repositories.actuadores_repository import (
        SQLAlchemyActuadoresRepository,
    )

    repo_org = YamlOrganizacionesRepository()
    buffer = global_telemetria_buffer
    publisher = get_tuya_publisher()
    repo_telemetria = MySQLTelemetriaRepository(db)
    repo_actuadores = SQLAlchemyActuadoresRepository(db)
    settings = get_settings()
    return MonitorearPotenciaYAlarmaUseCase(
        repo_organizaciones=repo_org,
        buffer_telemetria=buffer,
        publisher=publisher,
        repo_telemetria=repo_telemetria,
        repo_actuadores=repo_actuadores,
        evaluar_cualquier_minuto=settings.ALARMA_EVALUAR_CUALQUIER_MINUTO,
    )


def get_gestionar_actuadores_use_case(
    db: Annotated[Session, Depends(get_db_session)],
) -> Any:
    """Caso de uso de administración CRUD y conmutación de actuadores IoT."""
    from src.application.use_cases.gestionar_actuadores import GestionarActuadoresUseCase
    from src.infrastructure.sqlalchemy.repositories.actuadores_repository import (
        SQLAlchemyActuadoresRepository,
    )

    repo_actuadores = SQLAlchemyActuadoresRepository(db)
    repo_org = YamlOrganizacionesRepository()
    publisher = get_tuya_publisher()
    return GestionarActuadoresUseCase(
        repo_actuadores=repo_actuadores,
        repo_organizaciones=repo_org,
        publicador=publisher,
    )
