"""tests/unit/test_settings_sin_valores_en_errores.py — Un error de configuración no vuelca valores.

Pydantic, al fallar la validación de `Settings`, incluye el diccionario de entrada en el mensaje y
en `errors()`: si el entorno trae un secreto, el secreto aparece en la salida. `Settings` envuelve
ese error en `ConfiguracionInvalidaError`, que nombra los campos y el motivo, nunca los valores, y se
levanta sin encadenar la excepción original.

Se construye `Settings(_env_file=None)`: el test no lee el `.env` del repo.
"""

import pytest

from src.infrastructure.settings.config import ConfiguracionInvalidaError, Settings

SECRETO_INVALIDO = "secreto-no-debe-aparecer-7f3a9c"


@pytest.fixture()
def error_de_configuracion(monkeypatch: pytest.MonkeyPatch) -> ConfiguracionInvalidaError:
    # DB_PORT es un entero: el valor "secreto" es inválido. DEFAULT_USER_PASSWORD falta a propósito.
    monkeypatch.setenv("DB_PORT", SECRETO_INVALIDO)
    monkeypatch.delenv("DEFAULT_USER_PASSWORD", raising=False)
    with pytest.raises(ConfiguracionInvalidaError) as excinfo:
        Settings(_env_file=None)
    return excinfo.value


def test_el_texto_de_la_excepcion_no_contiene_el_valor(error_de_configuracion: ConfiguracionInvalidaError) -> None:
    assert SECRETO_INVALIDO not in str(error_de_configuracion)


def test_la_representacion_de_la_excepcion_no_contiene_el_valor(
    error_de_configuracion: ConfiguracionInvalidaError,
) -> None:
    assert SECRETO_INVALIDO not in repr(error_de_configuracion)


def test_los_problemas_estructurados_no_contienen_el_valor(error_de_configuracion: ConfiguracionInvalidaError) -> None:
    assert SECRETO_INVALIDO not in repr(error_de_configuracion.problemas)


def test_el_mensaje_nombra_los_campos_con_problema(error_de_configuracion: ConfiguracionInvalidaError) -> None:
    assert "DB_PORT" in str(error_de_configuracion)


def test_validador_de_modelo_nombra_el_problema_sin_volcar_el_entorno(monkeypatch: pytest.MonkeyPatch) -> None:
    # Con todos los campos válidos, el validador de modelo corre y falla por la contraseña faltante.
    # Un secreto en otro campo (DB_HOST) no debe aparecer en el error.
    monkeypatch.setenv("DB_HOST", SECRETO_INVALIDO)
    monkeypatch.delenv("DEFAULT_USER_PASSWORD", raising=False)
    with pytest.raises(ConfiguracionInvalidaError) as excinfo:
        Settings(_env_file=None)

    assert "DEFAULT_USER_PASSWORD" in str(excinfo.value)
    assert SECRETO_INVALIDO not in str(excinfo.value)
    assert SECRETO_INVALIDO not in repr(excinfo.value.problemas)


def test_no_encadena_la_excepcion_original_con_los_valores(error_de_configuracion: ConfiguracionInvalidaError) -> None:
    assert error_de_configuracion.__context__ is None
    assert error_de_configuracion.__cause__ is None
