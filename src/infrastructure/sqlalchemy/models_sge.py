"""src/infrastructure/sqlalchemy/models_sge.py — Modelos SQLAlchemy para SGE ISO 50001."""

from datetime import date, datetime
from typing import Any

from sqlalchemy import JSON, Date, Float, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from src.infrastructure.sqlalchemy.models import Base, UtcDateTime, ahora_utc, generate_uuid


class PlanAccionEnergeticoModel(Base):
    """Plan de acción de mejora energética y ciclo PDCA (ISO 50001 §6.2 / #343)."""

    __tablename__ = "sge_planes_accion"
    __table_args__ = (
        Index("idx_sge_planes_planta_estado", "planta_id", "estado"),
        Index("idx_sge_planes_org", "organizacion_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_uuid)
    planta_id: Mapped[str] = mapped_column(String(64), nullable=False)
    organizacion_id: Mapped[str] = mapped_column(String(36), nullable=False)
    titulo: Mapped[str] = mapped_column(String(200), nullable=False)
    descripcion: Mapped[str] = mapped_column(Text, default="", nullable=False)
    meta_ahorro_kwh: Mapped[float] = mapped_column(Float, nullable=False)
    responsable: Mapped[str] = mapped_column(String(150), nullable=False)
    fecha_inicio: Mapped[date | None] = mapped_column(Date, nullable=True)
    fecha_objetivo: Mapped[date | None] = mapped_column(Date, nullable=True)
    estado: Mapped[str] = mapped_column(String(30), default="PROPUESTO", nullable=False)
    hitos_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    ahorro_verificado_kwh: Mapped[float | None] = mapped_column(Float, nullable=True)
    creado_en: Mapped[datetime] = mapped_column(UtcDateTime, default=ahora_utc, nullable=False)
    actualizado_en: Mapped[datetime] = mapped_column(UtcDateTime, default=ahora_utc, onupdate=ahora_utc, nullable=False)


class RegistroCapacitacionSgeModel(Base):
    """Evidencia persistida de capacitación y toma de conciencia SGE (ISO 50001 §7.2 / #269)."""

    __tablename__ = "sge_registros_capacitacion"
    __table_args__ = (
        Index("idx_sge_cap_org", "organizacion_id"),
        Index("uq_sge_cap_usuario_articulo", "usuario_id", "articulo_id", unique=True),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_uuid)
    organizacion_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    usuario_id: Mapped[str] = mapped_column(String(100), nullable=False)
    articulo_id: Mapped[str] = mapped_column(String(100), nullable=False)
    rol_usuario: Mapped[str] = mapped_column(String(50), nullable=False)
    fecha_completado: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False)
    version_doc: Mapped[str] = mapped_column(String(50), nullable=False)
    comentarios: Mapped[str | None] = mapped_column(Text, nullable=True)
    creado_en: Mapped[datetime] = mapped_column(UtcDateTime, default=ahora_utc, nullable=False)
