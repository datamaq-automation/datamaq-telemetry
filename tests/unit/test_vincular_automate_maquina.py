"""tests/unit/test_vincular_automate_maquina.py — Reglas del vínculo máquina y Automate (#547)."""

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from src.application.use_cases.vincular_automate_maquina import VincularAutomateMaquinaUseCase
from src.domain.disponibilidad.entities import Maquina
from src.domain.disponibilidad.exceptions import MaquinaNoEncontradaError, VinculoAutomateInvalidoError


def _use_case(maquina: Maquina | None, plantas: dict[str, str | None], ocupante: Maquina | None = None):
    repo_maquinas = MagicMock()
    repo_maquinas.obtener_por_id.return_value = maquina
    repo_maquinas.obtener_por_automate_id.return_value = ocupante
    repo_maquinas.guardar.side_effect = lambda m: m
    repo_dispositivos = MagicMock()
    repo_dispositivos.obtener_por_id.side_effect = lambda i: (
        SimpleNamespace(planta_id=plantas[i]) if i in plantas else None
    )
    return VincularAutomateMaquinaUseCase(repo_maquinas, repo_dispositivos), repo_maquinas


def _maquina(**campos) -> Maquina:
    return Maquina(id="maq", dispositivo_id="med", nombre="Linea", **campos)


def test_vincula_en_la_misma_planta_y_guarda_la_unidad():
    use_case, repo = _use_case(_maquina(), {"med": "p1", "aut": "p1"})

    maquina = use_case.ejecutar("maq", "aut", "bolsas")

    assert (maquina.automate_dispositivo_id, maquina.unidad_produccion) == ("aut", "bolsas")
    repo.guardar.assert_called_once()


def test_sin_cambios_no_escribe():
    use_case, repo = _use_case(
        _maquina(automate_dispositivo_id="aut", unidad_produccion="bolsas"), {"med": "p1", "aut": "p1"}
    )

    use_case.ejecutar("maq", "aut")

    repo.guardar.assert_not_called()


@pytest.mark.parametrize(
    "plantas",
    [{"med": "p1", "aut": "p2"}, {"med": "p1", "aut": None}, {"med": None, "aut": None}, {"med": "p1"}],
)
def test_rechaza_un_automate_que_no_esta_en_la_planta_del_medidor(plantas):
    use_case, repo = _use_case(_maquina(), plantas)

    with pytest.raises(VinculoAutomateInvalidoError):
        use_case.ejecutar("maq", "aut")

    repo.guardar.assert_not_called()


def test_rechaza_reemplazar_el_automate_o_tomar_uno_ocupado():
    plantas = {"med": "p1", "aut": "p1"}
    con_otro, _ = _use_case(_maquina(automate_dispositivo_id="viejo"), plantas)
    ocupado, _ = _use_case(_maquina(), plantas, ocupante=Maquina(id="otra", dispositivo_id="m2", nombre="Otra"))

    for use_case in (con_otro, ocupado):
        with pytest.raises(VinculoAutomateInvalidoError):
            use_case.ejecutar("maq", "aut")


def test_maquina_inexistente():
    use_case, _ = _use_case(None, {})

    with pytest.raises(MaquinaNoEncontradaError):
        use_case.ejecutar("maq", "aut")
