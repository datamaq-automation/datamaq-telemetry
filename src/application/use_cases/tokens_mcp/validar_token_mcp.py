"""src/application/use_cases/tokens_mcp/validar_token_mcp.py."""

import hashlib
from datetime import datetime, timezone

from src.domain.auth.entities import TokenAccesoPersonal, UsuarioAuth
from src.domain.auth.ports import RepositorioTokensMcpPort, RepositorioUsuariosPort


class ValidarTokenMcpUseCase:
    """Valida un token PAT entrante, verifica su vigencia y actualiza su último uso."""

    def __init__(
        self,
        repositorio_tokens: RepositorioTokensMcpPort,
        repositorio_usuarios: RepositorioUsuariosPort,
    ) -> None:
        self._repo_tokens = repositorio_tokens
        self._repo_usuarios = repositorio_usuarios

    def ejecutar(self, token_secreto: str) -> tuple[TokenAccesoPersonal, UsuarioAuth] | None:
        if not token_secreto.startswith("dmk_live_"):
            return None

        prefijo = token_secreto[:16]
        token_hash = hashlib.sha256(token_secreto.encode("utf-8")).hexdigest()

        token = self._repo_tokens.buscar_por_prefijo_y_hash(prefijo, token_hash)
        if token is None:
            return None

        ahora = datetime.now(timezone.utc)
        if not token.esta_vigente(ahora):
            return None

        usuario = self._repo_usuarios.obtener_por_id(token.usuario_id)
        if usuario is None or not usuario.esta_activo:
            return None

        token.registrar_uso(ahora)
        self._repo_tokens.actualizar(token)

        return token, usuario
