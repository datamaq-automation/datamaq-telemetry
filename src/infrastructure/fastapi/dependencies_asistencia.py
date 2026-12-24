"""src/infrastructure/fastapi/dependencies_asistencia.py — Cableado de la asistencia técnica (#321)."""

from collections.abc import Callable
from typing import Annotated

from fastapi import Depends
from sqlalchemy.orm import Session

from src.application.use_cases.asistencia.avisar_respuestas import AvisarRespuestasUseCase
from src.application.use_cases.asistencia.conversar import ConversarUseCase
from src.application.use_cases.asistencia.diagnosticar import DiagnosticarUseCase
from src.application.use_cases.asistencia.gestionar_casos import (
    AvisarCasoUseCase,
    CambiarEstadoCasoUseCase,
    ConsultarCasosUseCase,
    CrearCasoUseCase,
)
from src.application.use_cases.asistencia.gestionar_mensajes import ConsultarMensajesUseCase, EnviarMensajeUseCase
from src.application.use_cases.asistencia.sincronizar import SincronizarConversacionesUseCase
from src.application.use_cases.gestionar_auditoria import RegistrarEventoAuditoriaUseCase
from src.domain.asistencia.canal import CanalAtencionPort
from src.domain.asistencia.correo_cliente import PoliticaCorreoCliente
from src.domain.asistencia.services import DiagnosticadorAsistencia
from src.domain.asistencia.value_objects import MotivoAsistencia
from src.domain.telemetria.ports import LoggerPort, RepositorioDispositivosPort
from src.infrastructure.asistencia.aviso_correo import AvisoCasoPorCorreo, CorreoAlCliente
from src.infrastructure.auth.email_service import SmtpEmailService
from src.infrastructure.fastapi.asistencia_en_vivo import avisar_cambio
from src.infrastructure.fastapi.auth_dependencies import (
    get_acceso_plantas_use_case,
    get_accesos_planta_repository,
    get_usuarios_repository,
)
from src.infrastructure.fastapi.dependencies import get_dispositivos_repository
from src.infrastructure.settings.config import Settings, get_settings
from src.infrastructure.sqlalchemy.database import get_db_session, get_session_factory
from src.infrastructure.sqlalchemy.models import FacilityModel
from src.infrastructure.sqlalchemy.mysql_repositories import MySQLDispositivosRepository
from src.infrastructure.sqlalchemy.repositories.asistencia_casos_repository import MySQLCasosAsistenciaRepository
from src.infrastructure.sqlalchemy.repositories.asistencia_conversaciones_repository import (
    MySQLConversacionesAsistenciaRepository,
)
from src.infrastructure.sqlalchemy.repositories.asistencia_correo_repository import MySQLCorreoAsistenciaRepository
from src.infrastructure.sqlalchemy.repositories.asistencia_enlaces_repository import (
    MySQLEnlacesAsistenciaRepository,
)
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
    settings: Config,
) -> CrearCasoUseCase:
    conversaciones = MySQLConversacionesAsistenciaRepository(db) if settings.asistencia_responde else None
    casos = MySQLCasosAsistenciaRepository(db)
    return CrearCasoUseCase(casos, diagnosticar, dispositivos, _auditoria(db), conversaciones)


def get_consultar_casos_use_case(db: Db) -> ConsultarCasosUseCase:
    return ConsultarCasosUseCase(MySQLCasosAsistenciaRepository(db))


def get_cambiar_estado_caso_use_case(db: Db) -> CambiarEstadoCasoUseCase:
    return CambiarEstadoCasoUseCase(MySQLCasosAsistenciaRepository(db), _auditoria(db))


def get_enviar_mensaje_use_case(db: Db, settings: Config) -> EnviarMensajeUseCase:
    return EnviarMensajeUseCase(
        MySQLCasosAsistenciaRepository(db),
        MySQLConversacionesAsistenciaRepository(db),
        _auditoria(db),
        settings.asistencia_responde,
    )


def get_consultar_mensajes_use_case(db: Db, settings: Config) -> ConsultarMensajesUseCase:
    return ConsultarMensajesUseCase(MySQLConversacionesAsistenciaRepository(db), settings.asistencia_responde)


def get_conversar_use_case(
    db: Db,
    dispositivos: Dispositivos,
    diagnosticar: Annotated[DiagnosticarUseCase, Depends(get_diagnosticar_use_case)],
    crear_caso: Annotated[CrearCasoUseCase, Depends(get_crear_caso_use_case)],
    enviar_en_caso: Annotated[EnviarMensajeUseCase, Depends(get_enviar_mensaje_use_case)],
    settings: Config,
) -> ConversarUseCase:
    repo = MySQLConversacionesAsistenciaRepository(db)
    encendido = settings.asistencia_con_asistente
    return ConversarUseCase(repo, dispositivos, diagnosticar, crear_caso, enviar_en_caso, encendido)


def crear_sincronizador(
    db: Session, settings: Settings, canal: CanalAtencionPort, logger: LoggerPort
) -> SincronizarConversacionesUseCase:
    """Fuera de un pedido HTTP: lo usa el bucle de fondo."""
    dispositivos = MySQLDispositivosRepository(db)
    crear_caso = get_crear_caso_use_case(
        db, dispositivos, get_diagnosticar_use_case(db, dispositivos, settings), settings
    )

    def nombre_planta(planta_id: str) -> str:
        planta = db.get(FacilityModel, planta_id)
        return planta.name if planta else planta_id

    return SincronizarConversacionesUseCase(
        MySQLEnlacesAsistenciaRepository(db),
        MySQLConversacionesAsistenciaRepository(db),
        MySQLCasosAsistenciaRepository(db),
        canal,
        crear_caso,
        get_cambiar_estado_caso_use_case(db),
        nombre_planta,
        logger,
        lambda conversacion_id: avisar_cambio(db, conversacion_id),
    )


def crear_correo(settings: Settings) -> SmtpEmailService:
    return SmtpEmailService(
        host=settings.SMTP_HOST,
        port=settings.SMTP_PORT,
        user=settings.SMTP_USER,
        password=settings.SMTP_PASSWORD,
        use_tls=settings.SMTP_TLS,
        from_email=settings.SMTP_FROM,
        app_env=settings.APP_ENV,
    )


def crear_avisar_respuestas(db: Session, settings: Settings, logger: LoggerPort) -> AvisarRespuestasUseCase:
    """Fuera de un pedido HTTP: lo usa el bucle de fondo."""
    usuarios = get_usuarios_repository(db)
    app_url = settings.FRONTEND_URL.rstrip("/")
    return AvisarRespuestasUseCase(
        MySQLCorreoAsistenciaRepository(db),
        usuarios,
        get_acceso_plantas_use_case(get_accesos_planta_repository(db), usuarios),
        CorreoAlCliente(crear_correo(settings), app_url),
        PoliticaCorreoCliente(
            settings.ASISTENCIA_CORREO_CLIENTE.strip().lower(), settings.asistencia_internos, app_url
        ),
        logger,
    )


def get_avisar_caso(settings: Config) -> Callable[[str, str, MotivoAsistencia], None]:
    """Función que corre después de responder. Abre su propia sesión: la del pedido ya puede estar cerrada."""
    aviso = AvisoCasoPorCorreo(crear_correo(settings), settings.asistencia_internos, settings.FRONTEND_URL)

    def avisar(caso_id: str, planta_nombre: str, motivo: MotivoAsistencia) -> None:
        with get_session_factory()() as db:
            AvisarCasoUseCase(MySQLCasosAsistenciaRepository(db), aviso).ejecutar(caso_id, planta_nombre, motivo)

    return avisar
