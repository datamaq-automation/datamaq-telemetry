"""src/infrastructure/sqlalchemy/models_asistencia.py — Casos de asistencia técnica (#321)."""

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, BigInteger, Index, Integer, String, Text, UniqueConstraint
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
    # Desde acá se cuenta el plazo de conservación. La conversación se borra por `caso_id`.
    resuelto_en: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    origen: Mapped[str | None] = mapped_column(String(12), nullable=True)  # None: anterior a #325, del formulario


class ConversacionAsistenciaModel(Base):
    """Una por caso. Sin `caso_id`, el cliente todavía habla con el robot y el caso no existe."""

    __tablename__ = "asistencia_conversaciones"
    __table_args__ = (
        UniqueConstraint("caso_id", name="uq_asistencia_conversaciones_caso"),
        UniqueConstraint("en_curso_de", name="uq_asistencia_conversaciones_en_curso"),
        Index("idx_asistencia_conversaciones_proximo", "proximo_intento_en"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    caso_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    usuario_id: Mapped[str] = mapped_column(String(36), nullable=False)
    # Su autor, mientras no termina: la restricción única permite una sola por usuario.
    en_curso_de: Mapped[str | None] = mapped_column(String(36), nullable=True)
    atiende: Mapped[str] = mapped_column(String(10), nullable=False)
    guion_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    creada_en: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False)
    actualizada_en: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False)
    # Si no hubo caso, desde acá se cuenta el plazo de conservación.
    cerrada_en: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    chatwoot_conversacion_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    chatwoot_estado: Mapped[str | None] = mapped_column(String(15), nullable=True)
    chatwoot_primer_mensaje_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    fallos: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    proximo_intento_en: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    correo_mensaje_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)


class MensajeAsistenciaModel(Base):
    """El orden es el de `id`."""

    __tablename__ = "asistencia_mensajes"
    __table_args__ = (
        UniqueConstraint("usuario_id", "clave_envio", name="uq_asistencia_mensajes_usuario_clave"),
        UniqueConstraint("conversacion_id", "chatwoot_mensaje_id", name="uq_asistencia_mensajes_chatwoot"),
    )

    id: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer(), "sqlite"), primary_key=True, autoincrement=True
    )
    conversacion_id: Mapped[str] = mapped_column(String(36), nullable=False)
    autor: Mapped[str] = mapped_column(String(10), nullable=False)
    usuario_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    clave_envio: Mapped[str | None] = mapped_column(String(36), nullable=True)
    texto: Mapped[str] = mapped_column(Text, nullable=False)
    opciones_json: Mapped[list[dict[str, str]] | None] = mapped_column(JSON, nullable=True)
    entrega: Mapped[str] = mapped_column(String(10), nullable=False)
    chatwoot_mensaje_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    creado_en: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False)


class LecturaAsistenciaModel(Base):
    """Hasta qué mensaje leyó cada usuario."""

    __tablename__ = "asistencia_lecturas"

    conversacion_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    usuario_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    hasta_mensaje_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
