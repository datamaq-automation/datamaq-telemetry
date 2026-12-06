"""tests/unit/test_deploy_local_certificacion_real.py — deploy-local.sh con la certificación real (#216).

La certificación simulada ocultó dos fallos: build_info.json se escribía después de certificar y no se esperaba a que
el servicio levantara. Acá corre scripts/certificar_deploy.py contra un servidor local que, como la aplicación, lee
build_info.json en cada pedido a /health/build.
"""

import json
import shutil
import sys
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from src.infrastructure.fastapi.routes.system_router import _leer_build_info
from tests.fakes.deploy_local import SCRIPT
from tests.fakes.deploy_local import DespliegueLocal as _LocalDeployFixture
from tests.fakes.deploy_local import escribir_stub as _escribir_stub
from tests.fakes.deploy_local import informe_valido as _informe_valido

TOKEN = "token-de-prueba"


class _Servicio(ThreadingHTTPServer):
    def __init__(self, build_info: Path) -> None:
        super().__init__(("127.0.0.1", 0), _Manejador)
        self.build_info = build_info
        self.arrancando = 0  # Pedidos a /health/ready que responde 503 antes de estar listo.


class _Manejador(BaseHTTPRequestHandler):
    server: _Servicio

    def do_GET(self) -> None:
        if self.path == "/health/ready" and self.server.arrancando > 0:
            self.server.arrancando -= 1
            self._responder(503, {"status": "starting"})
        elif self.path == "/health/ready":
            lag = {"dispositivos_reportando": 1, "dispositivos_con_lag": 0, "lag_maximo_segundos": 4.5}
            datos = {"mqtt_conectado": True, "lag_telemetria": lag} if self._autorizado() else {}
            self._responder(200, {"status": "ready", "database_conectada": True, **datos})
        else:
            datos = _leer_build_info(str(self.server.build_info)) if self._autorizado() else {}
            self._responder(200, {"status": "ok", **datos})

    def _autorizado(self) -> bool:
        return self.headers.get("X-Observability-Token") == TOKEN

    def _responder(self, codigo: int, cuerpo: dict) -> None:
        self.send_response(codigo)
        self.end_headers()
        self.wfile.write(json.dumps(cuerpo).encode())

    def log_message(self, format: str, *args: object) -> None:
        pass


@pytest.fixture
def entorno(tmp_path: Path) -> Iterator[tuple[_LocalDeployFixture, _Servicio]]:
    deploy = _LocalDeployFixture(tmp_path)
    shutil.copy(SCRIPT.with_name("certificar_deploy.py"), deploy.remoto / "scripts" / "certificar_deploy.py")
    (deploy.remoto / ".env").write_text(
        f"DB_HOST=127.0.0.1\nDB_USER=u\nDB_PASSWORD=p\nDB_NAME=n\nOBSERVABILITY_TOKEN={TOKEN}\n", encoding="utf-8"
    )
    deploy._git("commit", "-am", "certificación real")
    deploy._git("tag", "-f", "v2026.11.28")
    deploy._git("branch", "develop")  # Staging solo despliega tags de develop.
    _escribir_stub(deploy.stubs / "journalctl", "exit 0")
    servicio = _Servicio(deploy.remoto / "build_info.json")
    hilo = threading.Thread(target=servicio.serve_forever, daemon=True)
    hilo.start()
    yield deploy, servicio
    servicio.shutdown()
    servicio.server_close()


def _desplegar(deploy: _LocalDeployFixture, servicio: _Servicio, informe: Path, intentos: str = "20"):
    return deploy.correr(
        "v2026.11.28",
        "--entorno",
        "staging",
        "--salida",
        str(informe),
        PYTHON_REAL=sys.executable,
        DEPLOY_PORT=str(servicio.server_port),
        DEPLOY_CERT_INTENTOS=intentos,
        DEPLOY_CERT_INTERVALO="0.05",
    )


def test_certifica_el_commit_nuevo_aunque_el_servicio_tarde_en_levantar(entorno, tmp_path: Path):
    deploy, servicio = entorno
    (deploy.remoto / "build_info.json").write_text('{"commit": "0000000", "rama": "develop"}', encoding="utf-8")
    servicio.arrancando = 3
    informe = tmp_path / "informe.json"

    r = _desplegar(deploy, servicio, informe)

    assert r.returncode == 0, r.stdout + r.stderr
    commit = deploy._git("rev-parse", "v2026.11.28").strip()[:7]
    datos = _informe_valido(informe)
    assert (datos["health_ready"], datos["health_build_commit"]) == (True, commit)
    assert (datos["mqtt_conectado"], datos["lag_s"]) == (True, 4.5)
    build_info = deploy.remoto / "build_info.json"
    assert json.loads(build_info.read_text(encoding="utf-8")) == {
        "commit": commit,
        "rama": "develop",
        "tag": "v2026.11.28",
    }
    assert build_info.stat().st_mode & 0o777 == 0o644


@pytest.mark.parametrize("anterior", ['{"commit": "0000000", "rama": "develop"}\n', None])
def test_el_rollback_restaura_build_info(entorno, tmp_path: Path, anterior: str | None):
    deploy, servicio = entorno
    build_info = deploy.remoto / "build_info.json"
    if anterior:
        build_info.write_text(anterior, encoding="utf-8")
    servicio.arrancando = 1000
    informe = tmp_path / "informe.json"

    r = _desplegar(deploy, servicio, informe, intentos="3")

    assert r.returncode == 1, r.stdout + r.stderr
    assert _informe_valido(informe)["rollback_errores"] == []
    assert servicio.arrancando == 997  # Tres intentos, ni uno más.
    if anterior:
        assert build_info.read_text(encoding="utf-8") == anterior
    else:
        previo = deploy._git("rev-parse", "HEAD").strip()[:7]
        assert json.loads(build_info.read_text(encoding="utf-8")) == {"commit": previo, "rama": "develop"}
    assert list(deploy.remoto.glob(".build_info.json.*")) == []
