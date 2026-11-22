"""tests/unit/test_importar_intervalos_repositorio.py — Reemplazo de ventana NILM en SQLite (base de test del repo)."""

from collections.abc import Iterator
from datetime import datetime, timezone
from itertools import count

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from src.domain.cargas.entities import IntervaloActividadCarga
from src.domain.cargas.value_objects import OrigenClasificacionCarga
from src.infrastructure.sqlalchemy.models import Base
from src.infrastructure.sqlalchemy.models_cargas import LoadActivityIntervalModel
from src.infrastructure.sqlalchemy.repositories.intervalos_repository import MySQLIntervalosActividadRepository

MEDIDOR = "a01b1642-ed29-4c3e-a793-f57de09504f8"
DESDE = datetime(2026, 11, 21, 3, 0, tzinfo=timezone.utc)
HASTA = datetime(2026, 11, 22, 3, 0, tzinfo=timezone.utc)
_PK = count(1)


def _asignar_pk(session: Session, flush_context, instances) -> None:
    """SQLite no autoincrementa PKs BigInteger; MySQL sí. Limitación del motor de test."""
    for obj in session.new:
        if isinstance(obj, LoadActivityIntervalModel) and obj.id is None:
            obj.id = next(_PK)


@pytest.fixture()
def db() -> Iterator[Session]:
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    event.listen(session, "before_flush", _asignar_pk)
    try:
        yield session
    finally:
        session.close()


def _hora(h: int, m: int = 0, dia: int = 21) -> datetime:
    return datetime(2026, 11, dia, h, m, tzinfo=timezone.utc)


def _intervalo(inicio: datetime, fin: datetime, origen=OrigenClasificacionCarga.INFERIDA, carga="carga-1", **extra):
    return IntervaloActividadCarga(
        id=None,
        dispositivo_id=MEDIDOR,
        inicio_at=inicio,
        fin_at=fin,
        carga_id=carga,
        potencia_media_w=1200.0,
        origen=origen,
        **extra,
    )


def _filas(db: Session) -> list[LoadActivityIntervalModel]:
    return db.query(LoadActivityIntervalModel).order_by(LoadActivityIntervalModel.start_at).all()


def test_origen_inferida_se_guarda_y_se_lee_de_vuelta(db: Session) -> None:
    repo = MySQLIntervalosActividadRepository(db)

    repo.reemplazar_ventana(MEDIDOR, DESDE, HASTA, [_intervalo(_hora(10), _hora(10, 30))], hasta_exclusivo=True)

    (leido,) = repo.listar_por_dispositivo(MEDIDOR, DESDE, HASTA)
    assert leido.origen == OrigenClasificacionCarga.INFERIDA


def test_reimportar_la_misma_ventana_es_idempotente(db: Session) -> None:
    repo = MySQLIntervalosActividadRepository(db)
    lote = [_intervalo(_hora(10), _hora(10, 30)), _intervalo(_hora(12), _hora(12, 15), carga="carga-2")]

    repo.reemplazar_ventana(MEDIDOR, DESDE, HASTA, lote, hasta_exclusivo=True)
    repo.reemplazar_ventana(MEDIDOR, DESDE, HASTA, lote, hasta_exclusivo=True)

    assert len(_filas(db)) == 2


def test_no_pisa_las_correcciones_humanas_de_la_ventana(db: Session) -> None:
    repo = MySQLIntervalosActividadRepository(db)
    corregido = _intervalo(
        _hora(10),
        _hora(10, 30),
        origen=OrigenClasificacionCarga.CORRECCION_HUMANA,
        carga="carga-humana",
        corregido_por_usuario_id="usuario-1",
        corregido_at=_hora(9),
    )
    repo.guardar(corregido)

    escritos = repo.reemplazar_ventana(
        MEDIDOR,
        DESDE,
        HASTA,
        [_intervalo(_hora(10), _hora(10, 30), carga="carga-maquina"), _intervalo(_hora(14), _hora(14, 20))],
        hasta_exclusivo=True,
    )

    filas = _filas(db)
    assert escritos == 1
    assert [(f.load_id, f.origin) for f in filas] == [
        ("carga-humana", "CORRECCION_HUMANA"),
        ("carga-1", "INFERIDA"),
    ]


def test_ventana_semiabierta_no_toca_lo_que_empieza_en_el_cierre(db: Session) -> None:
    repo = MySQLIntervalosActividadRepository(db)
    repo.guardar(_intervalo(HASTA, _hora(3, 30, dia=22), carga="siguiente-dia"))

    repo.reemplazar_ventana(MEDIDOR, DESDE, HASTA, [_intervalo(_hora(10), _hora(10, 30))], hasta_exclusivo=True)

    filas = _filas(db)
    assert {f.load_id for f in filas} == {"carga-1", "siguiente-dia"}


def test_ventana_cerrada_por_defecto_sigue_comportandose_como_antes(db: Session) -> None:
    repo = MySQLIntervalosActividadRepository(db)
    repo.guardar(_intervalo(HASTA, _hora(3, 30, dia=22), carga="en-el-borde"))

    repo.reemplazar_ventana(MEDIDOR, DESDE, HASTA, [])

    assert _filas(db) == []


def test_ventana_repetida_en_el_lote_revierte_y_deja_la_anterior_intacta(db: Session) -> None:
    repo = MySQLIntervalosActividadRepository(db)
    repo.guardar(_intervalo(_hora(8), _hora(8, 30), carga="previa"))
    repetido = [_intervalo(_hora(10), _hora(10, 30)), _intervalo(_hora(10), _hora(10, 30), carga="duplicada")]

    with pytest.raises(IntegrityError):
        repo.reemplazar_ventana(MEDIDOR, DESDE, HASTA, repetido, hasta_exclusivo=True)

    db.rollback()
    assert [f.load_id for f in _filas(db)] == ["previa"]
