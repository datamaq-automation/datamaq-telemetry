"""src/application/use_cases/tokens_mcp/listar_tokens_mcp.py."""

from src.application.dtos.tokens_mcp_dtos import TokenMcpItemDTO
from src.domain.auth.ports import RepositorioTokensMcpPort


class ListarTokensMcpUseCase:
    """Lista todos los tokens PAT vigentes de un usuario sin exponer secretos planos."""

    def __init__(self, repositorio: RepositorioTokensMcpPort) -> None:
        self._repositorio = repositorio

    def ejecutar(self, usuario_id: str) -> list[TokenMcpItemDTO]:
        tokens = self._repositorio.listar_por_usuario(usuario_id)
        return [
            TokenMcpItemDTO(
                id=t.id,
                nombre=t.nombre,
                prefijo=t.prefijo,
                creado_en=t.creado_en,
                ultimo_uso_en=t.ultimo_uso_en,
                expira_en=t.expira_en,
            )
            for t in tokens
            if t.esta_vigente()
        ]
