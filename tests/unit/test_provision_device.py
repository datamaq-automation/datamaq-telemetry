"""tests/unit/test_provision_device.py — Aprovisionamiento MQTT con credenciales y CA TLS."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from scripts import provision_device as pd

RAIZ = Path(__file__).resolve().parents[2]


def _fake_make_request(capturas):
    def fake(url, method="GET", data=None, **kwargs):
        capturas.append((url, data))
        return 200, {}

    return fake


def test_apply_profile_envia_username_y_password(monkeypatch):
    capturas = []
    monkeypatch.setattr(pd, "make_request", _fake_make_request(capturas))

    ok = pd.apply_profile(
        "192.168.4.1",
        "datamaq",
        custom_username="datamaq_device",
        custom_password="secreto123",
    )

    assert ok is True
    post_mqtt = next(d for u, d in capturas if u.endswith("/mqtt_config.json"))
    assert post_mqtt["username"] == "datamaq_device"
    assert post_mqtt["password"] == "secreto123"


def test_apply_profile_ca_file_sobrescribe_ca(monkeypatch, tmp_path):
    pem = tmp_path / "ca.pem"
    pem.write_text(
        "-----BEGIN CERTIFICATE-----\nAAAA\n-----END CERTIFICATE-----\n",
        encoding="utf-8",
    )
    capturas = []
    monkeypatch.setattr(pd, "make_request", _fake_make_request(capturas))

    pd.apply_profile(
        "192.168.4.1",
        "datamaq",
        custom_username="datamaq_device",
        custom_password="secreto123",
        custom_ca_file=str(pem),
    )

    post_ca = next(d for u, d in capturas if u.endswith("/mqtt_ca_certificate_config.json"))
    assert "AAAA" in post_ca["ca_certificate"]


def test_apply_profile_sin_credenciales_aborta_sin_escribir(monkeypatch):
    """El broker tiene `allow_anonymous false`: escribir un perfil sin credenciales
    dejaría al medidor sin poder conectar nunca. Debe abortar antes de tocar el equipo."""
    capturas = []
    monkeypatch.setattr(pd, "make_request", _fake_make_request(capturas))

    with pytest.raises(SystemExit) as exc:
        pd.apply_profile("192.168.4.1", "datamaq")

    assert exc.value.code == 1
    assert capturas == []


def test_apply_profile_rechaza_puerto_1883(monkeypatch):
    """El 1883 solo escucha en 127.0.0.1: es inalcanzable desde un medidor."""
    capturas = []
    monkeypatch.setattr(pd, "make_request", _fake_make_request(capturas))

    with pytest.raises(SystemExit):
        pd.apply_profile(
            "192.168.4.1",
            "datamaq",
            custom_port=1883,
            custom_username="datamaq_device",
            custom_password="secreto123",
        )

    assert capturas == []


def test_apply_profile_no_borra_ca_del_equipo(monkeypatch, tmp_path):
    """Un POST de `ca_certificate` vacío borra el CA del medidor y rompe el TLS."""
    perfil_sin_ca = tmp_path / "perfil.json"
    perfil_sin_ca.write_text(
        json.dumps(
            {
                "mqtt_config": {
                    "broker_host": "mqtt.datamaq.com.ar",
                    "broker_port": 8883,
                    "security": "NO-SECURITY",
                    "username": "datamaq_device",
                    "password": "secreto123",
                }
            }
        ),
        encoding="utf-8",
    )
    capturas = []
    monkeypatch.setattr(pd, "make_request", _fake_make_request(capturas))

    # NO-SECURITY sobre 8883 tampoco es válido; se fuerza un modo sin TLS para aislar el caso.
    pd.apply_profile("192.168.4.1", str(perfil_sin_ca), custom_port=1884)

    assert not any(u.endswith("/mqtt_ca_certificate_config.json") for u, _ in capturas)


def test_cli_ayuda_incluye_flags_credenciales():
    cmd = [sys.executable, os.path.join(RAIZ, "scripts", "provision_device.py"), "--help"]
    result = subprocess.run(cmd, capture_output=True, text=True)
    assert result.returncode == 0
    assert "--mqtt-username" in result.stdout
    assert "--mqtt-password" in result.stdout
    assert "--mqtt-ca-file" in result.stdout


def test_perfil_datamaq_usa_tls_8883():
    perfil = json.loads((RAIZ / "profiles/datamaq_server.json").read_text(encoding="utf-8"))
    cfg = perfil["mqtt_config"]
    assert cfg["security"] == "TLS-SERVER-AUTH"
    assert cfg["broker_port"] == 8883


def test_perfil_datamaq_sin_secretos_hardcodeados():
    """El usuario MQTT no es secreto y debe venir fijado; la contraseña nunca se versiona."""
    perfil = json.loads((RAIZ / "profiles/datamaq_server.json").read_text(encoding="utf-8"))
    cfg = perfil["mqtt_config"]
    assert cfg["username"] == "datamaq_device"
    assert cfg["password"] == ""


def test_perfil_datamaq_referencia_ca_existente():
    perfil = json.loads((RAIZ / "profiles/datamaq_server.json").read_text(encoding="utf-8"))
    ca = RAIZ / perfil["mqtt_ca_certificate_file"]
    assert ca.exists(), f"El perfil referencia un CA inexistente: {ca}"
    assert "BEGIN CERTIFICATE" in ca.read_text(encoding="utf-8")


class _RespuestaVacia:
    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self):
        return b"{}"


@pytest.mark.parametrize(
    ("metodo", "pedida", "esperada"),
    [("GET", None, 10), ("POST", None, 60), ("POST", 120.0, 120.0)],
)
def test_make_request_espera_mas_al_escribir_en_el_equipo(monkeypatch, metodo, pedida, esperada):
    """Con 10 s el envío a un PowermetSMART V5 quedaba a medias (#549)."""
    esperas = []

    def fake_urlopen(_req, timeout):
        esperas.append(timeout)
        return _RespuestaVacia()

    monkeypatch.setattr(pd.urllib.request, "urlopen", fake_urlopen)

    pd.make_request("http://192.168.4.1/x.json", method=metodo, password="clave-de-prueba", espera_s=pedida)

    assert esperas == [esperada]


def test_apply_profile_pasa_la_espera_a_todos_los_envios(monkeypatch):
    esperas = []

    def fake(url, **kwargs):
        esperas.append(kwargs["espera_s"])
        return 200, {}

    monkeypatch.setattr(pd, "make_request", fake)

    pd.apply_profile(
        "192.168.4.1",
        "datamaq",
        custom_username="datamaq_device",
        custom_password="secreto123",
        reboot=True,
        espera_s=90.0,
    )

    assert esperas == [90.0, 90.0, 90.0]


@pytest.mark.parametrize("falla_en", ["/mqtt_config.json", "/mqtt_ca_certificate_config.json"])
def test_apply_profile_sin_respuesta_avisa_que_pudo_quedar_a_medias(monkeypatch, capsys, falla_en):
    def fake(url, **_kwargs):
        return (0, "timed out") if url.endswith(falla_en) else (200, {})

    monkeypatch.setattr(pd, "make_request", fake)

    ok = pd.apply_profile("192.168.4.1", "datamaq", custom_username="datamaq_device", custom_password="secreto123")

    assert ok is False
    assert "a medias" in capsys.readouterr().out


def test_cli_rechaza_una_espera_que_no_es_positiva():
    resultado = _correr_script("provision_device.py", ["--profile", "datamaq", "--espera-s", "0"], {})
    assert resultado.returncode == 2
    assert "mayor que cero" in resultado.stderr


def _fake_lan_config(redes):
    def fake(url, method="GET", data=None, **kwargs):
        assert url.endswith("/lan_config.json")
        return 200, {"wifi_sta": redes}

    return fake


def test_homoglifos_detecta_mu_griega():
    """La MU griega (U+039C) es indistinguible de la M ASCII pero produce otro PSK."""
    mu = chr(0x39C)
    hallazgos = pd._homoglifos(mu + "ABC123")
    assert len(hallazgos) == 1
    pos, nombre, _ = hallazgos[0]
    assert pos == 0
    assert "GREEK" in nombre
    assert pd._homoglifos("ABC123") == []


def test_wifi_audit_rechaza_clave_no_ascii(monkeypatch, capsys):
    mu = chr(0x39C)
    monkeypatch.setattr(
        pd,
        "make_request",
        _fake_lan_config([{"id": 1, "ssid": "MiRed", "password": mu + "iClave123"}]),
    )

    assert pd.auditar_wifi("192.168.4.1", "admin", "clave-de-prueba") is False
    salida = capsys.readouterr().out
    assert "NO ASCII" in salida
    assert "GREEK CAPITAL LETTER MU" in salida


def test_wifi_audit_acepta_clave_ascii(monkeypatch):
    monkeypatch.setattr(
        pd,
        "make_request",
        _fake_lan_config([{"id": 1, "ssid": "MiRed", "password": "MiClave123"}]),
    )

    assert pd.auditar_wifi("192.168.4.1", "admin", "clave-de-prueba") is True


def test_wifi_audit_sin_redes_configuradas(monkeypatch):
    monkeypatch.setattr(pd, "make_request", _fake_lan_config([{"id": 1, "ssid": "", "password": ""}]))

    assert pd.auditar_wifi("192.168.4.1", "admin", "clave-de-prueba") is False


def test_make_request_sin_contrasena_falla_antes_de_conectar():
    with pytest.raises(ValueError, match="DATAMAQ_DEVICE_PASSWORD"):
        pd.make_request("http://192.168.4.1/api/status", password=None)


def test_backup_device_sin_contrasena_falla_antes_de_conectar():
    from scripts import backup_powermeter as bp

    with pytest.raises(ValueError, match="DATAMAQ_DEVICE_PASSWORD"):
        bp.backup_device(password=None)


def _no_leer(_prompt: str) -> str:
    raise AssertionError("no debería pedir la contraseña por terminal")


def test_contrasena_desde_la_variable_de_entorno_sin_preguntar():
    from scripts.credenciales_equipo import obtener_contrasena_equipo

    entorno = {"DATAMAQ_DEVICE_PASSWORD": "clave-de-prueba"}
    assert obtener_contrasena_equipo(entorno, leer=_no_leer, es_tty=lambda: True) == "clave-de-prueba"


def test_sin_variable_y_con_terminal_la_pide_con_getpass():
    from scripts.credenciales_equipo import obtener_contrasena_equipo

    preguntas: list[str] = []

    def leer(prompt: str) -> str:
        preguntas.append(prompt)
        return "clave-tipeada"

    assert obtener_contrasena_equipo({}, leer=leer, es_tty=lambda: True) == "clave-tipeada"
    assert len(preguntas) == 1


@pytest.mark.parametrize("es_tty", [False, True])
def test_sin_variable_y_sin_valor_termina_con_error(es_tty):
    """Sin TTY no se puede preguntar; con TTY y respuesta vacía, tampoco hay contraseña."""
    from scripts.credenciales_equipo import obtener_contrasena_equipo

    with pytest.raises(SystemExit) as salida:
        obtener_contrasena_equipo({}, leer=lambda _p: "", es_tty=lambda: es_tty)
    assert salida.value.code != 0
    assert "DATAMAQ_DEVICE_PASSWORD" in str(salida.value.code)


@pytest.mark.parametrize(
    ("script", "argumentos"), [("provision_device.py", ["--status"]), ("backup_powermeter.py", [])]
)
def test_cli_rechaza_la_contrasena_como_argumento(script, argumentos):
    resultado = _correr_script(script, [*argumentos, "--password", "clave-de-prueba"], {})
    assert resultado.returncode == 2
    assert "no se acepta por línea de comando" in resultado.stderr
    assert "clave-de-prueba" not in resultado.stdout + resultado.stderr


@pytest.mark.parametrize(
    ("script", "argumentos"), [("provision_device.py", ["--status"]), ("backup_powermeter.py", [])]
)
def test_cli_sin_variable_ni_terminal_termina_con_error(script, argumentos):
    resultado = _correr_script(script, argumentos, {})
    assert resultado.returncode != 0
    assert "DATAMAQ_DEVICE_PASSWORD" in resultado.stderr


def test_la_contrasena_no_se_imprime_al_consultar_el_estado(monkeypatch, capsys):
    monkeypatch.setattr(pd, "make_request", lambda *a, **k: (401, {"error": "no autorizado"}))
    pd.show_status("192.168.4.1", "admin", "canario-no-imprimir")
    salida = capsys.readouterr()
    assert "canario-no-imprimir" not in salida.out + salida.err


def _correr_script(script: str, argumentos: list[str], extra: dict[str, str]) -> subprocess.CompletedProcess[str]:
    entorno = {k: v for k, v in os.environ.items() if k not in ("DATAMAQ_DEVICE_PASSWORD", "POWERMETER_PASSWORD")}
    return subprocess.run(
        [sys.executable, str(RAIZ / "scripts" / script), *argumentos],
        capture_output=True,
        text=True,
        env={**entorno, **extra},
        cwd=RAIZ,
        stdin=subprocess.DEVNULL,
        timeout=30,
    )
