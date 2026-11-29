"""tests/unit/infrastructure/security/test_logging_sanitizer.py — Tests unitarios para SanitizingLoggingFilter (#348, SGSI-3)."""

import io
import logging
import statistics
import time

from src.infrastructure.security.logging_filter import (
    SanitizingLoggingFilter,
    sanitizar_objeto,
    sanitizar_texto,
)


def test_sanitizar_texto_bearer_token():
    texto = "Request Authorization: Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.e30.abcdef"
    sanitizado = sanitizar_texto(texto)
    assert "Bearer [REDACTED]" in sanitizado
    assert "eyJhbGci" not in sanitizado


def test_sanitizar_texto_jwt_independiente():
    jwt = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.dozG4m1e_some_sig"
    texto = f"El token recibido fue {jwt} en la sesion"
    sanitizado = sanitizar_texto(texto)
    assert "[JWT_REDACTED]" in sanitizado
    assert "dozG4m1e" not in sanitizado


def test_sanitizar_texto_password_y_secrets():
    texto = "Conectando con password=MiPasswordSuperSecreto y api_key='123456789abcdef'"
    sanitizado = sanitizar_texto(texto)
    assert "MiPasswordSuperSecreto" not in sanitizado
    assert "123456789abcdef" not in sanitizado
    assert "password=***" in sanitizado
    assert "api_key='***'" in sanitizado


def test_sanitizar_texto_database_url_credentials():
    url = "mysql+pymysql://admin_db:SuperPassword123@127.0.0.1:3306/datamaq"
    sanitizado = sanitizar_texto(url)
    assert "SuperPassword123" not in sanitizado
    assert "admin_db:***@127.0.0.1:3306/datamaq" in sanitizado


def test_sanitizar_texto_cuit_mascara_digitos():
    texto = "Titular CUIT: 20-34567890-8 registrado"
    sanitizado = sanitizar_texto(texto)
    assert "345678" not in sanitizado
    assert "20-34****90-8" in sanitizado


def test_sanitizar_objeto_recursivo_diccionario():
    payload = {
        "usuario": "agustin",
        "password": "clave_secreta_99",
        "detalles": {
            "api_token": "token_valioso",
            "perfil": "admin",
            "items": ["clave", "token=secreto_en_lista"],
        },
    }
    res = sanitizar_objeto(payload)
    assert res["password"] == "***"
    assert res["detalles"]["api_token"] == "***"
    assert res["usuario"] == "agustin"
    assert res["detalles"]["perfil"] == "admin"
    assert res["detalles"]["items"][1] == "token=***"


def test_sanitizar_objeto_maneja_referencia_circular():
    circular: dict[str, object] = {"nombre": "test"}
    circular["hijo"] = circular
    res = sanitizar_objeto(circular)
    assert res["nombre"] == "test"
    assert res["hijo"] == "[CIRCULAR]"


def test_sanitizing_logging_filter_en_pipeline():
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(logging.Formatter("%(levelname)s: %(message)s"))
    handler.addFilter(SanitizingLoggingFilter())

    logger = logging.getLogger("test_security_logger")
    logger.setLevel(logging.INFO)
    logger.addHandler(handler)

    try:
        # 1. Log con mensaje directo con password
        logger.info("Login fallido para user=pedro password=clave_insegura_123")
        # 2. Log con interpolación en args
        logger.info("Token de acceso: %s", "Bearer eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.abc")
        # 3. Log con diccionario estructurado en args
        logger.info("Detalle sesion: %s", {"secret": "alto_secreto", "ip": "192.168.1.5"})

        salida = stream.getvalue()
        assert "clave_insegura_123" not in salida
        assert "password=***" in salida
        assert "eyJhbGci" not in salida
        assert "Bearer [REDACTED]" in salida
        assert "alto_secreto" not in salida
        assert "'secret': '***'" in salida
        assert "192.168.1.5" in salida
    finally:
        logger.removeHandler(handler)


def test_rendimiento_filtro_menor_a_0_1_ms_por_registro():
    """Criterio del Issue #348: el filtro agrega menos de 0,1 ms por registro.

    Se mide la mediana de 5 rondas de 500 iteraciones, no una sola medición ni el mínimo: una medición única
    depende del ruido del planificador (falló con carga de la estación), y el mínimo ocultaría regresiones.
    El umbral no cambia.
    """
    filtro = SanitizingLoggingFilter()
    record = logging.LogRecord(
        name="bench",
        level=logging.INFO,
        pathname="src/main.py",
        lineno=10,
        msg="Operacion normal usuario=test password=password123 token=abcde_12345",
        args=(),
        exc_info=None,
    )

    promedios_ms = []
    for _ in range(5):
        t0 = time.perf_counter()
        for _ in range(500):
            filtro.filter(record)
        promedios_ms.append(((time.perf_counter() - t0) / 500) * 1000)

    mediana_ms = statistics.median(promedios_ms)
    assert mediana_ms < 0.1, f"Latencia excedida: mediana {mediana_ms:.4f} ms (rondas: {promedios_ms})"
