"""src/infrastructure/fastapi/routes/tokens_mcp_router.py — Endpoints para Tokens PAT de MCP."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, status

from src.application.dtos.tokens_mcp_dtos import (
    CrearTokenMcpRequestDTO,
    CrearTokenMcpResponseDTO,
    RevocarTokenMcpResponseDTO,
    TokenMcpItemDTO,
)
from src.application.use_cases.tokens_mcp.crear_token_mcp import CrearTokenMcpUseCase
from src.application.use_cases.tokens_mcp.listar_tokens_mcp import ListarTokensMcpUseCase
from src.application.use_cases.tokens_mcp.revocar_token_mcp import RevocarTokenMcpUseCase
from src.domain.auth.exceptions import TokenMcpAccesoDenegadoError, TokenMcpNoEncontradoError
from src.domain.auth.ports import RepositorioTokensMcpPort
from src.infrastructure.fastapi.dependencies import get_tokens_mcp_repository, get_usuario_actual

router = APIRouter(prefix="/api/v1/auth/tokens-mcp", tags=["tokens-mcp"])


@router.get("", response_model=list[TokenMcpItemDTO], status_code=status.HTTP_200_OK)
def listar_tokens_mcp(
    claims: Annotated[dict[str, Any], Depends(get_usuario_actual)],
    repo: Annotated[RepositorioTokensMcpPort, Depends(get_tokens_mcp_repository)],
) -> list[TokenMcpItemDTO]:
    """Lista todos los tokens PAT activos del usuario autenticado."""
    usuario_id = str(claims.get("sub", ""))
    use_case = ListarTokensMcpUseCase(repo)
    return use_case.ejecutar(usuario_id)


@router.post("", response_model=CrearTokenMcpResponseDTO, status_code=status.HTTP_201_CREATED)
def crear_token_mcp(
    dto: CrearTokenMcpRequestDTO,
    claims: Annotated[dict[str, Any], Depends(get_usuario_actual)],
    repo: Annotated[RepositorioTokensMcpPort, Depends(get_tokens_mcp_repository)],
) -> CrearTokenMcpResponseDTO:
    """Crea un nuevo token PAT. Retorna el secreto plano únicamente en esta respuesta."""
    usuario_id = str(claims.get("sub", ""))
    use_case = CrearTokenMcpUseCase(repo)
    return use_case.ejecutar(usuario_id, dto)


@router.delete("/{token_id}", response_model=RevocarTokenMcpResponseDTO, status_code=status.HTTP_200_OK)
def revocar_token_mcp(
    token_id: str,
    claims: Annotated[dict[str, Any], Depends(get_usuario_actual)],
    repo: Annotated[RepositorioTokensMcpPort, Depends(get_tokens_mcp_repository)],
) -> RevocarTokenMcpResponseDTO:
    """Revoca un token PAT del usuario autenticado de forma inmediata."""
    usuario_id = str(claims.get("sub", ""))
    use_case = RevocarTokenMcpUseCase(repo)
    try:
        return use_case.ejecutar(token_id=token_id, usuario_id=usuario_id)
    except TokenMcpNoEncontradoError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except TokenMcpAccesoDenegadoError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
