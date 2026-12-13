"""tests/unit/test_verify_dco.py — Pruebas unitarias para la verificación de DCO (Signed-off-by)."""

from unittest.mock import patch

from scripts.verify_dco import validar_mensaje_dco, verificar_rango_commits


def test_validar_mensaje_dco_acepta_formato_valido():
    msg = "feat(api): agregar endpoint\n\nSigned-off-by: Ana Perez <ana@example.com>\n"
    assert validar_mensaje_dco(msg) is True


def test_validar_mensaje_dco_rechaza_sin_firma_o_invalido():
    assert validar_mensaje_dco("feat(api): sin firma\n") is False
    assert validar_mensaje_dco("Signed-off-by: SinEmail\n") is False


def test_verificar_rango_commits_reporta_commit_sin_dco():
    def _fake_git(cmd, text=True):
        if "rev-list" in cmd:
            return "aaaa1111aaaa1111\nbbbb2222bbbb2222\n"
        if "aaaa1111aaaa1111" in cmd:
            return "feat: con firma\n\nSigned-off-by: Dev <dev@example.com>\n"
        return "fix: sin firma\n"

    with patch("scripts.verify_dco.subprocess.check_output", side_effect=_fake_git):
        errores = verificar_rango_commits("origin/develop", "HEAD")

    assert len(errores) == 1
    assert "bbbb2222" in errores[0]
