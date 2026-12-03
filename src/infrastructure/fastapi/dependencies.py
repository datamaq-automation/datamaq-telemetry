"""src/infrastructure/fastapi/dependencies.py."""

from functools import lru_cache
from typing import Annotated, Any

from fastapi import Cookie, Depends, Header, HTTPException
from sqlalchemy.orm import Session

from src.adapters.gateways.dispositivos_datos_maestros_gateway import DispositivosConDatosMaestrosGateway
from src.adapters.gateways.in_memory_event_broadcaster import InMemoryEventBroadcaster
from src.adapters.gateways.in_memory_telemetria_buffer import InMemoryTelemetriaBuffer
from src.adapters.gateways.mqtt_comando_rafaga import MqttComandoRafagaGateway
from src.application.use_cases.analizar_consumo import AnalizarConsumoUseCase
from src.application.use_cases.asistente.procesar_pregunta_asistente import ProcesarPreguntaAsistenteUseCase
from src.application.use_cases.atribuir_consumo import AtribuirConsumoUseCase
from src.application.use_cases.caracterizar_carga import CaracterizarCargaUseCase
from src.application.use_cases.consultar_consumo_mqtt import ConsultarConsumoMqttUseCase
from src.application.use_cases.consultar_nodo_unifilar import ConsultarNodoUnifilarUseCase
from src.application.use_cases.consultar_telemetria import ConsultarTelemetriaUseCase
from src.application.use_cases.exportar_cargas import ExportarCargasUseCase
from src.application.use_cases.exportar_disponibilidad import ExportarDisponibilidadUseCase
from src.application.use_cases.exportar_telemetria import ExportarTelemetriaUseCase
from src.application.use_cases.gestionar_alertas import GestionarAlertasUseCase
from src.application.use_cases.gestionar_auditoria import ConsultarAuditLogsUseCase, RegistrarEventoAuditoriaUseCase
from src.application.use_cases.gestionar_cargas import GestionarCargasUseCase
from src.application.use_cases.gestionar_disponibilidad import GestionarDisponibilidadUseCase
from src.application.use_cases.gestionar_dispositivos import GestionarDispositivosUseCase
from src.application.use_cases.gestionar_maquinas import GestionarMaquinasUseCase
from src.application.use_cases.gestionar_planes import GestionarPlanesUseCase
from src.application.use_cases.gestionar_planta_estructura import GestionarPlantaEstructuraUseCase
from src.application.use_cases.ingesta.registro_campanas import registro_campanas_activas
from src.application.use_cases.ingestar_nilm_disponibilidad import IngestarNilmDisponibilidadUseCase
from src.application.use_cases.purgar_telemetria import PurgarTelemetriaExpiradaUseCase
from src.application.use_cases.recuperar_contrasena import (
    RestablecerContrasenaUseCase,
    SolicitarRecuperacionContrasenaUseCase,
)
from src.domain.auditoria.ports import RepositorioAuditoriaPort
from src.domain.auth.ports import (
    GeneradorTokenPort,
    RepositorioTokensMcpPort,
    RepositorioUsuariosPort,
    ServicioEmailPort,
)
from src.domain.auth.services import HashContrasenaService, RateLimiterService, TokenRevocationService
from src.domain.oauth.ports import OAuthRepositoryPort
from src.domain.telemetria.parametros_regulatorios import RepositorioParametrosRegulatoriosPort
from src.domain.telemetria.ports import (
    RepositorioDispositivosPort,
    RepositorioFactoryPort,
    RepositorioFacturasDistribuidoraPort,
    RepositorioOrganizacionesPort,
    RepositorioTelemetriaPort,
)
from src.infrastructure.auth.email_service import SmtpEmailService
from src.infrastructure.auth.jwt_token_service import JwtTokenService
from src.infrastructure.fastapi.acceso_oauth import integracion_oauth_vigente
from src.infrastructure.fastapi.acceso_pat import resolver_usuario_pat
from src.infrastructure.fastapi.vigencia_sesion import sesion_vigente
from src.infrastructure.paho_mqtt.mqtt_listener import MQTTListener
from src.infrastructure.settings.config import Settings, get_settings
from src.infrastructure.settings.logger import get_logger
from src.infrastructure.sqlalchemy.database import get_db_session, get_session_factory
from src.infrastructure.sqlalchemy.mysql_repositories import (
    MySQLAuditoriaRepository,
    MySQLCampanasRepository,
    MySQLCargasRepository,
    MySQLDispositivosRepository,
    MySQLEventosDisponibilidadRepository,
    MySQLIntervalosActividadRepository,
    MySQLMaquinasRepository,
    MySQLParadasProgramadasRepository,
    MySQLPlanesRepository,
    MySQLSeriePotenciaRepository,
    MySQLSuscripcionesRepository,
    MySQLTelemetriaRepository,
    MySQLUsuariosRepository,
)
from src.infrastructure.sqlalchemy.repositories.consumo_mqtt_repository import RepositorioConsumoMqttSqlAlchemy
from src.infrastructure.sqlalchemy.repositories.organizaciones_telemetria_repository import (
    MySQLOrganizacionesTelemetriaRepository,
)
from src.infrastructure.sqlalchemy.repositories.parametros_regulatorios_repository import (
    RepositorioParametrosRegulatoriosSqlAlchemy,
)
from src.infrastructure.sqlalchemy.repository_factory import SQLAlchemyRepositorioFactory
from src.infrastructure.yaml.repositories.organizaciones_repository import YamlOrganizacionesRepository

global_event_broadcaster = InMemoryEventBroadcaster()
global_telemetria_buffer = InMemoryTelemetriaBuffer()
_mqtt_listener_registrado: MQTTListener | None = None


def repo_dispositivos_resuelto(
    db: Session,
    settings: Settings | None = None,
) -> RepositorioDispositivosPort:
    """Repositorio de dispositivos con decorador YAML si TOPOLOGIA_BACKEND='yaml' (#330)."""
    base = MySQLDispositivosRepository(db)
    st = settings or get_settings()
    if st.TOPOLOGIA_BACKEND == "yaml":
        return DispositivosConDatosMaestrosGateway(
            base=base,
            organizaciones=repo_organizaciones_resuelto(db=db, settings=st),
        )
    return base


def repo_organizaciones_resuelto(
    db: Session | None = None,
    settings: Settings | None = None,
) -> RepositorioOrganizacionesPort:
    """Repositorio de organizaciones resuelto dinámicamente según TOPOLOGIA_BACKEND (#330)."""
    st = settings or get_settings()
    if st.TOPOLOGIA_BACKEND == "yaml":
        return YamlOrganizacionesRepository()
    return MySQLOrganizacionesTelemetriaRepository(db if db is not None else get_session_factory())


def get_dispositivos_repository(db: Annotated[Session, Depends(get_db_session)]) -> RepositorioDispositivosPort:
    return repo_dispositivos_resuelto(db)


def registrar_mqtt_listener(listener: MQTTListener) -> None:
    """Registra el listener MQTT activo para que /health consulte su estado."""
    global _mqtt_listener_registrado
    _mqtt_listener_registrado = listener


def get_mqtt_listener() -> MQTTListener | None:
    """Devuelve el listener MQTT registrado, o None si aún no se ha iniciado."""
    return _mqtt_listener_registrado


def get_broadcaster() -> InMemoryEventBroadcaster:
    return global_event_broadcaster


def get_telemetria_buffer() -> InMemoryTelemetriaBuffer:
    return global_telemetria_buffer


def get_settings_dep() -> Settings:
    """Dependencia FastAPI que inyecta la configuración de la aplicación."""
    return get_settings()


@lru_cache(maxsize=1)
def get_rate_limiter() -> RateLimiterService:
    st = get_settings()
    return RateLimiterService(max_intentos=st.LOGIN_MAX_INTENTOS, ventana_segundos=st.LOGIN_VENTANA_SEGUNDOS)


def get_telemetria_use_case(
    db: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings_dep)] | None = None,
) -> ConsultarTelemetriaUseCase:
    return ConsultarTelemetriaUseCase(
        MySQLTelemetriaRepository(db),
        repo_dispositivos_resuelto(db),
        repo_organizaciones_resuelto(db, settings),
        MySQLPlanesRepository(db),
        buffer_en_vivo=global_telemetria_buffer,
        repo_suscripciones=MySQLSuscripcionesRepository(db),
    )


def get_consumo_mqtt_use_case() -> ConsultarConsumoMqttUseCase:
    return ConsultarConsumoMqttUseCase(RepositorioConsumoMqttSqlAlchemy(get_session_factory()))


def get_repositorio_telemetria(db: Annotated[Session, Depends(get_db_session)]) -> RepositorioTelemetriaPort:
    return MySQLTelemetriaRepository(db)


def get_exportar_telemetria_use_case(db: Annotated[Session, Depends(get_db_session)]) -> ExportarTelemetriaUseCase:
    return ExportarTelemetriaUseCase(
        repo_telemetria=MySQLTelemetriaRepository(db), repo_dispositivos=repo_dispositivos_resuelto(db)
    )


def get_exportar_disponibilidad_use_case(
    db: Annotated[Session, Depends(get_db_session)],
) -> ExportarDisponibilidadUseCase:
    return ExportarDisponibilidadUseCase(
        repo_maquinas=MySQLMaquinasRepository(db), repo_eventos=MySQLEventosDisponibilidadRepository(db)
    )


def get_exportar_cargas_use_case(db: Annotated[Session, Depends(get_db_session)]) -> ExportarCargasUseCase:
    return ExportarCargasUseCase(
        repo_cargas=MySQLCargasRepository(db), repo_intervalos=MySQLIntervalosActividadRepository(db)
    )


def get_dispositivos_use_case(
    db: Annotated[Session, Depends(get_db_session)],
) -> GestionarDispositivosUseCase:
    return GestionarDispositivosUseCase(
        repo_dispositivos_resuelto(db),
        repo_organizaciones_resuelto(db),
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
    logger = get_logger("purga_telemetria")
    return PurgarTelemetriaExpiradaUseCase(repo_telem, logger=logger)


def get_alertas_use_case(db: Annotated[Session, Depends(get_db_session)]) -> GestionarAlertasUseCase:
    return GestionarAlertasUseCase(
        repo_telemetria=MySQLTelemetriaRepository(db),
        publicador=global_event_broadcaster,
        repo_dispositivos=repo_dispositivos_resuelto(db),
    )


def get_procesar_pregunta_asistente_use_case(
    db: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings_dep)],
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
    settings: Annotated[Settings, Depends(get_settings_dep)],
    repo_parametros: Annotated[RepositorioParametrosRegulatoriosPort, Depends(get_parametros_regulatorios_repository)],
) -> Any:
    from src.application.use_cases.consultar_analitica_planta import (
        ConsultarAnaliticaPlantaUseCase,
    )

    # Reutilizar la misma sesión de telemetría y el repositorio de organizaciones declarativo
    consultar_telemetria = get_telemetria_use_case(db, settings)
    return ConsultarAnaliticaPlantaUseCase(
        consultar_telemetria=consultar_telemetria,
        repo_organizaciones=repo_organizaciones_resuelto(db, settings),
        repo_parametros=repo_parametros,
    )


def get_maquinas_use_case(
    db: Annotated[Session, Depends(get_db_session)],
) -> GestionarMaquinasUseCase:
    return GestionarMaquinasUseCase(
        MySQLMaquinasRepository(db),
        MySQLTelemetriaRepository(db),
        repo_dispositivos_resuelto(db),
        repo_organizaciones_resuelto(db),
    )


def get_cargas_use_case(
    db: Annotated[Session, Depends(get_db_session)],
) -> GestionarCargasUseCase:
    return GestionarCargasUseCase(MySQLCargasRepository(db))


def get_caracterizacion_use_case(
    db: Annotated[Session, Depends(get_db_session)],
) -> CaracterizarCargaUseCase:
    return CaracterizarCargaUseCase(
        repo_campanas=MySQLCampanasRepository(db),
        repo_cargas=MySQLCargasRepository(db),
        repo_dispositivos=repo_dispositivos_resuelto(db),
        registro=registro_campanas_activas,
        comando_rafaga=MqttComandoRafagaGateway(get_mqtt_listener()),
    )


def get_atribucion_use_case(
    db: Annotated[Session, Depends(get_db_session)],
) -> AtribuirConsumoUseCase:
    return AtribuirConsumoUseCase(
        repo_serie=MySQLSeriePotenciaRepository(db),
        repo_cargas=MySQLCargasRepository(db),
        repo_intervalos=MySQLIntervalosActividadRepository(db),
    )


def get_analisis_consumo_use_case(
    db: Annotated[Session, Depends(get_db_session)],
) -> AnalizarConsumoUseCase:
    return AnalizarConsumoUseCase(MySQLSeriePotenciaRepository(db))


def get_disponibilidad_use_case(db: Annotated[Session, Depends(get_db_session)]) -> GestionarDisponibilidadUseCase:  # fmt: skip
    return GestionarDisponibilidadUseCase(
        MySQLMaquinasRepository(db),
        MySQLEventosDisponibilidadRepository(db),
        MySQLParadasProgramadasRepository(db),
        repo_dispositivos_resuelto(db),
        repo_organizaciones_resuelto(db),
    )


def get_ingestar_nilm_disponibilidad_use_case(
    db: Annotated[Session, Depends(get_db_session)],
) -> IngestarNilmDisponibilidadUseCase:
    return IngestarNilmDisponibilidadUseCase(MySQLMaquinasRepository(db), MySQLEventosDisponibilidadRepository(db))


def get_planta_estructura_use_case(
    db: Annotated[Session, Depends(get_db_session)],
) -> GestionarPlantaEstructuraUseCase:
    repo_org = repo_organizaciones_resuelto(db)
    return GestionarPlantaEstructuraUseCase(repo_org, MySQLMaquinasRepository(db))


def get_consultar_nodo_unifilar_use_case(
    db: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings_dep)],
) -> ConsultarNodoUnifilarUseCase:
    return ConsultarNodoUnifilarUseCase(
        repo_organizaciones_resuelto(db, settings),
        MySQLTelemetriaRepository(db),
        get_telemetria_use_case(db, settings),
    )


def get_usuarios_repository(db: Annotated[Session, Depends(get_db_session)]) -> RepositorioUsuariosPort:
    return MySQLUsuariosRepository(db)


def get_auditoria_repository(db: Annotated[Session, Depends(get_db_session)]) -> RepositorioAuditoriaPort:
    return MySQLAuditoriaRepository(db)


def get_oauth_repository(db: Annotated[Session, Depends(get_db_session)]) -> OAuthRepositoryPort:
    from src.infrastructure.sqlalchemy.repositories.oauth_repository import MySQLOAuthRepository

    return MySQLOAuthRepository(db)


def get_tokens_mcp_repository(db: Annotated[Session, Depends(get_db_session)]) -> RepositorioTokensMcpPort:
    from src.infrastructure.sqlalchemy.repositories.tokens_mcp_repository import MySQLTokensMcpRepository

    return MySQLTokensMcpRepository(db)


def get_jwt_token_service(
    settings: Annotated[Settings, Depends(get_settings)],
) -> JwtTokenService:
    return JwtTokenService(settings.API_SECRET_KEY)


def get_registrar_auditoria_use_case(
    repo_auditoria: Annotated[RepositorioAuditoriaPort, Depends(get_auditoria_repository)],
) -> RegistrarEventoAuditoriaUseCase:
    return RegistrarEventoAuditoriaUseCase(repo_auditoria=repo_auditoria)


def get_consultar_auditoria_use_case(
    repo_auditoria: Annotated[RepositorioAuditoriaPort, Depends(get_auditoria_repository)],
) -> ConsultarAuditLogsUseCase:
    return ConsultarAuditLogsUseCase(repo_auditoria=repo_auditoria)


def get_email_service(
    settings: Annotated[Settings, Depends(get_settings_dep)],
) -> ServicioEmailPort:
    # Sin caché: el servicio es liviano y no tiene estado. Así los cambios de configuración
    # (y las contraseñas) no quedan congelados en una clave de caché.
    return SmtpEmailService(
        host=settings.SMTP_HOST,
        port=settings.SMTP_PORT,
        user=settings.SMTP_USER,
        password=settings.SMTP_PASSWORD,
        use_tls=settings.SMTP_TLS,
        from_email=settings.SMTP_FROM,
        app_env=settings.APP_ENV,
    )


def get_token_service(
    settings: Annotated[Settings, Depends(get_settings_dep)],
) -> GeneradorTokenPort:
    return JwtTokenService(settings.API_SECRET_KEY)


@lru_cache(maxsize=1)
def get_token_revocation_service() -> TokenRevocationService:
    return TokenRevocationService()


def get_solicitar_recuperacion_use_case(
    usuarios_repo: Annotated[RepositorioUsuariosPort, Depends(get_usuarios_repository)],
    token_service: Annotated[GeneradorTokenPort, Depends(get_token_service)],
    email_service: Annotated[ServicioEmailPort, Depends(get_email_service)],
    settings: Annotated[Settings, Depends(get_settings_dep)],
) -> SolicitarRecuperacionContrasenaUseCase:
    return SolicitarRecuperacionContrasenaUseCase(
        repositorio_usuarios=usuarios_repo,
        generador_token=token_service,
        servicio_email=email_service,
        frontend_url=settings.FRONTEND_URL,
        minutos_expiracion=settings.RECUPERACION_TOKEN_EXPIRA_MINUTOS,
        rate_limiter=get_rate_limiter(),
    )


def get_restablecer_contrasena_use_case(
    usuarios_repo: Annotated[RepositorioUsuariosPort, Depends(get_usuarios_repository)],
    token_service: Annotated[GeneradorTokenPort, Depends(get_token_service)],
) -> RestablecerContrasenaUseCase:
    return RestablecerContrasenaUseCase(
        repositorio_usuarios=usuarios_repo,
        generador_token=token_service,
        hash_service=HashContrasenaService(),
        revocation_service=get_token_revocation_service(),
    )


def extraer_token(cookie_valor: str | None, authorization: str | None) -> str | None:
    if cookie_valor:
        return cookie_valor
    if authorization and authorization.startswith("Bearer "):
        return authorization.removeprefix("Bearer ").strip()
    return None


def token_valido(cookie_valor: str | None, authorization: str | None, secreto: str, secreto_anterior: str = "") -> bool:
    token = extraer_token(cookie_valor, authorization)
    if token is None:
        return False
    adicionales = [secreto_anterior] if secreto_anterior else None
    return JwtTokenService(secreto).verificar(token, adicionales) is not None


def get_usuario_actual(
    authorization: Annotated[str | None, Header()] = None,
    datamaq_token: Annotated[str | None, Cookie()] = None,
    repo_usuarios: Annotated[RepositorioUsuariosPort | None, Depends(get_usuarios_repository)] = None,
    repo_oauth: Annotated[OAuthRepositoryPort | None, Depends(get_oauth_repository)] = None,
    repo_tokens_mcp: Annotated[RepositorioTokensMcpPort | None, Depends(get_tokens_mcp_repository)] = None,
) -> dict[str, Any]:
    settings = get_settings()
    if not settings.AUTH_REQUIRED:
        return {"sub": "anon", "rol": "superadmin"}
    token = extraer_token(datamaq_token, authorization)
    if token is None:
        raise HTTPException(status_code=401, detail="credenciales_invalidas")
    if token.startswith("dmk_live_"):
        return resolver_usuario_pat(token, repo_tokens_mcp, repo_usuarios)
    token_service = JwtTokenService(settings.API_SECRET_KEY)
    adicionales = [settings.API_SECRET_KEY_ANTERIOR] if settings.API_SECRET_KEY_ANTERIOR else None
    claims = token_service.verificar(token, adicionales)
    if claims is None:
        raise HTTPException(status_code=401, detail="credenciales_invalidas")

    # Revocación en memoria y vigencia OAuth (datamaq#127, ISO 27001 A.5.15).
    if not sesion_vigente(claims, repo_usuarios, get_token_revocation_service()) or not integracion_oauth_vigente(
        claims, repo_oauth
    ):
        raise HTTPException(status_code=401, detail="credenciales_invalidas")

    return claims


def requiere_rol_auditor_o_superadmin(claims: Annotated[dict[str, Any], Depends(get_usuario_actual)]) -> dict[str, Any]:
    if claims.get("client_id") is not None or claims.get("rol") != "superadmin":
        raise HTTPException(status_code=403, detail="forbidden")
    return claims


def requiere_rol_superadmin(claims: Annotated[dict[str, Any], Depends(get_usuario_actual)]) -> dict[str, Any]:
    if claims.get("client_id") is not None or claims.get("rol") != "superadmin":
        raise HTTPException(status_code=403, detail="forbidden")
    return claims


def requiere_rol_admin(claims: Annotated[dict[str, Any], Depends(get_usuario_actual)]) -> dict[str, Any]:
    if claims.get("client_id") is not None or claims.get("rol") != "superadmin":
        raise HTTPException(status_code=403, detail="forbidden")
    return claims


def requiere_rol_escritura(claims: Annotated[dict[str, Any], Depends(get_usuario_actual)]) -> dict[str, Any]:
    if claims.get("client_id") is not None or claims.get("rol") not in ("superadmin", "operador"):
        raise HTTPException(status_code=403, detail="forbidden")
    return claims


def get_monitorear_potencia_use_case(db: Annotated[Session, Depends(get_db_session)]) -> Any:
    from src.application.use_cases.monitorear_potencia_y_alarma import MonitorearPotenciaYAlarmaUseCase

    return MonitorearPotenciaYAlarmaUseCase(repo_organizaciones_resuelto(db), global_telemetria_buffer)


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

    return RecomendarCapacidadConvenidaUseCase(repo_facturas, repo_organizaciones_resuelto())


def get_reportar_consumo_periodo_use_case(db: Annotated[Session, Depends(get_db_session)]) -> Any:
    from src.application.use_cases.reportar_consumo_periodo import ReportarConsumoPeriodoUseCase

    return ReportarConsumoPeriodoUseCase(repo_organizaciones_resuelto(db), MySQLTelemetriaRepository(db))
