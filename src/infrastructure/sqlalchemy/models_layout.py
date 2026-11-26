"""src/infrastructure/sqlalchemy/models_layout.py — Modelos ORM para zonas y layouts de planta en MySQL (issue #326)."""

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import Float, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.infrastructure.sqlalchemy.models import Base, ahora_utc, generate_uuid
from src.infrastructure.sqlalchemy.types import UtcDateTime

if TYPE_CHECKING:
    from src.infrastructure.sqlalchemy.models import FacilityModel


class FacilityZoneModel(Base):
    """Zona espacial dentro de una planta industrial para delimitación de áreas en plano."""

    __tablename__ = "facility_zones"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=generate_uuid)
    facility_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("facilities.id", ondelete="CASCADE"), nullable=False, index=True
    )
    nombre: Mapped[str] = mapped_column(String(150), nullable=False)
    posicion_x: Mapped[float] = mapped_column(Float, nullable=False)
    posicion_y: Mapped[float] = mapped_column(Float, nullable=False)
    ancho: Mapped[float] = mapped_column(Float, nullable=False)
    alto: Mapped[float] = mapped_column(Float, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=ahora_utc, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(UtcDateTime, default=ahora_utc, onupdate=ahora_utc, nullable=False)

    facility: Mapped["FacilityModel"] = relationship(back_populates="zones")
    device_layouts: Mapped[list["FacilityDeviceLayoutModel"]] = relationship(back_populates="zone")


class FacilityDeviceLayoutModel(Base):
    """Posicionamiento espacial de un dispositivo/medidor en el plano de planta."""

    __tablename__ = "facility_device_layouts"
    __table_args__ = (UniqueConstraint("facility_id", "device_id", name="uq_facility_device_layouts_facility_device"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=generate_uuid)
    facility_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("facilities.id", ondelete="CASCADE"), nullable=False, index=True
    )
    device_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("devices.id", ondelete="CASCADE"), nullable=False, index=True
    )
    zona_id: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("facility_zones.id", ondelete="SET NULL"), nullable=True, index=True
    )
    posicion_x: Mapped[float] = mapped_column(Float, nullable=False)
    posicion_y: Mapped[float] = mapped_column(Float, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=ahora_utc, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(UtcDateTime, default=ahora_utc, onupdate=ahora_utc, nullable=False)

    facility: Mapped["FacilityModel"] = relationship(back_populates="device_layouts")
    zone: Mapped["FacilityZoneModel | None"] = relationship(back_populates="device_layouts")
