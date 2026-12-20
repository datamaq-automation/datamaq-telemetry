"""src/infrastructure/sqlalchemy/models_auditoria.py — Modelos de auditoría de configuración y TI."""

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    BigInteger,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.infrastructure.sqlalchemy.models import Base, UtcDateTime, ahora_utc

if TYPE_CHECKING:
    from src.infrastructure.sqlalchemy.models import DeviceModel, UserModel


class AuditoriaChangesTIModel(Base):
    """Auditoría de cambios en configuración de TI (Transformadores de Corriente)."""

    __tablename__ = "auditoria_cambios_ti"
    __table_args__ = (
        Index("idx_dispositivo_timestamp", "device_id", "timestamp"),
        Index("idx_tipo_cambio", "tipo_cambio"),
    )

    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True)
    device_id: Mapped[str] = mapped_column(String(36), ForeignKey("devices.id", ondelete="RESTRICT"), nullable=False)
    tipo_cambio: Mapped[str] = mapped_column(String(100), nullable=False)
    valor_anterior: Mapped[str | None] = mapped_column(Text, nullable=True)
    valor_nuevo: Mapped[str | None] = mapped_column(Text, nullable=True)
    motivo: Mapped[str | None] = mapped_column(Text, nullable=True)
    commit_git: Mapped[str | None] = mapped_column(String(40), nullable=True)
    usuario: Mapped[str | None] = mapped_column(String(100), nullable=True)
    timestamp: Mapped[datetime] = mapped_column(UtcDateTime, default=ahora_utc, nullable=False)

    device: Mapped["DeviceModel"] = relationship(back_populates="auditoria_cambios_ti")


class AuditoriaChangeContraseniaModel(Base):
    """Auditoría de cambios de contraseña."""

    __tablename__ = "auditoria_cambio_contrasena"
    __table_args__ = (Index("idx_auditoria_cambio_contrasena_usuario_creado", "usuario_id", "creado_en"),)

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    usuario_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    ip: Mapped[str | None] = mapped_column(String(45), nullable=True)
    user_agent: Mapped[str | None] = mapped_column(String(255), nullable=True)
    estado: Mapped[str] = mapped_column(String(50), nullable=False)
    creado_en: Mapped[datetime] = mapped_column(UtcDateTime, default=ahora_utc, nullable=False)

    usuario: Mapped["UserModel"] = relationship()


class AuditoriaConfiguracionDispositivoModel(Base):
    """Auditoría transaccional de cambios en configuración y calibración de dispositivos."""

    __tablename__ = "auditoria_configuracion_dispositivos"
    __table_args__ = (
        Index("idx_auditoria_cfg_disp_creado", "dispositivo_id", "creado_en"),
        Index("idx_auditoria_cfg_campo", "campo_modificado"),
    )

    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True)
    dispositivo_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("devices.id", ondelete="CASCADE"), nullable=False
    )
    usuario_id: Mapped[str] = mapped_column(String(100), nullable=False)
    campo_modificado: Mapped[str] = mapped_column(String(50), nullable=False)
    valor_anterior: Mapped[str | None] = mapped_column(Text, nullable=True)
    valor_nuevo: Mapped[str | None] = mapped_column(Text, nullable=True)
    motivo: Mapped[str] = mapped_column(Text, nullable=False)
    creado_en: Mapped[datetime] = mapped_column(
        UtcDateTime, default=ahora_utc, server_default=func.now(), nullable=False
    )

    device: Mapped["DeviceModel"] = relationship(back_populates="auditoria_configuracion")
