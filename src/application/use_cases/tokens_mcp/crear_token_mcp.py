"""src/application/use_cases/tokens_mcp/crear_token_mcp.py."""

import hashlib
import secrets
import uuid
from datetime import datetime, timedelta, timezone

from src.application.dtos.tokens_mcp_dtos import CrearTokenMcpRequestDTO, CrearTokenMcpResponseDTO
from src.domain.auth.entities import TokenAccesoPersonal
from src.domain.auth.ports import RepositorioTokensMcpPort


class CrearTokenMcpUseCase:
    """Genera un nuevo Token de Acceso Personal (PAT) para MCP.

    El secreto plano generado con secrets.token_urlsafe(32) se devuelve una
    única vez al cliente en la respuesta DTO. En la base de datos se almacena
    exclusivamente su hash SHA-256 junto con el prefijo indexable de 16 caracteres.
    """

    def __init__(self, repositorio: RepositorioTokensMcpPort) -> None:
        self._repositorio = repositorio

    def ejecutar(
        self,
        usuario_id: str,
        dto: CrearTokenMcpRequestDTO,
        expira_dias: int | None = None,
    ) -> CrearTokenMcpResponseDTO:
        token_id = str(uuid.uuid4())
        token_aleatorio = secrets.token_urlsafe(32)
        secreto_plano = f"dmk_live_{token_aleatorio}"
        prefijo = secreto_plano[:16]
        token_hash = hashlib.sha256(secreto_plano.encode("utf-8")).hexdigest()

        ahora = datetime.now(timezone.utc)
        dias = expira_dias if expira_dias is not None else dto.dias_vigencia
        if dias < 1 or dias > 180:
            raise ValueError("dias_vigencia debe estar entre 1 y 180 dias bajo ISO/IEC 27001")
        expira_en = ahora + timedelta(days=dias)

        entidad = TokenAccesoPersonal(
            id=token_id,
            usuario_id=usuario_id,
            nombre=dto.nombre.strip(),
            prefijo=prefijo,
            token_hash=token_hash,
            scope="mcp:read",
            expira_en=expira_en,
            creado_en=ahora,
        )

        self._repositorio.guardar(entidad)

        return CrearTokenMcpResponseDTO(
            id=entidad.id,
            nombre=entidad.nombre,
            token_secreto=secreto_plano,
            prefijo=entidad.prefijo,
            expira_en=expira_en,
            creado_en=entidad.creado_en,
        )
