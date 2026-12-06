"""tests/unit/test_zona_horaria_planta.py — Clave opcional `zona_horaria` de la planta en el YAML (#547)."""

import pytest

from src.infrastructure.yaml.repositories.organizaciones_repository import YamlOrganizacionesRepository


@pytest.mark.parametrize(
    ("declarada", "esperada"),
    [("Europe/Madrid", "Europe/Madrid"), (None, None), ("No/Existe", None), ("/etc/localtime", None)],
)
def test_zona_horaria_de_la_planta(monkeypatch, declarada, esperada):
    planta = {"id": "p1", "nombre": "Planta"} | ({"zona_horaria": declarada} if declarada else {})
    repo = YamlOrganizacionesRepository()
    monkeypatch.setattr(repo, "_cargar_organizaciones_raw", lambda: [{"id": "o1", "plantas": [planta]}])

    por_id = repo.obtener_planta_por_id("p1")

    assert por_id is not None and por_id.zona_horaria == esperada
    assert repo.listar_plantas()[0].zona_horaria == esperada
