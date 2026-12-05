"""tests/unit/test_certificar_deploy.py — Tests unitarios para scripts/certificar_deploy.py (#401, DEV-2)."""

import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from scripts.certificar_deploy import (
    _sanitizar_linea,
    certificar_despliegue,
    consultar_endpoint_json,
    leer_token_observabilidad,
    main,
    parse_args,
    verificar_health_build,
    verificar_health_ready,
    verificar_logs_recientes,
)


def test_sanitizar_linea_remueve_credenciales_y_tokens():
    linea = "2026-11-28 ERROR DB connection failed: password=supersecreto user=admin token=xyz123"
    sanitizada = _sanitizar_linea(linea)
    assert "supersecreto" not in sanitizada
    assert "password=***" in sanitizada
    assert "token=***" in sanitizada


def test_verificar_health_ready_exitoso():
    with patch(
        "scripts.certificar_deploy.consultar_endpoint_json",
        return_value=(200, {"status": "ready", "database_conectada": True}),
    ):
        res = verificar_health_ready("http://127.0.0.1:8885")
        assert res["ok"] is True
        assert res["codigo_http"] == 200
        assert res["status"] == "ready"


def test_verificar_health_ready_status_no_ready():
    with patch(
        "scripts.certificar_deploy.consultar_endpoint_json",
        return_value=(200, {"status": "degraded", "database_conectada": False}),
    ):
        res = verificar_health_ready("http://127.0.0.1:8885")
        assert res["ok"] is False
        assert "status != 'ready'" in res["detalle"]


def test_verificar_health_ready_error_http():
    with patch("scripts.certificar_deploy.consultar_endpoint_json", return_value=(503, "Service Unavailable")):
        res = verificar_health_ready("http://127.0.0.1:8885")
        assert res["ok"] is False
        assert res["codigo_http"] == 503


def test_verificar_health_build_coincide():
    with patch(
        "scripts.certificar_deploy.consultar_endpoint_json",
        return_value=(200, {"commit": "abcdef0", "rama": "main"}),
    ):
        res = verificar_health_build("http://127.0.0.1:8885", "abcdef0123456789")
        assert res["ok"] is True
        assert res["commit"] == "abcdef0"


def test_verificar_health_build_discrepancia_de_commit():
    with patch(
        "scripts.certificar_deploy.consultar_endpoint_json",
        return_value=(200, {"commit": "9999999", "rama": "main"}),
    ):
        res = verificar_health_build("http://127.0.0.1:8885", "abcdef0123456789")
        assert res["ok"] is False
        assert "Discrepancia en commit" in res["detalle"]


def test_verificar_logs_detecta_tracebacks():
    salida_falsa = (
        "Nov 28 19:00:00 srv python[123]: Ingesta iniciada\n"
        "Nov 28 19:00:01 srv python[123]: Traceback (most recent call last):\n"
        "Nov 28 19:00:01 srv python[123]:   File 'src/main.py', line 10, in <module>\n"
        "Nov 28 19:00:01 srv python[123]: ValueError: test error\n"
    )
    with patch("shutil.which", return_value="/bin/journalctl"):
        with patch("subprocess.run") as mock_run:
            mock_run.return_value = MagicMock(returncode=0, stdout=salida_falsa, stderr="")
            res = verificar_logs_recientes("svc", minutos=2)
            assert res["ok"] is False
            assert len(res["errores_encontrados"]) > 0
            assert "Traceback" in res["errores_encontrados"][0]


def test_verificar_logs_sin_journalctl_omite_graciosamente():
    with patch("shutil.which", return_value=None):
        res = verificar_logs_recientes("svc", minutos=2)
        assert res["ok"] is True
        assert res.get("omitido") is True


def test_certificar_despliegue_completo_ok():
    with (
        patch(
            "scripts.certificar_deploy.verificar_health_ready",
            return_value={"ok": True, "codigo_http": 200, "status": "ready"},
        ),
        patch(
            "scripts.certificar_deploy.verificar_health_build",
            return_value={"ok": True, "codigo_http": 200, "commit": "abcdef0"},
        ),
        patch(
            "scripts.certificar_deploy.verificar_alembic_heads",
            return_value={"ok": True, "pending_count": 0, "current_revision": "a1b2"},
        ),
        patch(
            "scripts.certificar_deploy.verificar_logs_recientes",
            return_value={"ok": True, "errores_encontrados": []},
        ),
    ):
        reporte = certificar_despliegue(entorno="produccion", commit="abcdef0123", rapido=True)
        assert reporte["resultado"] == "ok"
        assert reporte["errores"] == []
        assert reporte["commit_esperado"] == "abcdef0"
        assert reporte["comprobaciones"]["telemetria"]["omitido"] is True


def test_certificar_despliegue_con_fallos_consolida_errores():
    with (
        patch(
            "scripts.certificar_deploy.verificar_health_ready",
            return_value={"ok": False, "codigo_http": 500, "detalle": "Error interno"},
        ),
        patch(
            "scripts.certificar_deploy.verificar_health_build",
            return_value={"ok": False, "codigo_http": 200, "detalle": "Commit incorrecto"},
        ),
        patch(
            "scripts.certificar_deploy.verificar_alembic_heads",
            return_value={"ok": False, "pending_count": 1, "detalle": "1 pendiente"},
        ),
        patch(
            "scripts.certificar_deploy.verificar_logs_recientes",
            return_value={"ok": True, "errores_encontrados": []},
        ),
    ):
        reporte = certificar_despliegue(entorno="staging", commit="abcdef0123", rapido=True)
        assert reporte["resultado"] == "fallido"
        assert len(reporte["errores"]) == 3


def test_cli_main_guarda_archivo_json(tmp_path: Path):
    archivo_salida = tmp_path / "informe_certificacion.json"
    with (
        patch(
            "scripts.certificar_deploy.certificar_despliegue",
            return_value={
                "resultado": "ok",
                "entorno": "produccion",
                "commit_esperado": "abcdef0",
                "comprobaciones": {},
                "errores": [],
            },
        ),
        patch(
            "sys.argv",
            ["certificar_deploy.py", "--commit", "abcdef0", "--salida", str(archivo_salida)],
        ),
    ):
        codigo = main()
        assert codigo == 0
        assert archivo_salida.exists()
        contenido = json.loads(archivo_salida.read_text(encoding="utf-8"))
        assert contenido["resultado"] == "ok"


def test_cli_main_retorna_1_si_falla():
    with (
        patch(
            "scripts.certificar_deploy.certificar_despliegue",
            return_value={
                "resultado": "fallido",
                "entorno": "produccion",
                "commit_esperado": "abcdef0",
                "comprobaciones": {},
                "errores": ["Fallo /health/ready"],
            },
        ),
        patch("sys.argv", ["certificar_deploy.py", "--commit", "abcdef0"]),
    ):
        codigo = main()
        assert codigo == 1


# --- Token de observabilidad (/health/build y /health/ready solo informan detalle a quien lo envía) ---

TOKEN_PRUEBA = "token-de-prueba-no-real-123"


def _respuesta_http_falsa(cuerpo: str = '{"status": "ready"}'):
    respuesta = MagicMock()
    respuesta.status = 200
    respuesta.read.return_value = cuerpo.encode("utf-8")
    respuesta.__enter__ = MagicMock(return_value=respuesta)
    respuesta.__exit__ = MagicMock(return_value=False)
    return respuesta


def test_consultar_endpoint_json_envia_la_cabecera_cuando_hay_token():
    with patch("urllib.request.urlopen", return_value=_respuesta_http_falsa()) as urlopen_falso:
        consultar_endpoint_json("http://127.0.0.1:8885/health/build", token=TOKEN_PRUEBA)

    peticion = urlopen_falso.call_args.args[0]
    assert peticion.get_header("X-observability-token") == TOKEN_PRUEBA


def test_consultar_endpoint_json_no_envia_la_cabecera_sin_token():
    with patch("urllib.request.urlopen", return_value=_respuesta_http_falsa()) as urlopen_falso:
        consultar_endpoint_json("http://127.0.0.1:8885/health/build")

    peticion = urlopen_falso.call_args.args[0]
    assert peticion.get_header("X-observability-token") is None


def test_leer_token_observabilidad_toma_el_valor_del_entorno(monkeypatch):
    monkeypatch.setenv("OBSERVABILITY_TOKEN", f"  {TOKEN_PRUEBA}  ")

    assert leer_token_observabilidad() == TOKEN_PRUEBA


def test_leer_token_observabilidad_vacio_o_ausente_es_none(monkeypatch):
    monkeypatch.setenv("OBSERVABILITY_TOKEN", "   ")
    assert leer_token_observabilidad() is None

    monkeypatch.delenv("OBSERVABILITY_TOKEN")
    assert leer_token_observabilidad() is None


def test_verificar_health_build_sin_token_explica_que_falta_el_token_y_no_habla_de_discrepancia():
    # El servicio responde 200 sin commit ni rama: es lo que ve un llamador sin autorización.
    with patch(
        "scripts.certificar_deploy.consultar_endpoint_json",
        return_value=(200, {"version": "1.0.0", "status": "ok"}),
    ):
        res = verificar_health_build("http://127.0.0.1:8885", "abcdef0123456789", token=None)

    assert res["ok"] is False
    assert res["motivo"] == "token_ausente"
    assert "OBSERVABILITY_TOKEN" in res["detalle"]
    assert "Discrepancia" not in res["detalle"]


def test_verificar_health_build_con_token_que_no_surte_efecto_lo_dice_sin_filtrar_el_valor():
    with patch(
        "scripts.certificar_deploy.consultar_endpoint_json",
        return_value=(200, {"version": "1.0.0", "status": "ok"}),
    ):
        res = verificar_health_build("http://127.0.0.1:8885", "abcdef0123456789", token=TOKEN_PRUEBA)

    assert res["ok"] is False
    assert res["motivo"] == "token_sin_efecto"
    assert "Discrepancia" not in res["detalle"]
    assert TOKEN_PRUEBA not in json.dumps(res)


def test_verificar_health_build_con_token_correcto_valida_el_commit_y_envia_el_token():
    with patch(
        "scripts.certificar_deploy.consultar_endpoint_json",
        return_value=(200, {"commit": "abcdef0", "rama": "main"}),
    ) as consulta:
        res = verificar_health_build("http://127.0.0.1:8885", "abcdef0123456789", token=TOKEN_PRUEBA)

    assert res["ok"] is True
    assert consulta.call_args.kwargs["token"] == TOKEN_PRUEBA


def test_verificar_health_build_con_commit_distinto_sigue_reportando_discrepancia():
    with patch(
        "scripts.certificar_deploy.consultar_endpoint_json",
        return_value=(200, {"commit": "9999999", "rama": "main"}),
    ):
        res = verificar_health_build("http://127.0.0.1:8885", "abcdef0123456789", token=TOKEN_PRUEBA)

    assert res["ok"] is False
    assert "Discrepancia en commit" in res["detalle"]


def test_verificar_health_ready_envia_el_token():
    with patch(
        "scripts.certificar_deploy.consultar_endpoint_json",
        return_value=(200, {"status": "ready", "database_conectada": True}),
    ) as consulta:
        res = verificar_health_ready("http://127.0.0.1:8885", token=TOKEN_PRUEBA)

    assert res["ok"] is True
    assert consulta.call_args.kwargs["token"] == TOKEN_PRUEBA


def test_certificar_despliegue_lee_el_token_del_entorno_y_no_lo_vuelca_al_informe(monkeypatch):
    monkeypatch.setenv("OBSERVABILITY_TOKEN", TOKEN_PRUEBA)
    with (
        patch(
            "scripts.certificar_deploy.verificar_health_ready",
            return_value={"ok": True, "codigo_http": 200, "status": "ready"},
        ) as ready,
        patch(
            "scripts.certificar_deploy.verificar_health_build",
            return_value={"ok": True, "codigo_http": 200, "commit": "abcdef0"},
        ) as build,
        patch("scripts.certificar_deploy.verificar_alembic_heads", return_value={"ok": True}),
        patch("scripts.certificar_deploy.verificar_logs_recientes", return_value={"ok": True}),
    ):
        reporte = certificar_despliegue(entorno="produccion", commit="abcdef0123", rapido=True)

    assert ready.call_args.kwargs["token"] == TOKEN_PRUEBA
    assert build.call_args.kwargs["token"] == TOKEN_PRUEBA
    assert TOKEN_PRUEBA not in json.dumps(reporte)


def test_certificar_despliegue_sin_token_falla_con_el_motivo_claro(monkeypatch):
    monkeypatch.delenv("OBSERVABILITY_TOKEN", raising=False)
    with (
        patch(
            "scripts.certificar_deploy.consultar_endpoint_json",
            side_effect=[
                (200, {"status": "ready", "version": "1.0.0"}),
                (200, {"version": "1.0.0", "status": "ok"}),
            ],
        ),
        patch("scripts.certificar_deploy.verificar_alembic_heads", return_value={"ok": True}),
        patch("scripts.certificar_deploy.verificar_logs_recientes", return_value={"ok": True}),
    ):
        reporte = certificar_despliegue(entorno="produccion", commit="abcdef0123", rapido=True)

    assert reporte["resultado"] != "ok"
    assert any("OBSERVABILITY_TOKEN" in e for e in reporte["errores"])
    assert not any("Discrepancia" in e for e in reporte["errores"])


@pytest.mark.parametrize(
    ("respuestas_build", "llamadas"),
    [
        ([{"ok": False}, {"ok": False}, {"ok": True}], 3),
        # Un problema de token no se arregla esperando.
        ([{"ok": False, "motivo": "token_ausente"}], 1),
        ([{"ok": False}] * 5, 5),
    ],
)
def test_certificar_despliegue_reintenta_hasta_que_el_servicio_responde(monkeypatch, respuestas_build, llamadas):
    pendientes = list(respuestas_build)
    esperas: list[float] = []
    modulo = "scripts.certificar_deploy"
    monkeypatch.setattr(f"{modulo}.verificar_health_ready", lambda *_a, **_k: {"ok": True})
    monkeypatch.setattr(f"{modulo}.verificar_health_build", lambda *_a, **_k: pendientes.pop(0))
    monkeypatch.setattr(f"{modulo}.verificar_alembic_heads", lambda **_k: {"ok": True})
    monkeypatch.setattr(f"{modulo}.verificar_logs_recientes", lambda **_k: {"ok": True})
    monkeypatch.setattr(f"{modulo}.time.sleep", esperas.append)

    reporte = certificar_despliegue(entorno="staging", commit="abcdef0123", rapido=True, intentos=5, intervalo=2.0)

    assert pendientes == []
    assert esperas == [2.0] * (llamadas - 1)
    assert reporte["resultado"] == ("ok" if respuestas_build[-1]["ok"] else "fallido")


def test_la_cli_espera_por_defecto_treinta_segundos_y_admite_override(monkeypatch):
    monkeypatch.delenv("DEPLOY_CERT_INTENTOS", raising=False)
    monkeypatch.delenv("DEPLOY_CERT_INTERVALO", raising=False)
    args = parse_args(["--commit", "abc"])
    assert (args.intentos, args.intervalo) == (15, 2.0)

    monkeypatch.setenv("DEPLOY_CERT_INTENTOS", "4")
    monkeypatch.setenv("DEPLOY_CERT_INTERVALO", "0.5")
    args = parse_args(["--commit", "abc"])
    assert (args.intentos, args.intervalo) == (4, 0.5)


def _certificar_con_ready(monkeypatch, ready: list[dict], esperas: list[float] | None = None, **kwargs):
    """Certifica con respuestas sucesivas de /health/ready (la última se repite) y el resto en verde."""
    respuestas = list(ready)
    esperas = [] if esperas is None else esperas

    def consultar(url, **_k):
        if url.endswith("/health/build"):
            return 200, {"commit": "abcdef0", "rama": "develop"}
        datos = respuestas.pop(0) if len(respuestas) > 1 else respuestas[0]
        return 200, {"status": "ready", "database_conectada": True, **datos}

    modulo = "scripts.certificar_deploy"
    monkeypatch.setattr(f"{modulo}.consultar_endpoint_json", consultar)
    monkeypatch.setattr(f"{modulo}.verificar_alembic_heads", lambda **_k: {"ok": True})
    monkeypatch.setattr(f"{modulo}.verificar_logs_recientes", lambda **_k: {"ok": True})
    monkeypatch.setattr(f"{modulo}.time.sleep", esperas.append)
    reporte = certificar_despliegue(entorno="staging", commit="abcdef0123", intentos=4, intervalo=1.0, **kwargs)
    return reporte, len(esperas)


def _lag(reportando: int, con_lag: int = 0, maximo: float = 0.0) -> dict:
    return {"dispositivos_reportando": reportando, "dispositivos_con_lag": con_lag, "lag_maximo_segundos": maximo}


@pytest.mark.parametrize(
    ("ready", "resultado", "conectado", "omitido", "esperas"),
    [
        ([{"mqtt_conectado": True, "lag_telemetria": _lag(1)}], "ok", True, False, 0),
        # MQTT conecta de forma asíncrona: se reintenta.
        ([{"mqtt_conectado": False}, {"mqtt_conectado": True, "lag_telemetria": _lag(1)}], "ok", True, False, 1),
        ([{"mqtt_habilitado": True, "mqtt_conectado": False}], "fallido", False, False, 3),
        ([{"mqtt_habilitado": False, "mqtt_conectado": False}], "ok", None, True, 0),
        ([{}], "ok", None, True, 0),
    ],
)
def test_certificacion_comprueba_mqtt(monkeypatch, ready, resultado, conectado, omitido, esperas):
    reporte, hechas = _certificar_con_ready(monkeypatch, ready)

    mqtt = reporte["comprobaciones"]["mqtt"]
    assert (reporte["resultado"], mqtt.get("conectado"), mqtt.get("omitido", False)) == (resultado, conectado, omitido)
    assert hechas == esperas


@pytest.mark.parametrize(
    ("lag", "resultado", "lag_s", "marca"),
    [
        (_lag(0), "ok", None, "omitido"),
        (_lag(2, 0, 12.5), "ok", 12.5, None),
        (_lag(2, 1, 1500.0), "ok", 1500.0, "advertencia"),
        (_lag(2, 2, 1500.0), "fallido", 1500.0, None),
    ],
)
def test_certificacion_comprueba_el_lag(monkeypatch, lag, resultado, lag_s, marca):
    reporte, _ = _certificar_con_ready(monkeypatch, [{"mqtt_conectado": True, "lag_telemetria": lag}])

    telemetria = reporte["comprobaciones"]["telemetria"]
    assert (reporte["resultado"], telemetria.get("lag_s")) == (resultado, lag_s)
    assert [m for m in ("omitido", "advertencia") if telemetria.get(m)] == ([marca] if marca else [])


@pytest.mark.parametrize(("rapido", "esperas", "lag_s"), [(False, 2, 3.0), (True, 0, None)])
def test_certificacion_espera_la_primera_muestra_salvo_en_modo_rapido(monkeypatch, rapido, esperas, lag_s):
    sin_muestra = {"mqtt_conectado": True, "lag_telemetria": _lag(0)}
    ready = [sin_muestra, sin_muestra, {"mqtt_conectado": True, "lag_telemetria": _lag(1, 0, 3.0)}]

    reporte, hechas = _certificar_con_ready(monkeypatch, ready, rapido=rapido)

    assert (reporte["resultado"], hechas) == ("ok", esperas)
    assert reporte["comprobaciones"]["telemetria"].get("lag_s") == lag_s


_OK = {"mqtt_conectado": True, "lag_telemetria": _lag(1, 0, 3.0)}
_ATRASADO = {"mqtt_conectado": True, "lag_telemetria": _lag(1, 1, 1500.0)}


@pytest.mark.parametrize(
    ("ready", "ciclos", "resultado", "cumplidos", "esperas"),
    [
        ([_OK], 1, "ok", 1, []),
        ([_OK], 3, "ok", 3, [300.0, 300.0]),
        # El primer ciclo que falla corta: no se sigue esperando.
        ([_OK, _ATRASADO, _OK], 4, "fallido", 1, [300.0]),
        ([_OK, {"mqtt_conectado": False}], 3, "fallido", 1, [300.0]),
        # Si la certificación inicial ya falló, no se espera ningún ciclo.
        ([_ATRASADO], 3, "fallido", 0, []),
    ],
)
def test_certificacion_exige_n_ciclos_de_ingesta(monkeypatch, ready, ciclos, resultado, cumplidos, esperas):
    hechas: list[float] = []
    reporte, _ = _certificar_con_ready(monkeypatch, ready, ciclos=ciclos, intervalo_ciclo=300.0, esperas=hechas)

    assert (reporte["resultado"], reporte["ciclos"]) == (resultado, {"pedidos": ciclos, "cumplidos": cumplidos})
    assert hechas == esperas


def test_los_ciclos_son_uno_por_defecto_y_se_configuran(monkeypatch):
    monkeypatch.delenv("DEPLOY_CERT_CICLOS", raising=False)
    monkeypatch.delenv("DEPLOY_CERT_INTERVALO_CICLO", raising=False)
    args = parse_args(["--commit", "abc"])
    assert (args.ciclos, args.intervalo_ciclo) == (1, 300.0)

    monkeypatch.setenv("DEPLOY_CERT_CICLOS", "3")
    monkeypatch.setenv("DEPLOY_CERT_INTERVALO_CICLO", "60")
    args = parse_args(["--commit", "abc"])
    assert (args.ciclos, args.intervalo_ciclo) == (3, 60.0)

    with pytest.raises(SystemExit):
        parse_args(["--commit", "abc", "--ciclos", "0"])


_PREFIJO_JOURNAL = "dic 05 07:00:00 vps uvicorn[123]: "


@pytest.mark.parametrize(
    ("linea", "es_error"),
    [
        # JSON de producción: "event" y "logger" van ANTES de "level".
        ('{"event": "error_conexion_base_datos", "logger": "database", "level": "error"}', True),
        ('{"codigo": "5", "event": "mqtt_error_conexion", "logger": "mqtt_listener", "level": "error"}', True),
        ('{"event": "fatal: sin puerto", "logger": "uvicorn.error", "level": "critical"}', True),
        ('{"event": "Application startup failed. Exiting.", "logger": "uvicorn.error", "level": "error"}', False),
        ('{"event": "mqtt_reconexion_fallida", "error": "mqtt timeout", "level": "warning"}', False),
        ('{"event": "Uvicorn running", "logger": "uvicorn.error", "level": "info"}', False),
        # Formato consola y líneas que no son JSON: se conserva el criterio anterior.
        ("ERROR:    (MQTT_LISTENER) mqtt_error_conexion", True),
        ("ERROR: fallo de {database} sin JSON", True),
    ],
)
def test_logs_recientes_detecta_errores_en_json_y_en_texto(linea, es_error):
    salida = MagicMock(returncode=0, stdout=_PREFIJO_JOURNAL + linea + "\n", stderr="")
    with patch("shutil.which", return_value="/bin/journalctl"), patch("subprocess.run", return_value=salida):
        res = verificar_logs_recientes("svc", minutos=2)

    assert res["ok"] is not es_error
