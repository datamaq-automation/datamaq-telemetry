"""src/infrastructure/sqlalchemy/models_facturas.py — Modelo de persistencia SQL de Facturas Distribuidora."""

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import Date, Index, Numeric, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from src.infrastructure.sqlalchemy.models import Base, UtcDateTime, ahora_utc


class FacturaDistribuidoraModel(Base):
    """Factura de energía de la distribuidora persistida en base de datos."""

    __tablename__ = "facturas_distribuidora"
    __table_args__ = (
        UniqueConstraint(
            "organizacion_id",
            "planta_id",
            "acometida_id",
            "periodo_facturacion",
            name="uq_facturas_distribuidora_org_planta_acometida_periodo",
        ),
        Index("idx_facturas_distribuidora_planta_periodo", "planta_id", "periodo_facturacion"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    distribuidora: Mapped[str] = mapped_column(String(50), nullable=False)
    organizacion_id: Mapped[str] = mapped_column(String(50), nullable=False)
    planta_id: Mapped[str] = mapped_column(String(100), nullable=False)
    acometida_id: Mapped[str] = mapped_column(String(100), nullable=False)
    periodo_facturacion: Mapped[str] = mapped_column(String(7), nullable=False)
    numero_liquidacion: Mapped[str | None] = mapped_column(String(100), nullable=True)
    fecha_emision: Mapped[date | None] = mapped_column(Date, nullable=True)
    fecha_vencimiento: Mapped[date | None] = mapped_column(Date, nullable=True)
    csc_kw: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    adquirida_kw: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    consumo_kwh_punta: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), default=Decimal("0.00"), server_default="0.00", nullable=False
    )
    consumo_kwh_valle: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), default=Decimal("0.00"), server_default="0.00", nullable=False
    )
    consumo_kwh_resto: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), default=Decimal("0.00"), server_default="0.00", nullable=False
    )
    cargos_potencia_ars: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    cargos_energia_ars: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    recargo_exceso_ars: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    penalizacion_reactiva_ars: Mapped[Decimal] = mapped_column(
        Numeric(14, 2), default=Decimal("0.00"), server_default="0.00", nullable=False
    )
    otros_cargos_impuestos_ars: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    total_facturado_ars: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    metodo_ingesta: Mapped[str] = mapped_column(String(50), nullable=False)
    archivo_adjunto_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    creado_en: Mapped[datetime] = mapped_column(UtcDateTime, default=ahora_utc, nullable=False)
