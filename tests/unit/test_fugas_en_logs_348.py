"""tests/unit/test_fugas_en_logs_348.py — Parámetros SQL y correos no llegan a los logs (#348)."""

import smtplib
from types import SimpleNamespace

import pytest
import structlog
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from src.infrastructure.auth.email_service import SmtpEmailService
from src.infrastructure.sqlalchemy import database

CORREO = "ana.perez@ejemplo.com"


def test_errores_de_sql_no_incluyen_los_parametros(monkeypatch, tmp_path):
    ajustes = SimpleNamespace(database_url=f"sqlite:///{tmp_path}/x.db", DB_POOL_SIZE=1, DB_MAX_OVERFLOW=0)
    monkeypatch.setattr(database, "get_settings", lambda: ajustes)
    database.get_engine.cache_clear()
    try:
        with pytest.raises(SQLAlchemyError) as fallo, database.get_engine().connect() as conexion:
            conexion.execute(text("INSERT INTO no_existe (hash) VALUES (:hash)"), {"hash": "$2b$12$HashDePrueba"})
    finally:
        database.get_engine.cache_clear()

    assert "HashDePrueba" not in str(fallo.value)
    assert "no_existe" in str(fallo.value)


class _SmtpRechaza:
    def __init__(self, *_a, **_k):
        raise smtplib.SMTPRecipientsRefused({CORREO: (550, b"no existe")})


class _SmtpAcepta:
    def __init__(self, *_a, **_k): ...

    def __enter__(self):
        return self

    def __exit__(self, *_a):
        return False

    def ehlo(self, *_a): ...

    def send_message(self, *_a): ...


@pytest.mark.parametrize(
    ("app_env", "smtp", "enviado"),
    [("production", _SmtpAcepta, True), ("production", _SmtpRechaza, False), ("test", _SmtpRechaza, True)],
)
def test_el_correo_del_destinatario_se_enmascara(monkeypatch, app_env, smtp, enviado):
    monkeypatch.setattr(smtplib, "SMTP", smtp)
    servicio = SmtpEmailService(app_env=app_env, use_tls=False)

    with structlog.testing.capture_logs() as registros:
        assert servicio.enviar_email_recuperacion(CORREO, "https://ejemplo.com/r") is enviado

    assert registros
    assert CORREO not in str(registros)
    assert not any(r.get("exc_info") for r in registros)  # el traceback repetiría la dirección
    assert "a***@ejemplo.com" in str(registros)
