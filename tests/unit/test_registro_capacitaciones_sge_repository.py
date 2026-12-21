"""tests/unit/test_registro_capacitaciones_sge_repository.py — Persistencia SQLAlchemy de capacitaciones SGE (#269)."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from src.domain.sge.entities import RegistroCapacitacionSge
from src.infrastructure.fastapi.routes import sge_router
from src.infrastructure.sqlalchemy.models_sge import RegistroCapacitacionSgeModel
from src.infrastructure.sqlalchemy.repositories.registro_capacitaciones_sge_repository import (
    MySQLRegistroCapacitacionesSgeRepository,
)


@pytest.fixture
def session_factory_capacitaciones():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    RegistroCapacitacionSgeModel.__table__.create(bind=engine)
    factory = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    try:
        yield factory
    finally:
        engine.dispose()


def test_capacitaciones_persisten_entre_instancias_y_aislan_por_organizacion(session_factory_capacitaciones) -> None:
    sesion_1 = session_factory_capacitaciones()
    repo_1 = MySQLRegistroCapacitacionesSgeRepository(sesion_1)
    repo_1.registrar(
        RegistroCapacitacionSge(
            id="cap-1",
            usuario_id="usr-1",
            articulo_id="it-en-03",
            rol_usuario="operador",
            fecha_completado=datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc),
            version_doc="1.0",
            comentarios="Leído y comprendido",
            organizacion_id="org-alfa",
        )
    )
    repo_1.registrar(
        RegistroCapacitacionSge(
            id="cap-2",
            usuario_id="usr-2",
            articulo_id="it-en-03",
            rol_usuario="operador",
            fecha_completado=datetime(2026, 12, 20, 13, 0, tzinfo=timezone.utc),
            version_doc="1.0",
            organizacion_id="org-beta",
        )
    )
    sesion_1.close()

    # Nueva sesión y nueva instancia de repositorio (simula reinicio de proceso)
    sesion_2 = session_factory_capacitaciones()
    repo_2 = MySQLRegistroCapacitacionesSgeRepository(sesion_2)

    de_usr_1 = repo_2.listar_por_usuario("usr-1")
    assert len(de_usr_1) == 1
    assert de_usr_1[0].organizacion_id == "org-alfa"
    assert de_usr_1[0].comentarios == "Leído y comprendido"

    encontrado = repo_2.obtener_por_usuario_y_articulo("usr-1", "it-en-03")
    assert encontrado is not None
    assert encontrado.id == "cap-1"

    por_alfa = repo_2.listar_por_organizacion("org-alfa")
    assert [r.id for r in por_alfa] == ["cap-1"]

    por_beta = repo_2.listar_por_organizacion("org-beta")
    assert [r.id for r in por_beta] == ["cap-2"]

    assert len(repo_2.listar_todos()) == 2
    sesion_2.close()


def test_sge_router_ya_no_usa_singleton_en_memoria_para_capacitaciones() -> None:
    assert not hasattr(sge_router, "_repositorio_capacitaciones_singleton")
    sesion_dummy = sessionmaker()()
    repo = sge_router.get_registro_capacitaciones_repository(db=sesion_dummy)
    assert isinstance(repo, MySQLRegistroCapacitacionesSgeRepository)
    sesion_dummy.close()
