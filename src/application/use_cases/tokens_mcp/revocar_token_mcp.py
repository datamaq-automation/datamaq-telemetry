"""src/application/use_cases/tokens_mcp/revocar_token_mcp.py."""

from datetime import datetime, timezone

from src.application.dtos.tokens_mcp_dtos import RevocarTokenMcpResponseDTO
from src.domain.auth.exceptions import TokenMcpAccesoDenegadoError, TokenMcpNoEncontradoError
from src.domain.auth.ports import RepositorioTokensMcpPort


class RevocarTokenMcpUseCase:
    """Revoca inmediatamente un token PAT garantizando la propiedad del usuario."""

    def __init__(self, repositorio: RepositorioTokensMcpPort) -> None:
        self._repositorio = repositorio

    def ejecutar(self, token_id: str, usuario_id: str) -> RevocarTokenMcpResponseDTO:
        token = self._repositorio.obtener_por_id(token_id)
        if token is None:
            raise TokenMcpNoEncontradoError(f"Token {token_id} no encontrado")

        if token.usuario_id != usuario_id:
            raise TokenMcpAccesoDenegadoError("No tiene permisos para revocar este token")

        token.revocar(datetime.now(timezone.utc))
        self._repositorio.actualizar(token)

        return RevocarTokenMcpResponseDTO(exito=True, mensaje="Token revocado correctamente")
