"""tests/unit/test_verify_licenses.py — Pruebas para verificación de licencias AGPL-3.0-or-later."""

from pathlib import Path

from scripts.verify_licenses import evaluar_distribucion, verificar_entorno, verificar_spdx_en_src


def test_evaluar_distribucion_acepta_licencias_compatibles():
    assert evaluar_distribucion("fastapi", "MIT", "", []) is None
    assert evaluar_distribucion("paho-mqtt", "", "EPL-2.0 OR BSD-3-Clause", []) is None
    assert (
        evaluar_distribucion(
            "qrcode",
            "",
            "BSD",
            ["License :: OSI Approved :: BSD License", "License :: Other/Proprietary License"],
        )
        is None
    )


def test_evaluar_distribucion_rechaza_incompatibles():
    err_sspl = evaluar_distribucion("mongo-driver", "SSPL-1.0", "", [])
    assert err_sspl is not None and "sspl" in err_sspl

    err_prop = evaluar_distribucion("closed-pkg", "", "Proprietary", [])
    assert err_prop is not None and "propietaria" in err_prop


def test_verificar_spdx_en_src_detecta_identificador_invalido(tmp_path: Path):
    archivo_ok = tmp_path / "ok.py"
    archivo_ok.write_text("# SPDX-License-Identifier: AGPL-3.0-or-later\n", encoding="utf-8")
    init_vacio = tmp_path / "__init__.py"
    init_vacio.write_bytes(b"")

    assert verificar_spdx_en_src(tmp_path) == []

    archivo_mal = tmp_path / "mal.py"
    archivo_mal.write_text("# SPDX-License-Identifier: MIT\n", encoding="utf-8")
    errores = verificar_spdx_en_src(tmp_path)
    assert len(errores) == 1
    assert "mal.py" in errores[0]


def test_verificar_entorno_actual_pasa():
    assert verificar_entorno() == []
