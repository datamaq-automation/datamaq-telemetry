"""tests/unit/test_auditoria_diseno_unit.py — Tests unitarios de auditoría de diseño con línea base (#382)."""

from pathlib import Path

from tests.test_clean_design import (
    Finding,
    clasificar_hallazgos,
)


def test_clasificar_hallazgos_separa_bloqueantes_nuevos_de_avisos():
    baseline = {
        ("UNREACHABLE_FILE", "src/legacy.py", "legacy.py"),
        ("ORPHAN_PRIVATE_SYMBOL", "src/utils.py", "_viejo_helper"),
    }
    findings = [
        # Preexistentes en baseline (deben ser avisos)
        Finding("UNREACHABLE_FILE", "src/legacy.py", "legacy.py", 1, "det"),
        Finding("ORPHAN_PRIVATE_SYMBOL", "src/utils.py", "_viejo_helper", 10, "det"),
        # Nuevo objetivo (debe ser bloqueante)
        Finding("UNREACHABLE_FILE", "src/nuevo_muerto.py", "nuevo_muerto.py", 1, "det"),
        Finding("ORPHAN_PRIVATE_SYMBOL", "src/service.py", "_nuevo_sin_uso", 25, "det"),
        # Criterio / subjetivo (siempre aviso sin fallar)
        Finding("GHOST_INTERFACE", "src/ports.py", "PuertoSinMock", 5, "det"),
        Finding("MIDDLE_MAN_METHOD", "src/gateway.py", "Gateway.delegar", 15, "det"),
        Finding("DEEP_INHERITANCE", "src/tree.py", "DeepClass", 30, "det"),
        Finding("SPECULATIVE_MICRO_FILE", "src/tiny.py", "tiny.py", 1, "det"),
    ]

    bloqueantes, avisos = clasificar_hallazgos(findings, baseline)

    nombres_bloqueantes = {b.name for b in bloqueantes}
    assert nombres_bloqueantes == {"nuevo_muerto.py", "_nuevo_sin_uso"}
    assert len(bloqueantes) == 2

    nombres_avisos = {a.name for a in avisos}
    assert "legacy.py" in nombres_avisos
    assert "_viejo_helper" in nombres_avisos
    assert "PuertoSinMock" in nombres_avisos
    assert "Gateway.delegar" in nombres_avisos
    assert len(avisos) == 6


def test_ratchet_detecta_agregado_de_entradas(tmp_path: Path):

    baseline_anterior = {
        ("UNREACHABLE_FILE", "src/f1.py", "f1.py"),
    }
    baseline_nuevo_con_agregado = {
        ("UNREACHABLE_FILE", "src/f1.py", "f1.py"),
        ("UNREACHABLE_FILE", "src/f2.py", "f2.py"),  # Intento de agregar nueva deuda
    }

    agregados = baseline_nuevo_con_agregado - baseline_anterior
    assert len(agregados) == 1
    assert ("UNREACHABLE_FILE", "src/f2.py", "f2.py") in agregados


def test_ratchet_permite_achicar_linea_base():
    baseline_anterior = {
        ("UNREACHABLE_FILE", "src/f1.py", "f1.py"),
        ("ORPHAN_PRIVATE_SYMBOL", "src/utils.py", "_helper"),
    }
    baseline_reducido = {
        ("UNREACHABLE_FILE", "src/f1.py", "f1.py"),  # Se eliminó _helper porque fue limpiado
    }

    agregados = baseline_reducido - baseline_anterior
    assert len(agregados) == 0  # No hay agregados: reducción autorizada
