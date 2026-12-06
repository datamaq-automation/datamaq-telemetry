"""tests/unit/test_captura_banco_automate.py — Formato de la captura de banco del Automate (#539)."""

import importlib.util
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest


def _script():
    ruta = Path(__file__).resolve().parents[2] / "scripts" / "captura_banco_automate.py"
    spec = importlib.util.spec_from_file_location("captura_banco_automate", ruta)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


AHORA = datetime(2026, 12, 5, 12, 0, 0, 123000, tzinfo=timezone.utc)


def test_un_mensaje_de_texto_se_guarda_sin_interpretar():
    registro = _script().registro_de_mensaje("auto24v4m/AA/ka", b"alive", False, AHORA)

    assert registro == {
        "recibido_en": "2026-12-05T12:00:00.123+00:00",
        "topico": "auto24v4m/AA/ka",
        "retenido": False,
        "bytes": 5,
        "texto": "alive",
    }


def test_un_mensaje_binario_se_guarda_en_hexadecimal():
    registro = _script().registro_de_mensaje("auto24v4m/AA/datalogger/v1", b"\x01\x80\xff", True, AHORA)

    assert registro["hex"] == "0180ff"
    assert "texto" not in registro


def test_el_broker_descartable_no_admite_anonimos():
    texto = _script().configuracion_broker(1884, "0.0.0.0", Path("/tmp/claves"))

    assert "listener 1884 0.0.0.0" in texto
    assert "allow_anonymous false" in texto


def test_el_script_no_publica_nunca():
    ruta = Path(__file__).resolve().parents[2] / "scripts" / "captura_banco_automate.py"

    texto = ruta.read_text(encoding="utf-8")

    assert ".publish(" not in texto and "will_set" not in texto


@pytest.mark.parametrize("topico", ["#", "auto24v4m/#", "auto24v4m/+/status/v1", "+/AABBCCDDEE02/#"])
def test_en_remoto_se_rechaza_un_topico_que_alcance_a_otros_equipos(topico):
    with pytest.raises(SystemExit):
        _script().validar_topico_remoto(topico)


def test_en_remoto_se_acepta_el_topico_del_equipo_propio():
    _script().validar_topico_remoto("auto24v4m/AABBCCDDEE02/#")


def test_las_credenciales_salen_del_entorno_y_no_se_imprimen(monkeypatch, capsys):
    monkeypatch.setenv("CAPTURA_MQTT_USUARIO", "usuario-x")
    monkeypatch.setenv("CAPTURA_MQTT_CLAVE", "secreto-x")

    assert _script().credenciales_remotas() == ("usuario-x", "secreto-x")
    assert capsys.readouterr().out == ""


def test_en_remoto_no_se_admite_la_clave_por_argumento():
    with pytest.raises(SystemExit):
        _script().capturar_remoto(SimpleNamespace(clave="x", topico="auto24v4m/AABBCCDDEE02/#"))
