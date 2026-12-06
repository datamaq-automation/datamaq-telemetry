"""tests/unit/test_tokens_mcp_repository.py — Repositorio SQLAlchemy de tokens PAT para MCP."""

from collections.abc import Iterator
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from src.domain.auth.entities import TokenAccesoPersonal
from src.infrastructure.sqlalchemy.models import UserModel
from src.infrastructure.sqlalchemy.repositories.tokens_mcp_repository import (
    MySQLTokensMcpRepository,
)
from tests.helpers.esquema import crear_esquema

USUARIO_1 = "usr-pat-1"
USUARIO_2 = "usr-pat-2"


@pytest.fixture()
def db() -> Iterator[Session]:
    engine = create_engine("sqlite://")
    crear_esquema(engine)
    session = sessionmaker(bind=engine)()
    session.add(UserModel(id=USUARIO_1, username="operador_pat_1", password_hash="hash1"))
    session.add(UserModel(id=USUARIO_2, username="operador_pat_2", password_hash="hash2"))
    session.commit()
    try:
        yield session
    finally:
        session.close()


def test_guardar_y_obtener_token_mcp(db: Session) -> None:
    repo = MySQLTokensMcpRepository(db)
    ahora = datetime(2026, 11, 9, 12, 0, 0, tzinfo=timezone.utc)
    token = TokenAccesoPersonal(
        id="tok-1",
        usuario_id=USUARIO_1,
        nombre="Claude Desktop",
        prefijo="dmk_live_a1b2c3d4",
        token_hash="hash_sha256_12345",
        scope="mcp:read",
        creado_en=ahora,
    )
    guardado = repo.guardar(token)
    assert guardado.id == "tok-1"
    assert guardado.nombre == "Claude Desktop"

    obtenido = repo.obtener_por_id("tok-1")
    assert obtenido is not None
    assert obtenido.id == "tok-1"
    assert obtenido.usuario_id == USUARIO_1
    assert obtenido.prefijo == "dmk_live_a1b2c3d4"


def test_buscar_por_prefijo_y_hash(db: Session) -> None:
    repo = MySQLTokensMcpRepository(db)
    token = TokenAccesoPersonal(
        id="tok-2",
        usuario_id=USUARIO_1,
        nombre="Claude Code CLI",
        prefijo="dmk_live_98765432",
        token_hash="hash_super_secreto",
        scope="mcp:read",
    )
    repo.guardar(token)

    hallado = repo.buscar_por_prefijo_y_hash("dmk_live_98765432", "hash_super_secreto")
    assert hallado is not None
    assert hallado.id == "tok-2"

    no_hallado = repo.buscar_por_prefijo_y_hash("dmk_live_98765432", "hash_incorrecto")
    assert no_hallado is None


def test_listar_por_usuario_y_excluir_revocados(db: Session) -> None:
    repo = MySQLTokensMcpRepository(db)
    ahora = datetime.now(timezone.utc)
    t1 = TokenAccesoPersonal(
        id="tok-act-1",
        usuario_id=USUARIO_1,
        nombre="Token 1",
        prefijo="dmk_live_11111111",
        token_hash="h1",
        creado_en=ahora - timedelta(hours=2),
    )
    t2 = TokenAccesoPersonal(
        id="tok-act-2",
        usuario_id=USUARIO_1,
        nombre="Token 2",
        prefijo="dmk_live_22222222",
        token_hash="h2",
        creado_en=ahora - timedelta(hours=1),
    )
    t3 = TokenAccesoPersonal(
        id="tok-rev-3",
        usuario_id=USUARIO_1,
        nombre="Token Revocado",
        prefijo="dmk_live_33333333",
        token_hash="h3",
        revocado_en=ahora,
    )
    t_otro = TokenAccesoPersonal(
        id="tok-otro-4",
        usuario_id=USUARIO_2,
        nombre="Token Usuario 2",
        prefijo="dmk_live_44444444",
        token_hash="h4",
    )

    repo.guardar(t1)
    repo.guardar(t2)
    repo.guardar(t3)
    repo.guardar(t_otro)

    lista_u1 = repo.listar_por_usuario(USUARIO_1)
    assert len(lista_u1) == 2
    assert lista_u1[0].id == "tok-act-2"  # Más reciente primero
    assert lista_u1[1].id == "tok-act-1"

    lista_u2 = repo.listar_por_usuario(USUARIO_2)
    assert len(lista_u2) == 1
    assert lista_u2[0].id == "tok-otro-4"


def test_actualizar_token_mcp(db: Session) -> None:
    repo = MySQLTokensMcpRepository(db)
    token = TokenAccesoPersonal(
        id="tok-upd",
        usuario_id=USUARIO_1,
        nombre="Token Original",
        prefijo="dmk_live_55555555",
        token_hash="h5",
    )
    repo.guardar(token)

    ahora = datetime.now(timezone.utc)
    token.nombre = "Token Renombrado"
    token.registrar_uso(ahora)
    token.revocar(ahora)

    repo.actualizar(token)

    re_obtenido = repo.obtener_por_id("tok-upd")
    assert re_obtenido is not None
    assert re_obtenido.nombre == "Token Renombrado"
    assert re_obtenido.ultimo_uso_en == ahora
    assert re_obtenido.revocado_en == ahora
