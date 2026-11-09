"""tests/unit/test_totp_anti_replay.py — Tests para prevención de replay attack en TOTP."""

import pyotp
import pytest

from src.application.dtos.auth_dto import Activar2FARequestDTO, Verificar2FARequestDTO
from src.application.use_cases.gestionar_2fa import Activar2FAUseCase, Verificar2FAUseCase
from src.domain.auth.entities import UsuarioAuth
from src.domain.auth.exceptions import Codigo2FAInvalidoError
from src.infrastructure.auth.totp_service import PyOtpService


class InMemoryUsuariosRepo:
    def __init__(self, usuario: UsuarioAuth):
        self.usuarios = {usuario.id: usuario, usuario.usuario: usuario}

    def obtener_por_usuario(self, usuario: str) -> UsuarioAuth | None:
        return self.usuarios.get(usuario)

    def obtener_por_id(self, usuario_id: str) -> UsuarioAuth | None:
        return self.usuarios.get(usuario_id)

    def guardar(self, usuario: UsuarioAuth) -> UsuarioAuth:
        self.usuarios[usuario.id] = usuario
        self.usuarios[usuario.usuario] = usuario
        return usuario


class DummyTokenService:
    def generar_mfa(self, usuario_id: str, usuario: str, expira_en) -> str:
        return "mfa-token-ok"

    def verificar_mfa(self, token: str) -> dict[str, str] | None:
        if token == "mfa-token-ok":
            return {"usuario": "admin", "sub": "u-1"}
        return None

    def generar(self, usuario_id, usuario, expira_en, rol="operador", organizacion_id=None, scope=None, client_id=None):
        return "jwt-session-token"


class DummyCifradorService:
    def cifrar(self, texto_plano: str) -> str:
        return f"enc:{texto_plano}"

    def descifrar(self, texto_cifrado: str) -> str:
        return texto_cifrado.replace("enc:", "")


def test_totp_service_verificar_con_ventana():
    service = PyOtpService()
    secreto = service.generar_secreto()
    totp = pyotp.TOTP(secreto)
    codigo = totp.now()

    valido, ventana = service.verificar_codigo_con_ventana(secreto, codigo)
    assert valido is True
    assert ventana is not None

    invalido, ventana_invalida = service.verificar_codigo_con_ventana(secreto, "000000")
    assert invalido is False
    assert ventana_invalida is None


def test_verificar_2fa_bloquea_replay_del_mismo_codigo():
    secreto = pyotp.random_base32()
    usuario = UsuarioAuth(
        id="u-1",
        usuario="admin",
        hash_contrasena="hash-123",
        esta_activo=True,
        totp_enabled=True,
        totp_secret=f"enc:{secreto}",
    )
    repo = InMemoryUsuariosRepo(usuario)
    token_service = DummyTokenService()
    totp_service = PyOtpService()
    cifrador = DummyCifradorService()

    use_case = Verificar2FAUseCase(
        repo_usuarios=repo,
        token_service=token_service,
        totp_service=totp_service,
        cifrador_service=cifrador,
        minutos_validez=60,
    )

    totp = pyotp.TOTP(secreto)
    codigo_actual = totp.now()

    # Primer intento: éxito
    dto = Verificar2FARequestDTO(mfa_token="mfa-token-ok", codigo=codigo_actual)
    res1 = use_case.verificar(dto)
    assert res1.token == "jwt-session-token"

    # El usuario ahora tiene registrada la última ventana consumida
    assert usuario.totp_last_window is not None

    # Segundo intento con el MISMO código (replay attack dentro de los 30s): debe ser rechazado
    with pytest.raises(Codigo2FAInvalidoError) as exc_info:
        use_case.verificar(dto)
    assert "ya utilizado" in str(exc_info.value)


def test_activar_2fa_registra_ventana_y_previene_replay_inmediato():
    secreto = pyotp.random_base32()
    usuario = UsuarioAuth(
        id="u-1",
        usuario="admin",
        hash_contrasena="hash-123",
        esta_activo=True,
        totp_enabled=False,
    )
    repo = InMemoryUsuariosRepo(usuario)
    token_service = DummyTokenService()
    totp_service = PyOtpService()
    cifrador = DummyCifradorService()

    activar_uc = Activar2FAUseCase(
        repo_usuarios=repo,
        totp_service=totp_service,
        cifrador_service=cifrador,
    )
    totp = pyotp.TOTP(secreto)
    codigo = totp.now()

    dto_activar = Activar2FARequestDTO(secret=secreto, codigo=codigo, backup_codes=["b1", "b2"])
    activar_uc.ejecutar("admin", dto_activar)

    assert usuario.totp_enabled is True
    assert usuario.totp_last_window is not None

    # Si se intenta hacer login inmediatamente con el mismo código usado en la activación: rechazo
    verificar_uc = Verificar2FAUseCase(
        repo_usuarios=repo,
        token_service=token_service,
        totp_service=totp_service,
        cifrador_service=cifrador,
        minutos_validez=60,
    )
    dto_verificar = Verificar2FARequestDTO(mfa_token="mfa-token-ok", codigo=codigo)
    with pytest.raises(Codigo2FAInvalidoError) as exc:
        verificar_uc.verificar(dto_verificar)
    assert "ya utilizado" in str(exc.value)
