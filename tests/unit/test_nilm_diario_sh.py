"""tests/unit/test_nilm_diario_sh.py — Pipeline diario `scripts/nilm_diario.sh` con intérpretes y ML falsos.

El pipeline se prueba con mocks en disco: un intérprete que registra cada llamada y devuelve
códigos configurados, y un `run.sh` de datamaq-ml falso. Ninguna prueba toca base ni ML real.
"""

import os
import stat
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "nilm_diario.sh"
FECHA = "2026-11-21"
DEV_A = "a01b1642-ed29-4c3e-a793-f57de09504f8"
DEV_B = "ce7e5a9a-c5e8-4936-be9a-a2057ccf8b4c"

FAKE_PY = """#!/usr/bin/env bash
F="$(dirname "$0")"
echo "$*" >> "$F/llamadas.log"
case "$1" in
  *listar_dispositivos_nilm.py)
    cat "$F/lista.txt"
    exit "$(cat "$F/lista_code")"
    ;;
  *importar_intervalos_nilm.py)
    dev=$(echo "$*" | sed -E 's/.*nilm_([0-9a-fA-F-]{36})_.*/\\1/')
    if [ -f "$F/imp_$dev" ]; then exit "$(cat "$F/imp_$dev")"; fi
    exit 0
    ;;
esac
exit 0
"""

FAKE_RUN = """#!/usr/bin/env bash
F="$(dirname "$0")/.."
dev=""
while [ $# -gt 0 ]; do
  if [ "$1" = "--device-id" ]; then dev="$2"; fi
  shift
done
echo "ml $dev" >> "$F/llamadas.log"
if [ -f "$F/ml_$dev" ]; then exit "$(cat "$F/ml_$dev")"; fi
exit 0
"""


def _ejecutable(ruta: Path, contenido: str) -> None:
    ruta.write_text(contenido, encoding="utf-8")
    ruta.chmod(ruta.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


class Entorno:
    """Carpeta falsa con intérprete, ML y configuración de cada escenario."""

    def __init__(self, base: Path) -> None:
        self.base = base
        self.fake = base / "fake"
        self.fake.mkdir()
        (self.fake / "ml").mkdir()
        _ejecutable(self.fake / "python", FAKE_PY)
        _ejecutable(self.fake / "ml" / "run.sh", FAKE_RUN)
        self.work = base / "work"
        self.lista("")
        self.codigo_lista(0)

    def lista(self, texto: str) -> None:
        (self.fake / "lista.txt").write_text(texto, encoding="utf-8")

    def codigo_lista(self, codigo: int) -> None:
        (self.fake / "lista_code").write_text(str(codigo), encoding="utf-8")

    def importador(self, dispositivo: str, codigo: int) -> None:
        (self.fake / f"imp_{dispositivo}").write_text(str(codigo), encoding="utf-8")

    def ml(self, dispositivo: str, codigo: int) -> None:
        (self.fake / f"ml_{dispositivo}").write_text(str(codigo), encoding="utf-8")

    def llamadas(self) -> str:
        ruta = self.fake / "llamadas.log"
        return ruta.read_text(encoding="utf-8") if ruta.exists() else ""

    def correr(self, *, fecha: str = FECHA, dry: bool = False, **variables: str) -> subprocess.CompletedProcess:
        env = {k: v for k, v in os.environ.items() if not k.startswith("NILM_")}
        env.update(
            NILM_WORK_DIR=str(self.work),
            NILM_ML_DIR=str(self.fake / "ml"),
            NILM_PYTHON=str(self.fake / "python"),
        )
        if dry:
            env["NILM_DRY_RUN"] = "1"
        env.update(variables)
        return subprocess.run(["bash", str(SCRIPT), fecha], env=env, capture_output=True, text=True, timeout=60)


@pytest.fixture()
def entorno(tmp_path: Path) -> Entorno:
    return Entorno(tmp_path)


def test_con_nilm_device_id_procesa_solo_ese_y_no_lista(entorno: Entorno) -> None:
    resultado = entorno.correr(NILM_DEVICE_ID=DEV_A)

    assert resultado.returncode == 0
    assert "listar_dispositivos" not in entorno.llamadas()
    assert "exportar_firmas" in entorno.llamadas() and DEV_A in entorno.llamadas()
    assert DEV_B not in entorno.llamadas()


def test_sin_variable_procesa_lo_que_liste_el_gate(entorno: Entorno) -> None:
    entorno.lista(f"{DEV_A}\n{DEV_B}\n")

    resultado = entorno.correr()

    assert resultado.returncode == 0
    assert "listar_dispositivos_nilm.py" in entorno.llamadas()
    assert f"ml {DEV_A}" in entorno.llamadas() and f"ml {DEV_B}" in entorno.llamadas()
    assert "resultado=ok" in resultado.stdout


def test_sin_dispositivos_confirmados_sale_con_2_y_lo_dice(entorno: Entorno) -> None:
    entorno.lista("")

    resultado = entorno.correr()

    assert resultado.returncode == 2
    assert "no hay dispositivos para procesar" in resultado.stdout
    assert "ml " not in entorno.llamadas()


def test_falla_del_listado_propaga_su_codigo(entorno: Entorno) -> None:
    entorno.codigo_lista(1)

    resultado = entorno.correr()

    assert resultado.returncode == 1
    assert "falló el listado" in resultado.stdout
    assert "ml " not in entorno.llamadas()


def test_un_dispositivo_con_error_no_frena_a_los_demas(entorno: Entorno) -> None:
    entorno.lista(f"{DEV_A}\n{DEV_B}\n")
    entorno.ml(DEV_A, 3)

    resultado = entorno.correr()

    assert f"ml {DEV_B}" in entorno.llamadas(), "el segundo dispositivo tiene que procesarse igual"
    assert resultado.returncode == 3
    assert f"{DEV_A} resultado=fallo paso=3 codigo=3" in resultado.stdout
    assert f"{DEV_B} resultado=ok" in resultado.stdout


def test_colisiones_dan_4_si_nadie_falla(entorno: Entorno) -> None:
    entorno.lista(f"{DEV_A}\n{DEV_B}\n")
    entorno.importador(DEV_A, 4)

    resultado = entorno.correr()

    assert resultado.returncode == 4
    assert f"{DEV_A} resultado=importado_con_omisiones codigo=4" in resultado.stdout
    assert f"{DEV_B} resultado=ok" in resultado.stdout


def test_una_falla_gana_sobre_las_colisiones(entorno: Entorno) -> None:
    entorno.lista(f"{DEV_A}\n{DEV_B}\n")
    entorno.importador(DEV_A, 4)
    entorno.ml(DEV_B, 3)

    resultado = entorno.correr()

    assert resultado.returncode == 3, "el código de salida es el del primer dispositivo que falló"


def test_linea_que_no_es_uuid_se_descarta_con_aviso(entorno: Entorno) -> None:
    entorno.lista(f"WARNING algo raro\n{DEV_A}\n")

    resultado = entorno.correr()

    assert resultado.returncode == 0
    assert "descartada" in resultado.stdout + resultado.stderr
    assert f"ml {DEV_A}" in entorno.llamadas()
    assert "WARNING" not in entorno.llamadas()


def test_lista_explicita_separa_por_coma_y_espacio(entorno: Entorno) -> None:
    resultado = entorno.correr(NILM_DISPOSITIVOS=f"{DEV_A}, {DEV_B}")

    assert resultado.returncode == 0
    assert f"ml {DEV_A}" in entorno.llamadas() and f"ml {DEV_B}" in entorno.llamadas()
    assert "listar_dispositivos" not in entorno.llamadas()


def test_dry_run_con_lista_explicita_imprime_pasos_sin_ejecutar(entorno: Entorno) -> None:
    resultado = entorno.correr(dry=True, NILM_DISPOSITIVOS=f"{DEV_A} {DEV_B}")

    assert resultado.returncode == 0
    assert resultado.stdout.count("+ ") >= 8
    assert entorno.llamadas() == ""
    assert not (entorno.work / "salida").exists() or not any((entorno.work / "salida").iterdir())


def test_dry_run_sin_lista_no_consulta_la_base(entorno: Entorno) -> None:
    resultado = entorno.correr(dry=True)

    assert resultado.returncode == 0
    assert "no se consulta la base en dry run" in resultado.stdout
    assert entorno.llamadas() == "", "en dry run no puede ejecutarse el listado"


def test_fecha_invalida_sale_con_2(entorno: Entorno) -> None:
    resultado = entorno.correr(fecha="2026/11/21", NILM_DEVICE_ID=DEV_A)

    assert resultado.returncode == 2
    assert entorno.llamadas() == ""
