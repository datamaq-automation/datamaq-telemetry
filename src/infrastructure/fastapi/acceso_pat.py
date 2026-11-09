"""src/infrastructure/fastapi/acceso_pat.py — Resolución de identidad para Tokens PAT de MCP."""

from typing import Any

from fastapi import HTTPException

from src.application.use_cases.tokens_mcp.validar_token_mcp import ValidarTokenMcpUseCase
from src.domain.auth.ports import RepositorioTokensMcpPort, RepositorioUsuariosPort
from src.infrastructure.settings.logger import get_logger

logger = get_logger("acceso_pat")


def resolver_usuario_pat(
    token_secreto: str,
    repo_tokens: RepositorioTokensMcpPort | None,
    repo_usuarios: RepositorioUsuariosPort | None,
) -> dict[str, Any]:
    """Resuelve el usuario y emite los claims a partir de un token PAT (dmk_live_...).

    Falla cerrada con HTTP 401 si el repositorio no está disponible, el token no existe,
    está revocado, expiró o el usuario no está activo.
    """
    if repo_tokens is None or repo_usuarios is None:
        logger.warning("acceso_pat_repositorios_no_disponibles")
        raise HTTPException(status_code=401, detail="credenciales_invalidas")

    try:
        validador = ValidarTokenMcpUseCase(repo_tokens, repo_usuarios)
        resultado = validador.ejecutar(token_secreto)
        if resultado is None:
            raise HTTPException(status_code=401, detail="credenciales_invalidas")

        token, usuario = resultado
        return {
            "sub": usuario.id,
            "usuario": usuario.usuario,
            "rol": usuario.rol,
            "org": usuario.organizacion_id,
            "scope": token.scope,
            "tipo": "pat",
            "token_id": token.id,
        }
    except HTTPException:
        raise
    except Exception as exc:
        logger.warning("acceso_pat_error_inesperado", error=str(exc))
        raise HTTPException(status_code=401, detail="credenciales_invalidas") from exc
