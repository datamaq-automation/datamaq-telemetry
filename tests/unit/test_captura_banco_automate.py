"""tests/unit/test_captura_banco_automate.py — Formato de la captura de banco del Automate (#539)."""

import importlib.util
from datetime import datetime, timezone
from pathlib import Path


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
