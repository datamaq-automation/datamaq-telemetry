"""tests/unit/test_fakes_contract.py — Contratos Port↔Fake y guard contra imports cruzados entre tests (#388)."""

import ast
import inspect
from pathlib import Path

import pytest

from src.domain.automate.ports import RepositorioEstadosEntradaAutomatePort
from src.domain.cargas.ports import (
    RepositorioCampanasPort,
    RepositorioCargasPort,
    RepositorioIntervalosActividadPort,
    RepositorioSeriePotenciaPort,
)
from src.domain.oauth.ports import OAuthRepositoryPort
from src.domain.telemetria.ports import RepositorioDispositivosPort, RepositorioTelemetriaPort
from tests.fakes.automate import FakeEstadosEntradaAutomateRepo
from tests.fakes.cargas import FakeCampanasRepo, FakeCargasRepo, FakeIntervalosRepo, FakeSeriePotenciaRepo
from tests.fakes.oauth import InMemoryOAuthRepository
from tests.fakes.telemetria import FakeDispositivosRepo, FakeTelemetriaRepo, SpyPurgaTelemetriaRepo

_RAIZ_TESTS = Path(__file__).resolve().parent.parent

_PARES_FAKE_PORT = [
    (FakeDispositivosRepo, RepositorioDispositivosPort),
    (FakeTelemetriaRepo, RepositorioTelemetriaPort),
    (SpyPurgaTelemetriaRepo, RepositorioTelemetriaPort),
    (InMemoryOAuthRepository, OAuthRepositoryPort),
    (FakeCargasRepo, RepositorioCargasPort),
    (FakeCampanasRepo, RepositorioCampanasPort),
    (FakeSeriePotenciaRepo, RepositorioSeriePotenciaPort),
    (FakeIntervalosRepo, RepositorioIntervalosActividadPort),
    (FakeEstadosEntradaAutomateRepo, RepositorioEstadosEntradaAutomatePort),
]


@pytest.mark.parametrize(("fake_cls", "port_cls"), _PARES_FAKE_PORT)
def test_fake_implementa_contrato_del_puerto(fake_cls: type, port_cls: type) -> None:
    assert issubclass(fake_cls, port_cls)
    assert not inspect.isabstract(fake_cls)
    for nombre in getattr(port_cls, "__abstractmethods__", ()):
        firma_port = list(inspect.signature(getattr(port_cls, nombre)).parameters.keys())
        firma_fake = list(inspect.signature(getattr(fake_cls, nombre)).parameters.keys())
        assert firma_fake == firma_port, f"{fake_cls.__name__}.{nombre}: {firma_fake} != {firma_port}"


def test_ningun_test_importa_otro_modulo_test() -> None:
    """Prohíbe `from tests.<capa>.test_*`: los dobles/helpers compartidos viven en tests/fakes o tests/helpers (#388)."""
    violaciones: list[str] = []
    for ruta in sorted(_RAIZ_TESTS.rglob("*.py")):
        arbol = ast.parse(ruta.read_text(encoding="utf-8"), filename=str(ruta))
        for nodo in ast.walk(arbol):
            if isinstance(nodo, ast.ImportFrom) and nodo.module:
                partes = nodo.module.split(".")
                if len(partes) >= 3 and partes[0] == "tests" and partes[-1].startswith("test_"):
                    violaciones.append(f"{ruta.relative_to(_RAIZ_TESTS)}:{nodo.lineno}: from {nodo.module}")
    assert violaciones == []
