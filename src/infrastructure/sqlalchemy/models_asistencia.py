"""src/infrastructure/sqlalchemy/models_asistencia.py — Casos de asistencia técnica (#321)."""

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, Index, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from src.infrastructure.sqlalchemy.models import Base
from src.infrastructure.sqlalchemy.types import UtcDateTime


class CasoAsistenciaModel(Base):
    """Sin claves foráneas: un caso se conserva aunque se dé de baja el equipo, la planta o el usuario."""

    __tablename__ = "asistencia_casos"
    __table_args__ = (
        UniqueConstraint("usuario_id", "clave_envio", name="uq_asistencia_casos_usuario_clave"),
        Index("idx_asistencia_casos_planta_creado", "planta_id", "creado_en"),
        Index("idx_asistencia_casos_estado_creado", "estado", "creado_en"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    planta_id: Mapped[str] = mapped_column(String(64), nullable=False)
    dispositivo_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    dispositivo_nombre: Mapped[str | None] = mapped_column(String(100), nullable=True)
    motivo: Mapped[str] = mapped_column(String(30), nullable=False)
    estado: Mapped[str] = mapped_column(String(15), nullable=False)
    descripcion: Mapped[str] = mapped_column(Text, nullable=False)
    diagnostico_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    usuario_id: Mapped[str] = mapped_column(String(36), nullable=False)
    clave_envio: Mapped[str] = mapped_column(String(36), nullable=False)
    aviso: Mapped[str] = mapped_column(String(15), nullable=False)
    creado_en: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False)
    actualizado_en: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False)
