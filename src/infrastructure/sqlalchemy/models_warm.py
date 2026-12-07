"""src/infrastructure/sqlalchemy/models_warm.py — Modelo SQLAlchemy capa Warm para rollups (#355)."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, DateTime, Float, ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from src.infrastructure.sqlalchemy.models import Base, ahora_utc
from src.infrastructure.sqlalchemy.types import UtcDateTime


class TelemetryWarmRollupModel(Base):
    """Tabla Warm con agregaciones horarias ('1h') y diarias ('1d') de telemetría."""

    __tablename__ = "telemetry_warm_rollups"
    __table_args__ = (
        Index("uq_warm_dev_gran_bucket", "device_id", "granularidad", "bucket_inicio", unique=True),
        Index("idx_warm_dev_gran_time", "device_id", "granularidad", "bucket_inicio"),
    )

    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True)
    device_id: Mapped[str] = mapped_column(String(36), ForeignKey("devices.id", ondelete="CASCADE"), nullable=False)
    granularidad: Mapped[str] = mapped_column(String(10), nullable=False)
    bucket_inicio: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False)
    p_avg_w: Mapped[float] = mapped_column(Float, nullable=False)
    p_max_w: Mapped[float] = mapped_column(Float, nullable=False)
    kwh_sum: Mapped[float] = mapped_column(Float, nullable=False)
    fp_avg: Mapped[float | None] = mapped_column(Float, nullable=True)
    muestras: Mapped[int] = mapped_column(Integer, nullable=False)
    actualizado_en: Mapped[datetime] = mapped_column(DateTime, default=ahora_utc, nullable=False)
