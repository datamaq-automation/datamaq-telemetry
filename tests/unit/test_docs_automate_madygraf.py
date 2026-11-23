"""tests/unit/test_docs_automate_madygraf.py — Guía y runbook del Automate en Madygraf (issue #291, punto 4).

Fija lo corregido para que no vuelva: puerto del broker, sin rutas personales, sin credenciales escritas, y
roles del runbook.
"""

from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[2]
GUIA = RAIZ / "docs" / "guia-configuracion-automate-planta.md"
RUNBOOK = RAIZ / "docs" / "runbook-automate-madygraf.md"


@pytest.fixture(scope="module")
def guia() -> str:
    return GUIA.read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def runbook() -> str:
    return RUNBOOK.read_text(encoding="utf-8")


def test_la_guia_no_indica_el_puerto_8884_para_el_broker_de_datamaq(guia: str) -> None:
    # 8884 es el broker de la fábrica Powermeter. El de Datamaq expone 8883 (provisioning_guide.md).
    # Solo puede aparecer en las líneas que explican la corrección, nunca como destino.
    assert "mqtt.datamaq.com.ar" in guia
    assert "8883" in guia
    for linea in guia.splitlines():
        if "8884" in linea:
            assert any(marca in linea for marca in ("anterior", "fábrica", "no existe")), linea


def test_la_guia_no_afirma_parseo_de_status_ni_onoff(guia: str) -> None:
    assert "No se parsea su contenido" in guia
    assert "No se guarda como estado" in guia or "no se guarda como estado" in guia.lower()


def test_la_guia_no_tiene_rutas_personales(guia: str, runbook: str) -> None:
    for texto in (guia, runbook):
        assert "/home/agustin" not in texto


def test_el_runbook_nombra_a_cada_rol_y_su_limite(runbook: str) -> None:
    for rol in ("Dueño (planta)", "DevOps (broker y VPS)", "Sesión de telemetría"):
        assert rol in runbook
    assert "No ve credenciales" in runbook  # la sesión de verificación no ve claves


def test_el_runbook_define_los_usuarios_del_broker_sin_claves(runbook: str) -> None:
    assert "automate-madygraf" in runbook
    assert "monitoreo-automate" in runbook
    assert "8883" in runbook
    for linea in runbook.splitlines():
        if "8884" in linea:
            assert "No" in linea or "no" in linea, linea  # solo se menciona para decir que NO se usa
    for marcador in ("PASSWORD=", "MQTT_PASSWORD=", "password:"):
        assert marcador not in runbook
