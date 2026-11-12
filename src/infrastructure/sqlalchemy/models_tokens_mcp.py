"""src/infrastructure/sqlalchemy/models_tokens_mcp.py — Modelo SQL para Tokens PAT de MCP."""

import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey, Index, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.infrastructure.sqlalchemy.models import Base, UtcDateTime, ahora_utc

if TYPE_CHECKING:
    from src.infrastructure.sqlalchemy.models import UserModel


def _generate_uuid() -> str:
    return str(uuid.uuid4())


class TokenAccesoPersonalModel(Base):
    """Token de Acceso Personal (PAT) para el protocolo MCP persistido en MySQL."""

    __tablename__ = "tokens_acceso_personal"
    __table_args__ = (
        Index("idx_tokens_pat_prefijo_estado", "prefijo", "revocado_en", "expira_en"),
        Index("idx_tokens_pat_usuario", "usuario_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_generate_uuid)
    usuario_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    nombre: Mapped[str] = mapped_column(String(100), nullable=False)
    prefijo: Mapped[str] = mapped_column(String(16), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    scope: Mapped[str] = mapped_column(String(50), default="mcp:read", server_default="mcp:read", nullable=False)
    ultimo_uso_en: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    expira_en: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    revocado_en: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    creado_en: Mapped[datetime] = mapped_column(UtcDateTime, default=ahora_utc, nullable=False)

    usuario: Mapped["UserModel"] = relationship()
