"""tests/unit/test_auditoria_repository.py — Tests del repositorio de auditoría con SQLite en memoria."""

from collections.abc import Iterator
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from src.domain.auditoria.entities import RegistroAuditoria
from src.infrastructure.sqlalchemy.repositories.auditoria_repository import MySQLAuditoriaRepository
from tests.helpers.esquema import crear_esquema


@pytest.fixture()
def db_session() -> Iterator[Session]:
    engine = create_engine("sqlite:///:memory:")
    crear_esquema(engine)
    session_factory = sessionmaker(bind=engine)
    session = session_factory()
    try:
        yield session
    finally:
        session.close()


def test_registrar_y_listar_auditoria(db_session: Session):
    repo = MySQLAuditoriaRepository(db_session)
    ahora = datetime.now(timezone.utc)

    evento1 = RegistroAuditoria(
        id="evt-1",
        registrado_en=ahora - timedelta(minutes=5),
        categoria="AUTH",
        accion="LOGIN_EXITOSO",
        resultado="EXITO",
        actor_usuario_id="user-1",
        actor_email="user1@planta.local",
        actor_ip="192.168.1.10",
        actor_user_agent="Mozilla/5.0",
        recurso_tipo="usuario",
        recurso_id="user-1",
        metadatos={"metodo": "totp"},
    )
    evento2 = RegistroAuditoria(
        id="evt-2",
        registrado_en=ahora,
        categoria="METROLOGIA",
        accion="CALIBRACION_ACTUALIZADA",
        resultado="EXITO",
        actor_usuario_id="user-1",
        recurso_tipo="dispositivo",
        recurso_id="dev-100",
        metadatos={"tipo_instalacion": {"anterior": "monofasica", "nuevo": "trifasica"}},
    )

    repo.registrar(evento1)
    repo.registrar(evento2)

    # Listar todos
    todos = repo.listar()
    assert len(todos) == 2
    # Orden cronológico descendente (el más reciente primero)
    assert todos[0].id == "evt-2"
    assert todos[1].id == "evt-1"

    # Filtrar por categoría
    auth_logs = repo.listar(categoria="AUTH")
    assert len(auth_logs) == 1
    assert auth_logs[0].id == "evt-1"

    # Filtrar por recurso
    dev_logs = repo.listar(recurso_tipo="dispositivo", recurso_id="dev-100")
    assert len(dev_logs) == 1
    assert dev_logs[0].id == "evt-2"

    # Contar
    assert repo.contar() == 2
    assert repo.contar(categoria="METROLOGIA") == 1
    assert repo.contar(categoria="SISTEMA") == 0


def test_paginacion_auditoria(db_session: Session):
    repo = MySQLAuditoriaRepository(db_session)
    ahora = datetime.now(timezone.utc)

    for i in range(10):
        repo.registrar(
            RegistroAuditoria(
                id=f"evt-{i}",
                registrado_en=ahora - timedelta(minutes=i),
                categoria="AUTH",
                accion="LOGIN_EXITOSO",
                resultado="EXITO",
            )
        )

    pagina1 = repo.listar(limite=5, offset=0)
    pagina2 = repo.listar(limite=5, offset=5)

    assert len(pagina1) == 5
    assert len(pagina2) == 5
    assert pagina1[0].id != pagina2[0].id
    assert repo.contar() == 10


def test_cadena_hash_valida_y_deteccion_de_alteracion_y_borrado(db_session: Session):
    from src.domain.auditoria.services import HASH_GENESIS
    from src.infrastructure.sqlalchemy.models import AuditLogModel

    repo = MySQLAuditoriaRepository(db_session)
    ahora = datetime.now(timezone.utc)
    r1 = repo.registrar(RegistroAuditoria("e1", ahora, "AUTH", "A1", "EXITO", metadatos={"k": "v1"}))
    r2 = repo.registrar(RegistroAuditoria("e2", ahora + timedelta(seconds=1), "AUTH", "A2", "EXITO"))
    r3 = repo.registrar(RegistroAuditoria("e3", ahora + timedelta(seconds=2), "AUTH", "A3", "EXITO"))

    assert (r1.secuencia, r2.secuencia, r3.secuencia) == (1, 2, 3)
    assert r1.hash_anterior == HASH_GENESIS
    assert r2.hash_anterior == r1.hash_registro
    assert r3.hash_anterior == r2.hash_registro
    res = repo.verificar_integridad()
    assert res.valido is True and res.total_verificados == 3 and res.registros_legado == 0

    # Alteración directa en BD sobre el registro intermedio e2
    fila_e2 = db_session.query(AuditLogModel).filter_by(id="e2").one()
    fila_e2.accion = "ALTERADA"
    db_session.commit()
    res_alt = repo.verificar_integridad()
    assert res_alt.valido is False
    assert any("hash_alterado:e2" in e for e in res_alt.errores)

    # Borrado directo del registro intermedio e2: e3 queda con enlace roto y salto de secuencia
    db_session.delete(fila_e2)
    db_session.commit()
    res_del = repo.verificar_integridad()
    assert res_del.valido is False
    assert any("enlace_roto:e3" in e for e in res_del.errores)
    assert any("salto_secuencia:e3" in e for e in res_del.errores)


def test_compatibilidad_filas_historicas_legado_y_bloqueo_update_delete(db_session: Session):
    from src.domain.auditoria.services import HASH_GENESIS
    from src.infrastructure.sqlalchemy.models import AuditLogModel

    ahora = datetime.now(timezone.utc)
    # Fila histórica previa a la migración #349 (sin secuencia ni hashes)
    db_session.add(
        AuditLogModel(
            id="legado-1",
            registrado_en=ahora - timedelta(days=10),
            categoria="AUTH",
            accion="OLD_LOGIN",
            resultado="EXITO",
        )
    )
    db_session.commit()

    repo = MySQLAuditoriaRepository(db_session)
    nuevo = repo.registrar(RegistroAuditoria("nuevo-1", ahora, "AUTH", "NEW_LOGIN", "EXITO"))
    assert nuevo.secuencia == 1
    assert nuevo.hash_anterior == HASH_GENESIS

    res = repo.verificar_integridad()
    assert res.valido is True
    assert res.registros_legado == 1
    assert res.total_verificados == 1

    with pytest.raises(NotImplementedError):
        repo.update()
    with pytest.raises(NotImplementedError):
        repo.delete()
