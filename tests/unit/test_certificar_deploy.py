"""tests/unit/test_certificar_deploy.py — Tests unitarios para scripts/certificar_deploy.py (#401, DEV-2)."""

import json
from pathlib import Path
from unittest.mock import MagicMock, patch

from scripts.certificar_deploy import (
    _sanitizar_linea,
    certificar_despliegue,
    main,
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
