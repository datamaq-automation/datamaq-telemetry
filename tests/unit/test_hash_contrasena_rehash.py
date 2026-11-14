"""tests/unit/test_hash_contrasena_rehash.py — R12: scrypt N=2^15, r=8, p=3 y rehash de hashes viejos al login.

El rehash es sin migración forzada: un hash con parámetros viejos verifica igual y, tras un login correcto, se
reescribe con los parámetros actuales. Con contraseña incorrecta, o con un hash ya actual, no se escribe nada.
"""

import base64
import hashlib
from unittest.mock import MagicMock

import pytest

from src.application.dtos.auth_dto import LoginRequestDTO
from src.application.use_cases.autenticar_usuario import AutenticarUsuarioUseCase
from src.domain.auth.entities import UsuarioAuth
from src.domain.auth.exceptions import CredencialesInvalidasError
from src.domain.auth.services import HashContrasenaService

USUARIO = "operador@planta.local"


def _hash_con_parametros(contrasena: str, n: int, r: int, p: int) -> str:
    """Hash en el formato de HashContrasenaService con parámetros arbitrarios (simula hashes viejos)."""
    salt = b"0123456789abcdef"
    digest = hashlib.scrypt(
        contrasena.encode("utf-8"),
        salt=salt,
        n=n,
        r=r,
        p=p,
        dklen=HashContrasenaService.DIGEST_BYTES,
        maxmem=HashContrasenaService.MAXMEM_BYTES,
    )
    return "$".join(
        (
            "scrypt",
            str(n),
            str(r),
            str(p),
            base64.b64encode(salt).decode("ascii"),
            base64.b64encode(digest).decode("ascii"),
        )
    )


def _caso_de_uso(hash_almacenado: str) -> tuple[AutenticarUsuarioUseCase, MagicMock]:
    usuario = UsuarioAuth(id="usuario-1", usuario=USUARIO, hash_contrasena=hash_almacenado, esta_activo=True)
    repo = MagicMock()
    repo.obtener_por_usuario.return_value = usuario
    token_service = MagicMock()
    token_service.generar.return_value = "token-usuario-1"
    caso = AutenticarUsuarioUseCase(
        repo_usuarios=repo,
        hash_service=HashContrasenaService(),
        token_service=token_service,
        minutos_validez=480,
    )
    return caso, repo


def test_hash_nuevo_usa_los_parametros_actuales():
    hash_nuevo = HashContrasenaService.generar_hash("secreto123")

    assert hash_nuevo.split("$")[1:4] == [str(2**15), "8", "3"]
    assert HashContrasenaService.verificar("secreto123", hash_nuevo) is True
    assert HashContrasenaService.necesita_rehash(hash_nuevo) is False


def test_hash_con_parametros_viejos_verifica_y_necesita_rehash():
    viejo = _hash_con_parametros("secreto123", 2**14, 8, 1)

    assert HashContrasenaService.verificar("secreto123", viejo) is True
    assert HashContrasenaService.necesita_rehash(viejo) is True


def test_hash_malformado_no_se_rehashea():
    assert HashContrasenaService.necesita_rehash("basura") is False


def test_login_con_hash_viejo_lo_reescribe_con_parametros_actuales():
    viejo = _hash_con_parametros("secreto123", 2**14, 8, 1)
    caso, repo = _caso_de_uso(viejo)

    caso.login(LoginRequestDTO(usuario=USUARIO, contrasena="secreto123"))

    repo.guardar.assert_called_once()
    nuevo = repo.guardar.call_args.args[0].hash_contrasena
    assert nuevo != viejo
    assert HashContrasenaService.necesita_rehash(nuevo) is False
    assert HashContrasenaService.verificar("secreto123", nuevo) is True


def test_login_con_hash_actual_no_escribe_nada():
    caso, repo = _caso_de_uso(HashContrasenaService.generar_hash("secreto123"))

    caso.login(LoginRequestDTO(usuario=USUARIO, contrasena="secreto123"))

    repo.guardar.assert_not_called()


def test_contrasena_incorrecta_con_hash_viejo_no_reescribe():
    caso, repo = _caso_de_uso(_hash_con_parametros("secreto123", 2**14, 8, 1))

    with pytest.raises(CredencialesInvalidasError):
        caso.login(LoginRequestDTO(usuario=USUARIO, contrasena="incorrecta"))

    repo.guardar.assert_not_called()


def test_fallo_al_guardar_el_rehash_no_bloquea_el_login():
    caso, repo = _caso_de_uso(_hash_con_parametros("secreto123", 2**14, 8, 1))
    repo.guardar.side_effect = RuntimeError("base no disponible")

    respuesta = caso.login(LoginRequestDTO(usuario=USUARIO, contrasena="secreto123"))

    assert respuesta.token == "token-usuario-1"
