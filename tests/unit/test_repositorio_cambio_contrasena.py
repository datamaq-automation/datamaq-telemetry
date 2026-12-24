"""tests/unit/test_repositorio_cambio_contrasena.py.

Repositorio SQLAlchemy de cambio de contraseña sobre SQLite en memoria."""

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from src.infrastructure.sqlalchemy.models import (
    AuditoriaChangeContraseniaModel,
    CambioContraseniaValidacionModel,
    UserModel,
)
from src.infrastructure.sqlalchemy.repositories.cambio_contrasena_repository import (
    MySQLCambioContrasenaRepository,
)
from tests.helpers.esquema import crear_esquema

AHORA = datetime(2026, 10, 8, 12, 0, tzinfo=timezone.utc)


@pytest.fixture()
def db() -> Session:
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    crear_esquema(engine)
    session = sessionmaker(bind=engine)()
    session.add(UserModel(id="u-1", username="operador@example.com", password_hash="x", role="operador"))
    session.commit()
    yield session
    session.close()


@pytest.fixture()
def repo(db: Session) -> MySQLCambioContrasenaRepository:
    return MySQLCambioContrasenaRepository(db)


def test_crear_guarda_hash_y_no_el_codigo(repo, db):
    repo.crear_validacion("u-1", "a" * 64, AHORA + timedelta(minutes=10), AHORA)
    fila = db.query(CambioContraseniaValidacionModel).one()
    assert fila.codigo_hash == "a" * 64
    assert fila.intentos_fallidos == 0


def test_obtener_vigente_devuelve_la_mas_reciente_y_no_expirada(repo):
    repo.crear_validacion("u-1", "a" * 64, AHORA + timedelta(minutes=10), AHORA - timedelta(minutes=5))
    nueva = repo.crear_validacion("u-1", "b" * 64, AHORA + timedelta(minutes=10), AHORA)
    vigente = repo.obtener_vigente("u-1", AHORA)
    assert vigente is not None and vigente.id == nueva.id


def test_obtener_vigente_ignora_expiradas_y_consumidas(repo):
    expirada = repo.crear_validacion("u-1", "a" * 64, AHORA - timedelta(seconds=1), AHORA - timedelta(minutes=11))
    assert repo.obtener_vigente("u-1", AHORA) is None
    consumida = repo.crear_validacion("u-1", "b" * 64, AHORA + timedelta(minutes=10), AHORA)
    repo.consumir(consumida.id, AHORA)
    assert repo.obtener_vigente("u-1", AHORA) is None
    assert expirada.id != consumida.id


def test_invalidar_vigentes_consume_solo_las_del_usuario(repo):
    repo.crear_validacion("u-1", "a" * 64, AHORA + timedelta(minutes=10), AHORA)
    otra = repo.crear_validacion("u-2", "b" * 64, AHORA + timedelta(minutes=10), AHORA)
    repo.invalidar_vigentes("u-1", AHORA)
    assert repo.obtener_vigente("u-1", AHORA) is None
    assert repo.obtener_vigente("u-2", AHORA).id == otra.id


def test_contar_solicitudes_respeta_la_ventana(repo):
    repo.crear_validacion("u-1", "a" * 64, AHORA, AHORA - timedelta(minutes=11))
    repo.crear_validacion("u-1", "b" * 64, AHORA, AHORA - timedelta(minutes=2))
    repo.crear_validacion("u-1", "c" * 64, AHORA, AHORA - timedelta(minutes=1))
    assert repo.contar_solicitudes_desde("u-1", AHORA - timedelta(minutes=10)) == 2


def test_registrar_intento_fallido_incrementa_y_devuelve_total(repo):
    v = repo.crear_validacion("u-1", "a" * 64, AHORA + timedelta(minutes=10), AHORA)
    assert repo.registrar_intento_fallido(v.id) == 1
    assert repo.registrar_intento_fallido(v.id) == 2


def test_registrar_intento_sobre_validacion_inexistente_falla(repo):
    with pytest.raises(ValueError):
        repo.registrar_intento_fallido(9999)


def test_auditoria_guarda_estado_ip_y_trunca_user_agent(repo, db):
    repo.registrar_auditoria("u-1", "intento_fallido", "10.0.0.1", "x" * 300, AHORA)
    fila = db.query(AuditoriaChangeContraseniaModel).one()
    assert fila.estado == "intento_fallido"
    assert fila.ip == "10.0.0.1"
    assert len(fila.user_agent) == 255


def test_contar_auditoria_filtra_por_usuario_estado_y_ventana(repo):
    repo.registrar_auditoria("u-1", "intento_fallido", "10.0.0.1", None, AHORA)
    repo.registrar_auditoria("u-1", "intento_fallido", "10.0.0.1", None, AHORA - timedelta(minutes=11))
    repo.registrar_auditoria("u-1", "cambio_exitoso", "10.0.0.1", None, AHORA)
    repo.registrar_auditoria("u-2", "intento_fallido", "10.0.0.1", None, AHORA)
    assert repo.contar_auditoria_desde("u-1", "intento_fallido", AHORA - timedelta(minutes=10)) == 1


# --- aplicar_cambio: código, contraseña, sesiones y auditoría en una sola transacción ---


def _estado(db: Session) -> tuple[str, datetime | None, datetime | None, list[str]]:
    db.expire_all()
    usuario = db.query(UserModel).filter_by(id="u-1").one()
    validacion = db.query(CambioContraseniaValidacionModel).one()
    estados = [a.estado for a in db.query(AuditoriaChangeContraseniaModel).order_by(AuditoriaChangeContraseniaModel.id)]
    return usuario.password_hash, usuario.sesiones_revocadas_antes_de, validacion.consumido_en, estados


def test_aplicar_cambio_guarda_todo_con_un_solo_commit(repo, db):
    v = repo.crear_validacion("u-1", "a" * 64, AHORA + timedelta(minutes=10), AHORA)
    commits = []
    event.listen(db, "after_commit", lambda _s: commits.append(1))

    assert repo.aplicar_cambio(v.id, "u-1", "hash-nuevo", "10.0.0.1", "ua", AHORA) is True

    assert len(commits) == 1
    hash_guardado, revocadas, consumido, estados = _estado(db)
    assert hash_guardado == "hash-nuevo"
    assert revocadas is not None and consumido is not None
    assert estados == ["codigo_validado", "cambio_exitoso"]


@pytest.mark.parametrize("tabla", [UserModel.__tablename__, AuditoriaChangeContraseniaModel.__tablename__])
def test_si_falla_un_paso_no_queda_nada_a_medias(repo, db, tabla):
    v = repo.crear_validacion("u-1", "a" * 64, AHORA + timedelta(minutes=10), AHORA)

    def fallar(_conn, _cur, sentencia, *_resto):
        if sentencia.startswith((f"UPDATE {tabla}", f"INSERT INTO {tabla}")):
            raise RuntimeError("falla simulada")

    engine = db.get_bind()
    event.listen(engine, "before_cursor_execute", fallar)
    try:
        with pytest.raises(RuntimeError, match="falla simulada"):
            repo.aplicar_cambio(v.id, "u-1", "hash-nuevo", None, None, AHORA)
    finally:
        event.remove(engine, "before_cursor_execute", fallar)

    assert _estado(db) == ("x", None, None, [])
    assert repo.obtener_vigente("u-1", AHORA) is not None  # el código sigue sirviendo


def test_un_codigo_ya_usado_no_vuelve_a_cambiar_la_contrasena(repo, db):
    v = repo.crear_validacion("u-1", "a" * 64, AHORA + timedelta(minutes=10), AHORA)
    assert repo.aplicar_cambio(v.id, "u-1", "primero", None, None, AHORA) is True
    assert repo.aplicar_cambio(v.id, "u-1", "segundo", None, None, AHORA) is False
    assert _estado(db)[0] == "primero"


def test_aplicar_cambio_no_usa_el_codigo_de_otro_usuario(repo, db):
    v = repo.crear_validacion("u-2", "a" * 64, AHORA + timedelta(minutes=10), AHORA)
    assert repo.aplicar_cambio(v.id, "u-1", "hash-nuevo", None, None, AHORA) is False
    assert _estado(db) == ("x", None, None, [])


def test_aplicar_cambio_sin_usuario_no_consume_el_codigo(repo, db):
    v = repo.crear_validacion("u-2", "a" * 64, AHORA + timedelta(minutes=10), AHORA)
    with pytest.raises(ValueError, match="inexistente"):
        repo.aplicar_cambio(v.id, "u-2", "hash-nuevo", None, None, AHORA)
    assert repo.obtener_vigente("u-2", AHORA) is not None
