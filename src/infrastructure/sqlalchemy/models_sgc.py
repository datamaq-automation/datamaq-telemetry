"""src/infrastructure/sqlalchemy/models_sgc.py — Modelos SQLAlchemy para SGC ISO 9001:2015 (#337)."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import JSON, DateTime, ForeignKey, Index, String
from sqlalchemy.orm import Mapped, mapped_column

from src.infrastructure.sqlalchemy.models import Base


class PuestaEnServicioModel(Base):
    __tablename__ = "sgc_puestas_en_servicio"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    orden_trabajo_id: Mapped[str] = mapped_column(String(64), nullable=False)
    planta_id: Mapped[str] = mapped_column(String(64), nullable=False)
    dispositivo_id: Mapped[str] = mapped_column(String(64), nullable=False)
    responsable: Mapped[str] = mapped_column(String(150), nullable=False)
    fecha_programada: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    estado: Mapped[str] = mapped_column(String(40), nullable=False)
    datos_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    sha256_acta: Mapped[str | None] = mapped_column(String(64), nullable=True)
    creada_en: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now(timezone.utc), nullable=False)
    actualizada_en: Mapped[datetime] = mapped_column(
        DateTime, default=lambda: datetime.now(timezone.utc), nullable=False
    )

    __table_args__ = (
        Index("idx_sgc_puestas_planta_estado", "planta_id", "estado"),
        Index("idx_sgc_puestas_dispositivo", "dispositivo_id"),
    )


class OrdenCambioSgcModel(Base):
    __tablename__ = "sgc_ordenes_cambio"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    planta_id: Mapped[str] = mapped_column(String(64), nullable=False)
    dispositivo_id: Mapped[str] = mapped_column(String(64), nullable=False)
    motivo: Mapped[str] = mapped_column(String(500), nullable=False)
    autorizado_por: Mapped[str] = mapped_column(String(150), nullable=False)
    creada_en: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now(timezone.utc), nullable=False)

    __table_args__ = (Index("idx_sgc_oc_planta", "planta_id"),)


class RegistroSgcModel(Base):
    """Registros FR-15 y FR-17 (#260). Sin columna de organización: es información interna de DataMaq."""

    __tablename__ = "sgc_registros"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tipo: Mapped[str] = mapped_column(String(10), nullable=False)
    plantilla_version: Mapped[str] = mapped_column(String(10), nullable=False)
    planta_id: Mapped[str] = mapped_column(String(64), nullable=False)
    dispositivo_id: Mapped[str] = mapped_column(String(64), nullable=False)
    estado: Mapped[str] = mapped_column(String(15), nullable=False)
    datos_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    creado_por: Mapped[str] = mapped_column(String(150), nullable=False)
    creado_en: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    actualizado_en: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    cerrado_por: Mapped[str | None] = mapped_column(String(150), nullable=True)
    cerrado_en: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    motivo_no_liberado: Mapped[str | None] = mapped_column(String(500), nullable=True)
    reemplaza_a_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("sgc_registros.id", ondelete="RESTRICT"), nullable=True
    )
    motivo_reemplazo: Mapped[str | None] = mapped_column(String(500), nullable=True)

    __table_args__ = (
        Index("idx_sgc_registros_planta_estado", "planta_id", "estado"),
        Index("idx_sgc_registros_dispositivo", "dispositivo_id"),
        Index("uq_sgc_registros_reemplaza_a", "reemplaza_a_id", unique=True),
    )
