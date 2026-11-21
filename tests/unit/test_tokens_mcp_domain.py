"""tests/unit/test_tokens_mcp_domain.py — Pruebas unitarias de dominio para TokenAccesoPersonal."""

from datetime import datetime, timedelta, timezone

from src.domain.auth.entities import TokenAccesoPersonal


def test_token_acceso_personal_vigencia_activa() -> None:
    ahora = datetime(2026, 11, 9, 12, 0, 0, tzinfo=timezone.utc)
    token = TokenAccesoPersonal(
        id="tok-1",
        usuario_id="usr-1",
        nombre="Claude Desktop",
        prefijo="dmk_live_a1b2",
        token_hash="hash123",
        expira_en=ahora + timedelta(days=30),
        creado_en=ahora,
    )
    assert token.esta_vigente(ahora) is True
    assert token.esta_vigente(ahora + timedelta(days=10)) is True


def test_token_acceso_personal_revocado() -> None:
    ahora = datetime(2026, 11, 9, 12, 0, 0, tzinfo=timezone.utc)
    token = TokenAccesoPersonal(
        id="tok-1",
        usuario_id="usr-1",
        nombre="Claude Desktop",
        prefijo="dmk_live_a1b2",
        token_hash="hash123",
        expira_en=ahora + timedelta(days=30),
        creado_en=ahora,
    )
    token.revocar(ahora + timedelta(hours=1))
    assert token.revocado_en == ahora + timedelta(hours=1)
    assert token.esta_vigente(ahora) is False


def test_token_acceso_personal_expirado() -> None:
    ahora = datetime(2026, 11, 9, 12, 0, 0, tzinfo=timezone.utc)
    token = TokenAccesoPersonal(
        id="tok-1",
        usuario_id="usr-1",
        nombre="Claude Desktop",
        prefijo="dmk_live_a1b2",
        token_hash="hash123",
        expira_en=ahora - timedelta(seconds=1),
        creado_en=ahora - timedelta(days=1),
    )
    assert token.esta_vigente(ahora) is False


def test_token_acceso_personal_registrar_uso() -> None:
    ahora = datetime(2026, 11, 9, 12, 0, 0, tzinfo=timezone.utc)
    token = TokenAccesoPersonal(
        id="tok-1",
        usuario_id="usr-1",
        nombre="Claude Desktop",
        prefijo="dmk_live_a1b2",
        token_hash="hash123",
        creado_en=ahora,
    )
    assert token.ultimo_uso_en is None
    token.registrar_uso(ahora)
    assert token.ultimo_uso_en == ahora


def test_token_acceso_personal_sin_expiracion_rechazado_bajo_iso27001() -> None:
    token = TokenAccesoPersonal(
        id="tok-2",
        usuario_id="usr-2",
        nombre="Token Infinito",
        prefijo="dmk_live_c3d4",
        token_hash="hash456",
        expira_en=None,
    )
    # Control A.8.24 / A.5.15: sin expiración explícita no es válido
    assert token.esta_vigente() is False
    token.revocar()
    assert token.esta_vigente() is False
