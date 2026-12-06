# tests/unit/test_calcular_presupuesto_obra.py
"""Tests unitarios para el caso de uso CalcularPresupuestoObraUseCase (D23)."""

from src.application.dtos.presupuesto_dtos import PresupuestoObraRequestDTO
from src.application.use_cases.calcular_presupuesto_obra import CalcularPresupuestoObraUseCase
from src.infrastructure.yaml.repositorio_pricing_yaml import RepositorioPricingYaml


def test_calcular_presupuesto_obra_defecto(tmp_path):
    """Valida cálculo de sub-ítems por defecto (b + e) y viáticos sin CP con respaldo determinista."""
    repo = RepositorioPricingYaml(config_path=tmp_path / "inexistente.yaml")
    use_case = CalcularPresupuestoObraUseCase(repositorio_pricing=repo)
    req = PresupuestoObraRequestDTO()

    resp = use_case.ejecutar(req)

    assert resp.subtotal_mano_obra_ars > 0
    assert resp.viaticos_ars > 0
    assert resp.subtotal_bruto_ars == resp.subtotal_mano_obra_ars + resp.viaticos_ars
    assert resp.diagnostico_previo_bonificado_ars == 0.0
    assert resp.total_neto_ars == resp.subtotal_bruto_ars
    assert "DATAMAQ" in resp.resumen_whatsapp
    assert "PROPUESTA COMERCIAL" in resp.resumen_texto_formal


def test_calcular_presupuesto_obra_con_zona_y_diag(tmp_path):
    """Valida resolución de CP conocido y bonificación de relevamiento previo sin depender de data/."""
    repo = RepositorioPricingYaml(config_path=tmp_path / "inexistente.yaml")
    use_case = CalcularPresupuestoObraUseCase(repositorio_pricing=repo)
    req = PresupuestoObraRequestDTO(
        cp="1619",
        aplico_diagnostico_previo=True,
        codigos_subitems=["b", "c", "e"],
        telefono_cliente="1122334455",
    )

    resp = use_case.ejecutar(req)

    assert resp.zona_nombre == "Zona Norte (Eje Panamericana)"
    assert resp.diagnostico_previo_bonificado_ars == 55000.0
    assert resp.total_neto_ars == resp.subtotal_bruto_ars - 55000.0
    assert resp.ahorro_total_ars == 55000.0
    assert "1122334455" in resp.enlace_whatsapp
    codigos = [s.codigo for s in resp.subitems]
    assert "b" in codigos
    assert "c" in codigos
    assert "e" in codigos
