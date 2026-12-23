"""tests/unit/test_textos_alerta.py — Ningún texto de alarma le pide al cliente tocar el tablero (#327)."""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

from src.application.mappers.alerta_mapper import AlertaMapper
from src.domain.asistencia import textos_alarma
from src.domain.asistencia.textos_alarma import describir_alarma
from src.domain.telemetria.entities import AlertaDispositivo
from src.domain.telemetria.textos_alerta import AVISO_TABLERO, NO_ABRAS_EL_TABLERO, SI_SE_REPITE, para_el_cliente
from src.domain.telemetria.value_objects import SeveridadAlerta

RAIZ = Path(__file__).resolve().parents[2] / "src"
FUENTES = [
    *sorted((RAIZ / "domain/telemetria/servicios").glob("evaluador_*.py")),
    RAIZ / "domain/telemetria/servicios/analizador_fasorial.py",
    RAIZ / "domain/asistencia/services.py",
    RAIZ / "domain/sge/servicios/balance_energia.py",
    RAIZ / "domain/asistencia/textos_alarma.py",
    RAIZ / "domain/asistencia/textos_guion.py",
    RAIZ / "application/use_cases/ingesta/procesador_alertas_ingesta.py",
    RAIZ / "application/use_cases/monitorear_salud_dispositivos.py",
]
# Infinitivo e imperativo. «Posible inversión» describe, no pide.
PEDIDO = re.compile(
    r"\b(verific(ar|á|ue)|revis(ar|á|e)|invert(ir|í)|invierta|rot(ar|á|e)|reubi(car|cá|que)|(des)?conect(ar|á|e)"
    r"|corr(egir|egí|ija)|inspeccion(ar|á|e)|redistribu(ir|í|ya)|cambi(ar|á|e)|ajust(ar|á|e)|abr(ir|í|a)|medí|mida)\b",
    re.I,
)
LUGAR = re.compile(
    r"\b(TIs?|transformador(es)?|toroidal|borner?as?|bornes?|tablero|fases?|cableado|conexionado|polaridad)\b", re.I
)


def _pide_tocar_el_tablero(texto: str) -> bool:
    texto = texto.replace(NO_ABRAS_EL_TABLERO, "").replace("No abras el tablero", "")
    oraciones = re.split(r"(?<=[.:;])\s", texto)
    return "192.168." in texto or any(PEDIDO.search(o) and LUGAR.search(o) for o in oraciones)


def _textos(ruta: Path) -> list[str]:
    """Todos los textos del módulo, con las f-strings armadas y sin las docstrings."""
    arbol = ast.parse(ruta.read_text(encoding="utf-8"))
    omitir = {id(n.value) for n in ast.walk(arbol) if isinstance(n, ast.Expr)}
    textos: list[str] = []
    for nodo in ast.walk(arbol):
        if isinstance(nodo, ast.JoinedStr):
            omitir.update(id(v) for v in nodo.values)
            textos.append("".join(str(v.value) if isinstance(v, ast.Constant) else "X" for v in nodo.values))
        elif isinstance(nodo, ast.Constant) and isinstance(nodo.value, str) and id(nodo) not in omitir:
            textos.append(nodo.value)
    return textos


@pytest.mark.parametrize(
    "texto",
    [
        "Reubicar sensor toroidal del canal R que abraza conductor de Fase S hacia Fase R física.",
        "Conectar circuito secundario del sensor toroidal en canal de Fase T.",
        "Corregir conexionado en campo.",
        "Hay que desconectar o reubicar el TI secundario a su conductor correspondiente.",
        "Los circuitos hijos superan a la cabecera. Revisar TI.",
    ],
)
def test_el_control_reconoce_los_pedidos_que_se_publicaron(texto: str) -> None:
    assert _pide_tocar_el_tablero(texto)


@pytest.mark.parametrize("ruta", FUENTES, ids=lambda r: r.name)
def test_ningun_texto_pide_tocar_el_tablero(ruta: Path) -> None:
    textos = _textos(ruta)
    assert textos
    assert [t for t in textos if _pide_tocar_el_tablero(t)] == []


def test_todas_las_alarmas_salen_de_un_archivo_revisado() -> None:
    """Un evaluador en un archivo nuevo tiene que sumarse a la lista de arriba."""
    ajenos = {"telemetria_mappers.py", "payload_telemetria_parser.py", "entities.py"}
    crean = {r for r in RAIZ.rglob("*.py") if "AlertaDispositivo(" in r.read_text(encoding="utf-8")}
    assert {r.name for r in crean - set(FUENTES)} <= ajenos


# Texto exacto que guardaban las versiones anteriores.
MENSAJES_VIEJOS = {
    "POTENCIA_NEGATIVA": (
        "Inyeccion de potencia detectada: P=-900.0 W (< -50 W). Verificar polaridad del TI o rotacion angular de "
        "correccion.",
        f"Inyeccion de potencia detectada: P=-900.0 W (< -50 W). {AVISO_TABLERO}",
    ),
    "TI_INVERTIDO": (
        "Posible inversión de polaridad en Transformador de Corriente (TI) de Fase R: P=-900W, I=9A. Verificar el "
        "sentido de la flecha física o invertir la polaridad por software en 192.168.4.1.",
        f"Posible inversión de polaridad en Transformador de Corriente (TI) de Fase R: P=-900W, I=9A. {AVISO_TABLERO}",
    ),
    "TI_DESCONECTADO": (
        "Tensión nominal presente (220.0 V). Circuito secundario abierto o TI no abrazando el conductor.",
        f"Tensión nominal presente (220.0 V). {AVISO_TABLERO}",
    ),
}
OBSERVACIONES_VIEJAS = [
    "Si medidor no tiene generacion, verificar: 1) Polaridad de TI (P1→fuente), 2) Valor de correccion_angular_fases "
    "en YAML, 3) Cableado de tension vs. TI mismo.",
    "Corregir conexionado en campo: desconectar o reubicar el TI secundario a su conductor correspondiente.",
    "Verificar cableado de bornera y conexión del núcleo toroidal en Fase S.",
    "Verificar secuencia y conexión de bornes de tensión o rotar canales de TI.",
    "Verificar que el canal de corriente y tension correspondan a la misma fase fisica.",
    "Invertir dos fases en el tablero principal de alimentacion.",
    "Desbalance severo. Redistribuir cargas monofasicas entre las tres fases.",
    "Carga asimetrica entre fases. Evaluar balanceo de lineas.",
    "Banco de capacitores sobrecompensado o resonancia capacitiva. Desconectar escalones fijos.",
    "Supera límite normativo. Verificar presencia de cargas no lineales o variadores de velocidad.",
]


def _alerta(tipo: str, mensaje: str = "Técnico", observaciones: str | None = None, **mas: object) -> AlertaDispositivo:
    return AlertaDispositivo(1, "d1", tipo, SeveridadAlerta.WARNING, mensaje, observaciones=observaciones, **mas)  # type: ignore[arg-type]


@pytest.mark.parametrize("tipo", MENSAJES_VIEJOS)
def test_una_alarma_guardada_se_muestra_sin_la_indicacion_y_no_se_reescribe(tipo: str) -> None:
    viejo, esperado = MENSAJES_VIEJOS[tipo]
    alerta = _alerta(tipo, viejo)
    assert AlertaMapper.to_dto(alerta).mensaje == esperado
    assert alerta.mensaje == viejo
    assert para_el_cliente(esperado) == esperado


@pytest.mark.parametrize("vieja", OBSERVACIONES_VIEJAS)
def test_las_observaciones_guardadas_tampoco_mandan_al_tablero(vieja: str) -> None:
    mostrada = AlertaMapper.to_dto(_alerta("X", observaciones=vieja)).observaciones
    assert mostrada and mostrada != vieja
    assert not PEDIDO.search(mostrada.replace(NO_ABRAS_EL_TABLERO, ""))


def test_lo_que_escribio_una_persona_queda_igual() -> None:
    nota = "Se corrigió la polaridad del TI en la visita."
    assert AlertaMapper.to_dto(_alerta("TI_INVERTIDO", observaciones=nota)).observaciones == nota
    assert AlertaMapper.to_dto(_alerta("TI_INVERTIDO")).observaciones is None


def test_la_asistencia_tiene_texto_para_cada_tipo_de_alarma() -> None:
    codigo = "".join(r.read_text(encoding="utf-8") for r in FUENTES)
    tipos = set(re.findall(r'tipo_alerta="([^"]+)"', codigo)) | {
        "DESBALANCE_CORRIENTE",
        "DESBALANCE_CORRIENTE_CRITICAL",
    }
    assert len(tipos) > 15
    assert tipos <= {*textos_alarma._SIN_VALOR, *textos_alarma._CON_VALOR}


def test_la_asistencia_no_copia_el_mensaje_tecnico() -> None:
    baja = _alerta("BAJA_TENSION", fase="R", valor_medido=195.0, unidad="V")
    assert describir_alarma(baja) == "Alarma abierta: tensión baja en la fase R: 195,00 V."
    fp = _alerta("BAJO_FACTOR_POTENCIA", fase="TOTAL", valor_medido=0.8, unidad="")
    assert describir_alarma(fp) == "Alarma abierta: factor de potencia bajo: 0,80."
    for tipo in ("TI_INVERTIDO", "TIPO_NUEVO"):
        assert "Técnico" not in describir_alarma(_alerta(tipo))
    assert SI_SE_REPITE in describir_alarma(_alerta("TI_INVERTIDO"))


def test_no_se_promete_una_revision() -> None:
    assert [t for r in FUENTES for t in _textos(r) if "revisa DataMaq" in t] == []


@pytest.mark.parametrize(
    "tipo", ["TI_INVERTIDO", "TI_DESCONECTADO", "TIS_EN_MISMA_FASE", "CRUCE_TI_FASE", "POTENCIA_NEGATIVA"]
)
def test_las_alarmas_de_ti_avisan_que_no_se_abra_el_tablero(tipo: str) -> None:
    """En el mensaje: las observaciones solo se ven con la alarma resuelta."""
    llamadas = [
        n
        for ruta in FUENTES
        for n in ast.walk(ast.parse(ruta.read_text(encoding="utf-8")))
        if isinstance(n, ast.Call)
        and any(k.arg == "tipo_alerta" and ast.unparse(k.value) == repr(tipo) for k in n.keywords)
    ]
    assert llamadas
    for llamada in llamadas:
        mensaje = next(ast.unparse(k.value) for k in llamada.keywords if k.arg == "mensaje")
        assert mensaje.rstrip("'\"").endswith("{AVISO_TABLERO}")
