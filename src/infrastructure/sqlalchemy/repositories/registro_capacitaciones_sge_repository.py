"""src/infrastructure/sqlalchemy/repositories/registro_capacitaciones_sge_repository.py."""

from datetime import datetime, timezone

from sqlalchemy.orm import Session

from src.domain.sge.entities import RegistroCapacitacionSge
from src.domain.sge.ports import RepositorioRegistroCapacitacionesSgePort
from src.infrastructure.sqlalchemy.models_sge import RegistroCapacitacionSgeModel


def _normalizar_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _a_entidad(row: RegistroCapacitacionSgeModel) -> RegistroCapacitacionSge:
    return RegistroCapacitacionSge(
        id=row.id,
        usuario_id=row.usuario_id,
        articulo_id=row.articulo_id,
        rol_usuario=row.rol_usuario,
        fecha_completado=_normalizar_utc(row.fecha_completado),
        version_doc=row.version_doc,
        comentarios=row.comentarios,
        organizacion_id=row.organizacion_id,
    )


class MySQLRegistroCapacitacionesSgeRepository(RepositorioRegistroCapacitacionesSgePort):
    """Implementación SQLAlchemy del repositorio de registros de capacitación SGE."""

    def __init__(self, db: Session) -> None:
        self._db = db

    def registrar(self, registro: RegistroCapacitacionSge) -> None:
        modelo = RegistroCapacitacionSgeModel(
            id=registro.id,
            organizacion_id=registro.organizacion_id,
            usuario_id=registro.usuario_id,
            articulo_id=registro.articulo_id,
            rol_usuario=registro.rol_usuario,
            fecha_completado=_normalizar_utc(registro.fecha_completado),
            version_doc=registro.version_doc,
            comentarios=registro.comentarios,
        )
        self._db.add(modelo)
        self._db.commit()

    def listar_por_usuario(self, usuario_id: str) -> list[RegistroCapacitacionSge]:
        rows = (
            self._db.query(RegistroCapacitacionSgeModel)
            .filter(RegistroCapacitacionSgeModel.usuario_id == usuario_id)
            .order_by(RegistroCapacitacionSgeModel.fecha_completado.asc())
            .all()
        )
        return [_a_entidad(r) for r in rows]

    def obtener_por_usuario_y_articulo(self, usuario_id: str, articulo_id: str) -> RegistroCapacitacionSge | None:
        row = (
            self._db.query(RegistroCapacitacionSgeModel)
            .filter(
                RegistroCapacitacionSgeModel.usuario_id == usuario_id,
                RegistroCapacitacionSgeModel.articulo_id == articulo_id,
            )
            .first()
        )
        return _a_entidad(row) if row is not None else None

    def listar_por_organizacion(self, organizacion_id: str) -> list[RegistroCapacitacionSge]:
        rows = (
            self._db.query(RegistroCapacitacionSgeModel)
            .filter(RegistroCapacitacionSgeModel.organizacion_id == organizacion_id)
            .order_by(RegistroCapacitacionSgeModel.fecha_completado.asc())
            .all()
        )
        return [_a_entidad(r) for r in rows]

    def listar_todos(self) -> list[RegistroCapacitacionSge]:
        rows = (
            self._db.query(RegistroCapacitacionSgeModel)
            .order_by(RegistroCapacitacionSgeModel.fecha_completado.asc())
            .all()
        )
        return [_a_entidad(r) for r in rows]
