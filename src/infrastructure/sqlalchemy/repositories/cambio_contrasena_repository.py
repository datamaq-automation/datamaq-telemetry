"""src/infrastructure/sqlalchemy/repositories/cambio_contrasena_repository.py.

Repositorio SQLAlchemy de validaciones OTP y auditoría del cambio de contraseña."""

from datetime import datetime

from sqlalchemy import func
from sqlalchemy.orm import Session

from src.domain.auth.entities import ValidacionCambioContrasena
from src.domain.auth.ports import RepositorioCambioContrasenaPort
from src.infrastructure.sqlalchemy.models import (
    AuditoriaChangeContraseniaModel,
    CambioContraseniaValidacionModel,
    UserModel,
)


def _a_entidad(model: CambioContraseniaValidacionModel) -> ValidacionCambioContrasena:
    return ValidacionCambioContrasena(
        id=model.id,
        usuario_id=model.usuario_id,
        codigo_hash=model.codigo_hash,
        ttl_expira=model.ttl_expira,
        creado_en=model.creado_en,
        intentos_fallidos=model.intentos_fallidos,
        consumido_en=model.consumido_en,
    )


class MySQLCambioContrasenaRepository(RepositorioCambioContrasenaPort):
    def __init__(self, db: Session):
        self.db = db

    def crear_validacion(
        self, usuario_id: str, codigo_hash: str, ttl_expira: datetime, ahora: datetime
    ) -> ValidacionCambioContrasena:
        model = CambioContraseniaValidacionModel(
            usuario_id=usuario_id,
            codigo_hash=codigo_hash,
            intentos_fallidos=0,
            ttl_expira=ttl_expira,
            creado_en=ahora,
        )
        self.db.add(model)
        self.db.commit()
        self.db.refresh(model)
        return _a_entidad(model)

    def invalidar_vigentes(self, usuario_id: str, ahora: datetime) -> None:
        (
            self.db.query(CambioContraseniaValidacionModel)
            .filter(
                CambioContraseniaValidacionModel.usuario_id == usuario_id,
                CambioContraseniaValidacionModel.consumido_en.is_(None),
            )
            .update({"consumido_en": ahora}, synchronize_session=False)
        )
        self.db.commit()

    def contar_solicitudes_desde(self, usuario_id: str, desde: datetime) -> int:
        return (
            self.db.query(func.count(CambioContraseniaValidacionModel.id))
            .filter(
                CambioContraseniaValidacionModel.usuario_id == usuario_id,
                CambioContraseniaValidacionModel.creado_en >= desde,
            )
            .scalar()
            or 0
        )

    def contar_auditoria_desde(self, usuario_id: str, estado: str, desde: datetime) -> int:
        return (
            self.db.query(func.count(AuditoriaChangeContraseniaModel.id))
            .filter(
                AuditoriaChangeContraseniaModel.usuario_id == usuario_id,
                AuditoriaChangeContraseniaModel.estado == estado,
                AuditoriaChangeContraseniaModel.creado_en >= desde,
            )
            .scalar()
            or 0
        )

    def obtener_vigente(self, usuario_id: str, ahora: datetime) -> ValidacionCambioContrasena | None:
        model = (
            self.db.query(CambioContraseniaValidacionModel)
            .filter(
                CambioContraseniaValidacionModel.usuario_id == usuario_id,
                CambioContraseniaValidacionModel.consumido_en.is_(None),
                CambioContraseniaValidacionModel.ttl_expira > ahora,
            )
            .order_by(CambioContraseniaValidacionModel.creado_en.desc(), CambioContraseniaValidacionModel.id.desc())
            .first()
        )
        return _a_entidad(model) if model else None

    def registrar_intento_fallido(self, validacion_id: int) -> int:
        filas = (
            self.db.query(CambioContraseniaValidacionModel)
            .filter(CambioContraseniaValidacionModel.id == validacion_id)
            .update(
                {"intentos_fallidos": CambioContraseniaValidacionModel.intentos_fallidos + 1},
                synchronize_session=False,
            )
        )
        if filas == 0:
            raise ValueError(f"Validación de cambio de contraseña inexistente: {validacion_id}")
        self.db.commit()
        nuevo = (
            self.db.query(CambioContraseniaValidacionModel.intentos_fallidos)
            .filter(CambioContraseniaValidacionModel.id == validacion_id)
            .scalar()
        )
        return int(nuevo) if nuevo is not None else 0

    def consumir(self, validacion_id: int, ahora: datetime) -> None:
        filas = (
            self.db.query(CambioContraseniaValidacionModel)
            .filter(CambioContraseniaValidacionModel.id == validacion_id)
            .update(
                {"consumido_en": ahora},
                synchronize_session=False,
            )
        )
        if filas == 0:
            raise ValueError(f"Validación de cambio de contraseña inexistente: {validacion_id}")
        self.db.commit()

    def aplicar_cambio(
        self,
        validacion_id: int,
        usuario_id: str,
        hash_contrasena: str,
        ip: str | None,
        user_agent: str | None,
        ahora: datetime,
    ) -> bool:
        try:
            # El filtro por `consumido_en` decide quién gana si llegan dos pedidos con el mismo código.
            consumidas = (
                self.db.query(CambioContraseniaValidacionModel)
                .filter(
                    CambioContraseniaValidacionModel.id == validacion_id,
                    CambioContraseniaValidacionModel.usuario_id == usuario_id,
                    CambioContraseniaValidacionModel.consumido_en.is_(None),
                )
                .update({"consumido_en": ahora}, synchronize_session=False)
            )
            if consumidas == 0:
                self.db.rollback()
                return False
            usuarios = (
                self.db.query(UserModel)
                .filter(UserModel.id == usuario_id)
                .update(
                    {"password_hash": hash_contrasena, "sesiones_revocadas_antes_de": ahora, "updated_at": ahora},
                    synchronize_session=False,
                )
            )
            if usuarios == 0:
                raise ValueError(f"Usuario inexistente: {usuario_id}")
            for estado in ("codigo_validado", "cambio_exitoso"):
                self._agregar_auditoria(usuario_id, estado, ip, user_agent, ahora)
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise
        return True

    def registrar_auditoria(
        self, usuario_id: str, estado: str, ip: str | None, user_agent: str | None, ahora: datetime
    ) -> None:
        self._agregar_auditoria(usuario_id, estado, ip, user_agent, ahora)
        self.db.commit()

    def _agregar_auditoria(
        self, usuario_id: str, estado: str, ip: str | None, user_agent: str | None, ahora: datetime
    ) -> None:
        self.db.add(
            AuditoriaChangeContraseniaModel(
                usuario_id=usuario_id,
                ip=ip,
                user_agent=(user_agent or "")[:255] or None,
                estado=estado,
                creado_en=ahora,
            )
        )
