"""src/infrastructure/sqlalchemy/models_automate.py — Estados de entradas del Automate 24V-4M (issue #289).

Tabla nueva: no toca `load_activity_intervals` ni el contrato `nilm.intervalos.v1`. Los intervalos
medidos por contactor se derivan de estas filas.
"""

from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    Double,
    ForeignKey,
    Integer,
    SmallInteger,
    String,
    UniqueConstraint,
    false,
    true,
)
from sqlalchemy.orm import Mapped, mapped_column

from src.infrastructure.sqlalchemy.models import Base
from src.infrastructure.sqlalchemy.types import UtcDateTime, UtcDateTimeMs


class EstadoEntradaAutomateModel(Base):
    __tablename__ = "estados_entrada_automate"
    __table_args__ = (
        # Un estado por canal e instante: un mensaje reenviado (datalogger) no duplica la fila.
        UniqueConstraint("device_id", "canal", "t_utc", name="uq_estados_entrada_automate"),
    )

    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True)
    device_id: Mapped[str] = mapped_column(String(36), ForeignKey("devices.id", ondelete="CASCADE"), nullable=False)
    canal: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    valor: Mapped[bool] = mapped_column(Boolean, nullable=False)
    t_utc: Mapped[datetime] = mapped_column(UtcDateTimeMs, nullable=False)
    fuente: Mapped[str] = mapped_column(String(10), nullable=False)
    seq: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    recibido_en: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False)
    desvio_reloj: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false(), nullable=False)
    hora_confiable: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true(), nullable=False)


class ProduccionAutomateModel(Base):
    """Contador de producción del Automate (issue #291). Una fila por flanco contado en un canal de producción."""

    __tablename__ = "produccion_automate"
    __table_args__ = (UniqueConstraint("device_id", "canal", "t_utc", name="uq_produccion_automate_dev_canal_t"),)

    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True)
    device_id: Mapped[str] = mapped_column(String(36), ForeignKey("devices.id", ondelete="CASCADE"), nullable=False)
    canal: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    t_utc: Mapped[datetime] = mapped_column(UtcDateTimeMs, nullable=False)
    acumulado: Mapped[int] = mapped_column(BigInteger, nullable=False)
    fuente: Mapped[str] = mapped_column(String(10), nullable=False)
    hora_confiable: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true(), nullable=False)
    recibido_en: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False)


class LecturaVariableAutomateModel(Base):
    """Valor crudo de una variable del diagrama recibido por `data/up/v1` (#540, #546)."""

    __tablename__ = "lecturas_variable_automate"
    __table_args__ = (
        # El valor entra en la clave: con resolución de 1 s hay dos valores distintos en la misma `t`.
        UniqueConstraint("device_id", "variable_id", "t_utc", "valor", name="uq_lecturas_variable_automate"),
    )

    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True)
    device_id: Mapped[str] = mapped_column(String(36), ForeignKey("devices.id", ondelete="CASCADE"), nullable=False)
    variable_id: Mapped[int] = mapped_column(Integer, nullable=False)
    t_utc: Mapped[datetime] = mapped_column(UtcDateTimeMs, nullable=False)
    valor: Mapped[float] = mapped_column(Double, nullable=False)
    hora_confiable: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true(), nullable=False)
    recibido_en: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False)


class TransicionConectividadAutomateModel(Base):
    """Transición de estado de conectividad del Automate (issue #292, Punto G)."""

    __tablename__ = "transiciones_conectividad_automate"
    __table_args__ = (UniqueConstraint("device_id", "t_utc", name="uq_transiciones_conectividad_dev_t"),)

    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True)
    device_id: Mapped[str] = mapped_column(String(36), ForeignKey("devices.id", ondelete="CASCADE"), nullable=False)
    estado: Mapped[str] = mapped_column(String(10), nullable=False)
    t_utc: Mapped[datetime] = mapped_column(UtcDateTimeMs, nullable=False)
    origen: Mapped[str] = mapped_column(String(20), nullable=False)
