# src/infrastructure/sqlalchemy/verificador_consistencia.py
import structlog
from sqlalchemy.orm import Session

from src.domain.telemetria.ports import RepositorioOrganizacionesPort
from src.infrastructure.sqlalchemy.models import UserModel

logger = structlog.get_logger("database.integrity")


def verificar_consistencia_organizaciones(
    db: Session, yaml_repo: RepositorioOrganizacionesPort | None = None
) -> dict[str, int]:
    """Verifica que todas las organization_id referenciadas en usuarios existan en la topología.

    Devuelve un diccionario con métricas de la verificación.
    """
    if yaml_repo is None:
        from src.infrastructure.fastapi.dependencies import repo_organizaciones_resuelto

        yaml_repo = repo_organizaciones_resuelto(db=db)

    organizaciones_yaml = yaml_repo.listar_organizaciones()
    ids_yaml_validos = {org.id for org in organizaciones_yaml}

    usuarios = db.query(UserModel).filter(UserModel.organization_id.isnot(None)).all()
    huerfanos_count = 0

    for usuario in usuarios:
        if usuario.organization_id not in ids_yaml_validos:
            huerfanos_count += 1
            logger.warning(
                "usuario_organizacion_huerfana_detectada",
                usuario_id=usuario.id,
                username=usuario.username,
                organizacion_id_inexistente=usuario.organization_id,
            )

    if huerfanos_count > 0:
        logger.warning(
            "verificacion_consistencia_organizaciones_con_advertencias",
            total_usuarios_con_org=len(usuarios),
            usuarios_huerfanos=huerfanos_count,
            orgs_validas_yaml=len(ids_yaml_validos),
        )
    else:
        logger.info(
            "verificacion_consistencia_organizaciones_exitosa",
            total_usuarios_con_org=len(usuarios),
            orgs_validas_yaml=len(ids_yaml_validos),
        )

    _sincronizar_topologia_desde_yaml(db, yaml_repo, organizaciones_yaml)

    return {
        "total_usuarios_con_org": len(usuarios),
        "usuarios_huerfanos": huerfanos_count,
        "orgs_validas_yaml": len(ids_yaml_validos),
    }


def _sincronizar_topologia_desde_yaml(
    db: Session,
    yaml_repo: RepositorioOrganizacionesPort,
    organizaciones_yaml: list,
) -> None:
    """Sincronización declarativa GitOps: asegura organizations, facilities y devices desde YAML."""
    from src.infrastructure.sqlalchemy.models import DeviceModel, FacilityModel, OrganizationModel

    for org in organizaciones_yaml:
        if not db.query(OrganizationModel).filter(OrganizationModel.id == org.id).first():
            db.add(
                OrganizationModel(
                    id=org.id,
                    nombre=org.nombre,
                    cuit=org.cuit,
                    email_contacto=org.email_contacto,
                    telefono_contacto=org.telefono_contacto,
                )
            )
    db.flush()

    plantas_yaml = yaml_repo.listar_plantas()
    for p in plantas_yaml:
        fac = db.query(FacilityModel).filter(FacilityModel.id == p.id).first()
        if not fac:
            db.add(FacilityModel(id=p.id, organization_id=p.organizacion_id, name=p.nombre))

        disps = yaml_repo.obtener_dispositivos_layout(p.id)
        for d in disps:
            dev = (
                db.query(DeviceModel)
                .filter((DeviceModel.id == d.device_id) | (DeviceModel.device_uid == d.device_id))
                .first()
            )
            if dev and dev.facility_id != p.id:
                dev.facility_id = p.id

    db.commit()


def contar_organizaciones_y_plantas_sql() -> tuple[int, int]:
    """Cuenta organizaciones y plantas en la base de datos relacional para chequeos de salud (#330)."""
    from sqlalchemy import func, select

    from src.infrastructure.sqlalchemy.database import get_session_factory
    from src.infrastructure.sqlalchemy.models import FacilityModel, OrganizationModel

    session_factory = get_session_factory()
    with session_factory() as session:
        count_orgs = int(session.scalar(select(func.count(OrganizationModel.id))) or 0)
        count_plantas = int(session.scalar(select(func.count(FacilityModel.id))) or 0)
        return count_orgs, count_plantas
