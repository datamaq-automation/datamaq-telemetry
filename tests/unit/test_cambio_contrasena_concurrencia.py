"""tests/unit/test_cambio_contrasena_concurrencia.py — Test de concurrencia y atomicidad para OTP."""

import concurrent.futures
import os
import tempfile
from datetime import datetime, timedelta, timezone

from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from src.infrastructure.sqlalchemy.models import Base
from src.infrastructure.sqlalchemy.repositories.cambio_contrasena_repository import (
    MySQLCambioContrasenaRepository,
)

AHORA = datetime(2026, 11, 9, 12, 0, tzinfo=timezone.utc)


def _crear_engine_wal():
    f = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    db_path = f.name
    f.close()
    engine = create_engine(f"sqlite:///{db_path}", connect_args={"timeout": 30})
    with engine.connect() as conn:
        conn.execute(text("PRAGMA journal_mode=WAL;"))
        conn.commit()
    Base.metadata.create_all(bind=engine)
    return engine, db_path


def test_registrar_intento_fallido_concurrente():
    engine, db_path = _crear_engine_wal()
    try:
        session_factory = sessionmaker(bind=engine)

        init_session = session_factory()
        repo_init = MySQLCambioContrasenaRepository(init_session)
        val = repo_init.crear_validacion("u-conc-1", "hash-dummy", AHORA + timedelta(minutes=15), AHORA)
        init_session.close()

        total_threads = 5

        def registrar_fallo():
            session = session_factory()
            try:
                repo = MySQLCambioContrasenaRepository(session)
                return repo.registrar_intento_fallido(val.id)
            finally:
                session.close()

        with concurrent.futures.ThreadPoolExecutor(max_workers=total_threads) as executor:
            futures = [executor.submit(registrar_fallo) for _ in range(total_threads)]
            resultados = [f.result() for f in concurrent.futures.as_completed(futures)]

        assert len(resultados) == total_threads

        verif_session = session_factory()
        repo_verif = MySQLCambioContrasenaRepository(verif_session)
        nuevo = repo_verif.registrar_intento_fallido(val.id)
        assert nuevo == total_threads + 1
        verif_session.close()
    finally:
        engine.dispose()
        if os.path.exists(db_path):
            os.remove(db_path)


def test_consumir_concurrente_idempotente():
    engine, db_path = _crear_engine_wal()
    try:
        session_factory = sessionmaker(bind=engine)

        init_session = session_factory()
        repo_init = MySQLCambioContrasenaRepository(init_session)
        val = repo_init.crear_validacion("u-conc-2", "hash-dummy-2", AHORA + timedelta(minutes=15), AHORA)
        init_session.close()

        total_threads = 4

        def ejecutar_consumir():
            session = session_factory()
            try:
                repo = MySQLCambioContrasenaRepository(session)
                repo.consumir(val.id, AHORA)
                return True
            finally:
                session.close()

        with concurrent.futures.ThreadPoolExecutor(max_workers=total_threads) as executor:
            futures = [executor.submit(ejecutar_consumir) for _ in range(total_threads)]
            for f in concurrent.futures.as_completed(futures):
                assert f.result() is True

        verif_session = session_factory()
        repo_verif = MySQLCambioContrasenaRepository(verif_session)
        vigente = repo_verif.obtener_vigente("u-conc-2", AHORA)
        assert vigente is None
        verif_session.close()
    finally:
        engine.dispose()
        if os.path.exists(db_path):
            os.remove(db_path)
