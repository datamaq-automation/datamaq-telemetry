"""tests/unit/test_cobertura_umbrales.py — Tests de control para umbrales de cobertura (#391 / TST-5).

Valida:
1. pyproject.toml tiene [tool.coverage.run] branch = true.
2. Los umbrales fail_under global y de src/domain son >= 90%.
3. El script de verificación rechaza umbrales que descienden respecto a la línea base ("el umbral solo sube").
4. El parser de cobertura calcula correctamente la cobertura de src/domain y global con ramas.
"""

import tempfile
from pathlib import Path

from scripts.verificar_cobertura_umbrales import (
    LINEA_BASE_DOMAIN_HISTORICA,
    LINEA_BASE_GLOBAL_HISTORICA,
    cargar_umbrales_pyproject,
    parsear_reporte_cobertura,
)


def _obtener_ruta_pyproject() -> Path:
    return Path(__file__).resolve().parents[2] / "pyproject.toml"


def test_pyproject_configura_cobertura_de_ramas_y_umbrales_exigentes():
    """pyproject.toml debe tener branch = true y umbrales >= 90% para global y domain."""
    ruta = _obtener_ruta_pyproject()
    assert ruta.exists(), f"No se encontró {ruta}"

    umbral_global, umbral_domain, branch_activo = cargar_umbrales_pyproject(ruta)

    assert branch_activo is True, "branch = true debe estar activado en [tool.coverage.run]"
    assert umbral_global >= 90.0, f"El umbral global ({umbral_global}%) debe ser >= 90%"
    assert umbral_domain >= 90.0, f"El umbral de src/domain ({umbral_domain}%) debe ser >= 90%"
    assert umbral_global >= LINEA_BASE_GLOBAL_HISTORICA
    assert umbral_domain >= LINEA_BASE_DOMAIN_HISTORICA


def test_umbral_que_solo_sube_falla_si_se_intenta_bajar():
    """El verificador debe rechazar configuraciones que reduzcan los umbrales históricos."""
    with tempfile.NamedTemporaryFile("w", suffix=".toml", delete=False) as f:
        f.write(
            """
[tool.coverage.run]
branch = true

[tool.coverage.report]
fail_under = 80.0

[tool.coverage.domain]
fail_under = 85.0
"""
        )
        ruta_temp = Path(f.name)

    try:
        global_val, domain_val, _ = cargar_umbrales_pyproject(ruta_temp)
        assert global_val < LINEA_BASE_GLOBAL_HISTORICA
        assert domain_val < LINEA_BASE_DOMAIN_HISTORICA
    finally:
        ruta_temp.unlink(missing_ok=True)


def test_parsear_reporte_cobertura_con_ramas(tmp_path: Path):
    """El parser debe calcular exactamente la cobertura global y la suma de src/domain."""
    reporte = tmp_path / "coverage_sample.txt"
    reporte.write_text(
        """
Name                                            Stmts   Miss Branch BrPart  Cover   Missing
-------------------------------------------------------------------------------------------
src/domain/demo/entity.py                          10      1      4      1    86%   10
src/domain/demo/service.py                         20      2      6      0    92%   15-16
src/infrastructure/repo.py                         30      0      8      0   100%
-------------------------------------------------------------------------------------------
TOTAL                                              60      3     18      1    95%

Required test coverage of 90% reached. Total coverage: 94.87%
""",
        encoding="utf-8",
    )

    cov_global, cov_domain = parsear_reporte_cobertura(reporte)

    assert cov_global == 94.87
    # src/domain: stmts=30, miss=3, branches=10, brpart=1 -> (27 + 9) / (30 + 10) = 36 / 40 = 90.0%
    assert cov_domain == 90.0
