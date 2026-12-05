"""tests/unit/test_deploy_local_credenciales_db.py — El .my.cnf lleva la misma clave que lee la app (#400).

Todas las claves son inventadas. El oráculo es python-dotenv, que es como la aplicación lee `.env`.
"""

from io import StringIO
from pathlib import Path

import pytest
from dotenv import dotenv_values

from tests.fakes.deploy_local import DespliegueLocal, escribir_stub

_COPIAR_MYCNF = (
    'for a in "$@"; do [[ "$a" == --defaults-file=* ]] && cp "${a#*=}" "$LOG.mycnf"; done\necho "-- Dump completed"'
)


def _escapada(valor: str) -> str:
    return '"' + valor.replace("\\", "\\\\").replace('"', '\\"') + '"'


@pytest.mark.parametrize(
    "linea",
    [
        "DB_PASSWORD=simple",
        "DB_PASSWORD=con espacios en medio",
        'DB_PASSWORD=comillas"dentro',
        "DB_PASSWORD=barra\\invertida",
        "DB_PASSWORD=signo$pesos&otros;|",
        "DB_PASSWORD=igual=y#numeral",
        "DB_PASSWORD=antes # comentario",
        "DB_PASSWORD='entre simples \" y \\\\ barra'",
        'DB_PASSWORD="entre dobles \\" y \\\\ barra"',
        'DB_PASSWORD="  bordes  "',
        "DB_PASSWORD=final_de_windows\r",
    ],
)
def test_el_mycnf_lleva_la_clave_completa_y_escapada(tmp_path: Path, linea: str):
    env = DespliegueLocal(tmp_path)
    (env.remoto / ".env").write_bytes(f"DB_HOST=127.0.0.1\nDB_USER=u\n{linea}\nDB_NAME=n\n".encode())
    env._git("commit", "-am", "env de prueba")
    env._git("tag", "-f", "v2026.11.28")
    escribir_stub(env.stubs / "mysqldump", _COPIAR_MYCNF)

    env.correr("v2026.11.28", "--entorno", "produccion")

    esperada = dotenv_values(stream=StringIO(linea.rstrip("\r") + "\n"))["DB_PASSWORD"]
    mycnf = Path(f"{env.log}.mycnf").read_text(encoding="utf-8")
    assert f"password={_escapada(esperada)}\n" in mycnf
    assert 'user="u"\n' in mycnf and 'host="127.0.0.1"\n' in mycnf
