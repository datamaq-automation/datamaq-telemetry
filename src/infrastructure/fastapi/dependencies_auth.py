"""src/infrastructure/fastapi/dependencies_auth.py."""

from functools import lru_cache
from typing import Annotated

from fastapi import Depends
from sqlalchemy.orm import Session

from src.application.use_cases.gestionar_auditoria import ConsultarAuditLogsUseCase, RegistrarEventoAuditoriaUseCase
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
from src.infrastructure.auth.email_service import SmtpEmailService
from src.infrastructure.auth.jwt_token_service import JwtTokenService
from src.infrastructure.settings.config import Settings, get_settings
from src.infrastructure.sqlalchemy.database import get_db_session
from src.infrastructure.sqlalchemy.mysql_repositories import MySQLAuditoriaRepository, MySQLUsuariosRepository


def _get_settings_dep() -> Settings:
    return get_settings()


@lru_cache(maxsize=1)
def get_rate_limiter() -> RateLimiterService:
    st = get_settings()
    return RateLimiterService(max_intentos=st.LOGIN_MAX_INTENTOS, ventana_segundos=st.LOGIN_VENTANA_SEGUNDOS)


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
    settings: Annotated[Settings, Depends(_get_settings_dep)],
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
    settings: Annotated[Settings, Depends(_get_settings_dep)],
) -> GeneradorTokenPort:
    return JwtTokenService(settings.API_SECRET_KEY)


@lru_cache(maxsize=1)
def get_token_revocation_service() -> TokenRevocationService:
    return TokenRevocationService()


def get_solicitar_recuperacion_use_case(
    usuarios_repo: Annotated[RepositorioUsuariosPort, Depends(get_usuarios_repository)],
    token_service: Annotated[GeneradorTokenPort, Depends(get_token_service)],
    email_service: Annotated[ServicioEmailPort, Depends(get_email_service)],
    settings: Annotated[Settings, Depends(_get_settings_dep)],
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
