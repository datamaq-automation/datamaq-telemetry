"""src/infrastructure/fastapi/dependencies_telemetria.py."""

from typing import Annotated, Any

from fastapi import Depends
from sqlalchemy.orm import Session

from src.application.use_cases.asistente.procesar_pregunta_asistente import ProcesarPreguntaAsistenteUseCase
from src.application.use_cases.consultar_consumo_mqtt import ConsultarConsumoMqttUseCase
from src.application.use_cases.consultar_nodo_unifilar import ConsultarNodoUnifilarUseCase
from src.application.use_cases.consultar_telemetria import ConsultarTelemetriaUseCase
from src.application.use_cases.exportar_telemetria import ExportarTelemetriaUseCase
from src.application.use_cases.gestionar_alertas import GestionarAlertasUseCase
from src.application.use_cases.gestionar_dispositivos import GestionarDispositivosUseCase
from src.application.use_cases.gestionar_planes import GestionarPlanesUseCase
from src.application.use_cases.gestionar_planta_estructura import GestionarPlantaEstructuraUseCase
from src.application.use_cases.purgar_telemetria import PurgarTelemetriaExpiradaUseCase
from src.domain.telemetria.parametros_regulatorios import RepositorioParametrosRegulatoriosPort
from src.domain.telemetria.ports import (
    RepositorioFactoryPort,
    RepositorioFacturasDistribuidoraPort,
    RepositorioTelemetriaPort,
)
from src.domain.telemetria.ports_cqrs import RepositorioPurgaTelemetriaPort
from src.infrastructure.settings.config import Settings, get_settings
from src.infrastructure.settings.logger import get_logger
from src.infrastructure.sqlalchemy.database import get_db_session, get_session_factory
from src.infrastructure.sqlalchemy.mysql_repositories import (
    MySQLMaquinasRepository,
    MySQLPlanesRepository,
    MySQLSuscripcionesRepository,
    MySQLTelemetriaRepository,
)
from src.infrastructure.sqlalchemy.repositories.consumo_mqtt_repository import RepositorioConsumoMqttSqlAlchemy
from src.infrastructure.sqlalchemy.repositories.parametros_regulatorios_repository import (
    RepositorioParametrosRegulatoriosSqlAlchemy,
)
from src.infrastructure.sqlalchemy.repository_factory import SQLAlchemyRepositorioFactory


def _deps():
    from src.infrastructure.fastapi import dependencies as deps

    return deps


def get_telemetria_use_case(
    db: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings | None, Depends(get_settings)] = None,
) -> ConsultarTelemetriaUseCase:
    deps = _deps()
    return ConsultarTelemetriaUseCase(
        MySQLTelemetriaRepository(db),
        deps.repo_dispositivos_resuelto(db),
        deps.repo_organizaciones_resuelto(db, settings),
        MySQLPlanesRepository(db),
        buffer_en_vivo=deps.global_telemetria_buffer,
        repo_suscripciones=MySQLSuscripcionesRepository(db),
    )


def get_consumo_mqtt_use_case() -> ConsultarConsumoMqttUseCase:
    return ConsultarConsumoMqttUseCase(RepositorioConsumoMqttSqlAlchemy(get_session_factory()))


def get_repositorio_telemetria(db: Annotated[Session, Depends(get_db_session)]) -> RepositorioTelemetriaPort:
    return MySQLTelemetriaRepository(db)


def get_exportar_telemetria_use_case(db: Annotated[Session, Depends(get_db_session)]) -> ExportarTelemetriaUseCase:
    return ExportarTelemetriaUseCase(
        repo_telemetria=MySQLTelemetriaRepository(db),
        repo_dispositivos=_deps().repo_dispositivos_resuelto(db),
    )


def get_dispositivos_use_case(
    db: Annotated[Session, Depends(get_db_session)],
) -> GestionarDispositivosUseCase:
    deps = _deps()
    return GestionarDispositivosUseCase(
        deps.repo_dispositivos_resuelto(db),
        deps.repo_organizaciones_resuelto(db),
        MySQLPlanesRepository(db),
        repo_suscripciones=MySQLSuscripcionesRepository(db),
    )


def get_repositorio_factory(db: Annotated[Session, Depends(get_db_session)]) -> RepositorioFactoryPort:
    return SQLAlchemyRepositorioFactory(db)


def get_planes_use_case(
    repo_factory: Annotated[RepositorioFactoryPort, Depends(get_repositorio_factory)],
) -> GestionarPlanesUseCase:
    return GestionarPlanesUseCase(repo_factory.planes())


def get_purga_use_case(
    repo_factory: Annotated[RepositorioFactoryPort, Depends(get_repositorio_factory)],
) -> PurgarTelemetriaExpiradaUseCase:
    repo_telem = repo_factory.telemetria()
    if not isinstance(repo_telem, RepositorioPurgaTelemetriaPort):
        raise TypeError("El repositorio de telemetría debe implementar RepositorioPurgaTelemetriaPort")
    logger = get_logger("purga_telemetria")
    return PurgarTelemetriaExpiradaUseCase(repo_telem, logger=logger)


def get_alertas_use_case(db: Annotated[Session, Depends(get_db_session)]) -> GestionarAlertasUseCase:
    deps = _deps()
    return GestionarAlertasUseCase(
        repo_telemetria=MySQLTelemetriaRepository(db),
        publicador=deps.global_event_broadcaster,
        repo_dispositivos=deps.repo_dispositivos_resuelto(db),
    )


def get_procesar_pregunta_asistente_use_case(
    db: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> ProcesarPreguntaAsistenteUseCase:
    from src.infrastructure.asistente.clasificador_reglas import (
        ClasificadorIntencionPorReglas,
    )
    from src.infrastructure.groq.groq_adapter import GroqRespuestaAdapter
    from src.infrastructure.sqlalchemy.repositories.asistente_repository import (
        MySQLConversacionesAsistenteRepository,
    )

    return ProcesarPreguntaAsistenteUseCase(
        clasificador=ClasificadorIntencionPorReglas(),
        generador=GroqRespuestaAdapter(),
        repo_conversaciones=MySQLConversacionesAsistenteRepository(db),
        gestor_alertas=get_alertas_use_case(db),
        gestor_dispositivos=get_dispositivos_use_case(db),
        consultar_telemetria=get_telemetria_use_case(db, settings),
    )


def get_parametros_regulatorios_repository(
    db: Annotated[Session, Depends(get_db_session)],
) -> RepositorioParametrosRegulatoriosPort:
    """Tarifas, facturas verificadas y parámetros regulatorios desde la base (datamaq#111)."""
    return RepositorioParametrosRegulatoriosSqlAlchemy(db)


def get_consultar_analitica_planta_use_case(
    db: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    repo_parametros: Annotated[RepositorioParametrosRegulatoriosPort, Depends(get_parametros_regulatorios_repository)],
) -> Any:
    from src.application.use_cases.consultar_analitica_planta import (
        ConsultarAnaliticaPlantaUseCase,
    )

    # Reutilizar la misma sesión de telemetría y el repositorio de organizaciones declarativo
    consultar_telemetria = get_telemetria_use_case(db, settings)
    return ConsultarAnaliticaPlantaUseCase(
        consultar_telemetria=consultar_telemetria,
        repo_organizaciones=_deps().repo_organizaciones_resuelto(db, settings),
        repo_parametros=repo_parametros,
    )


def get_planta_estructura_use_case(
    db: Annotated[Session, Depends(get_db_session)],
) -> GestionarPlantaEstructuraUseCase:
    repo_org = _deps().repo_organizaciones_resuelto(db)
    return GestionarPlantaEstructuraUseCase(repo_org, MySQLMaquinasRepository(db))


def get_consultar_nodo_unifilar_use_case(
    db: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> ConsultarNodoUnifilarUseCase:
    return ConsultarNodoUnifilarUseCase(
        _deps().repo_organizaciones_resuelto(db, settings),
        MySQLTelemetriaRepository(db),
        get_telemetria_use_case(db, settings),
    )


def get_monitorear_potencia_use_case(db: Annotated[Session, Depends(get_db_session)]) -> Any:
    from src.application.use_cases.monitorear_potencia_y_alarma import MonitorearPotenciaYAlarmaUseCase

    deps = _deps()
    return MonitorearPotenciaYAlarmaUseCase(deps.repo_organizaciones_resuelto(db), deps.global_telemetria_buffer)


def get_facturas_distribuidora_repository(
    db: Annotated[Session, Depends(get_db_session)],
) -> RepositorioFacturasDistribuidoraPort:
    from src.infrastructure.sqlalchemy.repositories.facturas_distribuidora_repository import (
        MySQLFacturasDistribuidoraRepository,
    )

    return MySQLFacturasDistribuidoraRepository(db)


def get_recomendar_capacidad_convenida_use_case(
    repo_facturas: Annotated[RepositorioFacturasDistribuidoraPort, Depends(get_facturas_distribuidora_repository)],
) -> Any:
    from src.application.use_cases.recomendar_capacidad_convenida import RecomendarCapacidadConvenidaUseCase

    return RecomendarCapacidadConvenidaUseCase(repo_facturas, _deps().repo_organizaciones_resuelto())


def get_reportar_consumo_periodo_use_case(db: Annotated[Session, Depends(get_db_session)]) -> Any:
    from src.application.use_cases.reportar_consumo_periodo import ReportarConsumoPeriodoUseCase

    return ReportarConsumoPeriodoUseCase(_deps().repo_organizaciones_resuelto(db), MySQLTelemetriaRepository(db))
