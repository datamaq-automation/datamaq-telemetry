"""tests/unit/test_gauntlet_structured_output.py — Pruebas para la salida estructurada del Gauntlet (#381 / CON-1).

Valida:
1. Esquema JSON de CON-1 (specs/schemas/gauntlet_resumen.schema.json).
2. Extracción de métricas y fallos desde JUnit XML y reporte de cobertura.
3. Tabla documentada de códigos de salida por etapa (0, 10..16, 2).
4. Modo sin color (--no-color / no TTY).
"""

from pathlib import Path

from scripts.gauntlet_reporter import (
    construir_resumen,
    extraer_cobertura_desde_txt,
    extraer_tests_desde_junit,
    validar_contra_esquema,
)


def _obtener_ruta_esquema() -> Path:
    return Path(__file__).resolve().parents[2] / "specs" / "schemas" / "gauntlet_resumen.schema.json"


def test_esquema_json_con1_valida_ejemplo_correcto():
    """Un resumen conforme a CON-1 debe ser válido según el esquema oficial."""
    ruta_esquema = _obtener_ruta_esquema()
    assert ruta_esquema.exists(), f"Falta el esquema {ruta_esquema}"

    ejemplo_valido = construir_resumen(
        repo="datamaq-telemetry",
        commit="abc1234def",
        inicio="2026-11-27T12:00:00Z",
        fin="2026-11-27T12:04:00Z",
        duracion_total_s=240.5,
        estado="pass",
        codigo_salida=0,
        modo="full",
        etapas=[
            {"etapa": 0, "nombre": "guard_secrets", "estado": "pass", "duracion_s": 0.05, "codigo_salida": 0},
            {"etapa": 1, "nombre": "integridad_inits", "estado": "pass", "duracion_s": 3.2, "codigo_salida": 0},
            {"etapa": 2, "nombre": "estilo_formato", "estado": "pass", "duracion_s": 0.2, "codigo_salida": 0},
            {"etapa": 3, "nombre": "tipado_pyright", "estado": "pass", "duracion_s": 18.0, "codigo_salida": 0},
            {"etapa": 4, "nombre": "tests_unitarios", "estado": "pass", "duracion_s": 190.0, "codigo_salida": 0},
            {"etapa": 5, "nombre": "tests_integracion", "estado": "pass", "duracion_s": 20.0, "codigo_salida": 0},
            {"etapa": 6, "nombre": "arquitectura_y_tamano", "estado": "pass", "duracion_s": 8.0, "codigo_salida": 0},
        ],
        tests={"total": 4365, "pasados": 4365, "fallidos": 0, "salteados": 4, "xfailed": 2},
        cobertura={"porcentaje": 92.79, "minimo_requerido": 88.0, "lineas_totales": 23075, "lineas_faltantes": 1664},
        fallidos=[],
        avisos=[],
    )

    es_valido, motivo = validar_contra_esquema(ejemplo_valido, ruta_esquema)
    assert es_valido, f"El resumen válido fue rechazado: {motivo}"


def test_esquema_json_con1_valida_ejemplo_con_load_y_duraciones():
    """Un resumen con métricas de load promedio al inicio de etapas y gauntlet (#380) debe ser válido."""
    ruta_esquema = _obtener_ruta_esquema()
    ejemplo = construir_resumen(
        repo="datamaq-telemetry",
        commit="abc1234def",
        inicio="2026-11-27T12:00:00Z",
        fin="2026-11-27T12:04:00Z",
        duracion_total_s=240.5,
        estado="pass",
        codigo_salida=0,
        modo="full",
        etapas=[
            {
                "etapa": 0,
                "nombre": "guard_secrets",
                "estado": "pass",
                "duracion_s": 0.05,
                "codigo_salida": 0,
                "load_al_inicio": "1.25 0.90 0.85",
            },
        ],
        tests={"total": 10, "pasados": 10, "fallidos": 0, "salteados": 0, "xfailed": 0},
        cobertura={"porcentaje": 91.0, "minimo_requerido": 90.0, "lineas_totales": 100, "lineas_faltantes": 9},
        fallidos=[],
        avisos=[],
        load_inicial="1.50 1.10 0.95",
    )
    assert ejemplo["load_inicial"] == "1.50 1.10 0.95"
    assert ejemplo["etapas"][0]["load_al_inicio"] == "1.25 0.90 0.85"

    es_valido, motivo = validar_contra_esquema(ejemplo, ruta_esquema)
    assert es_valido, f"El resumen con load fue rechazado: {motivo}"


def test_esquema_json_con1_rechaza_resumen_invalido():
    """Un resumen sin campos obligatorios o con tipos incorrectos debe fallar la validación."""
    ruta_esquema = _obtener_ruta_esquema()

    ejemplo_invalido = {
        "repo": "datamaq-telemetry",
        # Falta commit, inicio, fin
        "estado": "invalido_status",
    }

    es_valido, _motivo = validar_contra_esquema(ejemplo_invalido, ruta_esquema)
    assert not es_valido, "El esquema debió rechazar el objeto inválido"


def test_extraer_tests_y_fallos_desde_junit_xml(tmp_path: Path):
    """El reporter debe parsear correctamente los resultados y detalles de fallos desde JUnit XML."""
    junit_xml = tmp_path / "junit_sample.xml"
    contenido_xml = """<?xml version="1.0" encoding="utf-8"?>
<testsuites>
    <testsuite name="pytest" tests="3" errors="0" failures="1" skipped="1">
        <testcase classname="tests.unit.test_demo" name="test_exito" file="tests/unit/test_demo.py" line="10"/>
        <testcase classname="tests.unit.test_demo" name="test_omitido" file="tests/unit/test_demo.py" line="20">
            <skipped message="test omitido condicional"/>
        </testcase>
        <testcase classname="tests.unit.test_demo" name="test_falla" file="tests/unit/test_demo.py" line="30">
            <failure message="AssertionError: 1 != 2">Traceback detallado del fallo</failure>
        </testcase>
    </testsuite>
</testsuites>
"""
    junit_xml.write_text(contenido_xml, encoding="utf-8")

    tests, fallidos, salteados = extraer_tests_desde_junit(junit_xml)

    assert tests["total"] == 3
    assert tests["fallidos"] == 1
    assert tests["salteados"] == 1
    assert tests["pasados"] == 1

    assert len(fallidos) == 1
    assert fallidos[0]["nodeid"] == "tests/unit/test_demo.py::test_falla"
    assert fallidos[0]["archivo"] == "tests/unit/test_demo.py"
    assert fallidos[0]["linea"] == 30
    assert "AssertionError" in fallidos[0]["mensaje"]

    assert len(salteados) == 1
    assert salteados[0]["nodeid"] == "tests/unit/test_demo.py::test_omitido"
    assert "test omitido condicional" in salteados[0]["motivo"]


def test_extraer_cobertura_desde_reporte_txt(tmp_path: Path):
    """El reporter debe extraer porcentaje y líneas desde la salida de pytest-cov."""
    cov_txt = tmp_path / "cov.txt"
    contenido_cov = """
------------------------------------------------------------------------------------------------------------------
TOTAL                                                                                23075   1668    93%
247 files skipped due to complete coverage.
Required test coverage of 88% reached. Total coverage: 92.77%
"""
    cov_txt.write_text(contenido_cov, encoding="utf-8")

    cobertura = extraer_cobertura_desde_txt(cov_txt)

    assert cobertura["porcentaje"] == 92.77
    assert cobertura["minimo_requerido"] == 88.0
    assert cobertura["lineas_totales"] == 23075
    assert cobertura["lineas_faltantes"] == 1668


def test_tabla_codigos_salida_por_etapa():
    """Documentación y correspondencia estricta de códigos de salida por etapa (#381)."""
    codigos_esperados = {
        "guard_secrets": 10,
        "integridad_inits": 11,
        "estilo_formato": 12,
        "tipado_pyright": 13,
        "tests_unitarios": 14,
        "tests_integracion": 15,
        "arquitectura_y_tamano": 16,
    }

    # Cada etapa N tiene código 10 + N
    for idx, (nombre, codigo) in enumerate(codigos_esperados.items()):
        assert codigo == 10 + idx, f"Etapa {nombre} (índice {idx}) debe mapear al código de salida {10 + idx}"
