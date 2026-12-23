"""tests/unit/test_asistencia_guion.py — Guion del asistente automático (#325)."""

import re
from collections.abc import Sequence
from datetime import datetime, timezone

import pytest

from src.domain.asistencia import textos_guion as textos
from src.domain.asistencia.entities import Diagnostico, Hallazgo
from src.domain.asistencia.guion import (
    MAX_OPCIONES,
    PERSONA,
    Desenlace,
    Elegible,
    EstadoGuion,
    FuentesGuion,
    GuionAsistencia,
    PasoGuion,
    Turno,
    describir,
)
from src.domain.asistencia.value_objects import MotivoAsistencia, NivelHallazgo

AHORA = datetime(2026, 12, 23, 13, 5, tzinfo=timezone.utc)


class _Fuentes(FuentesGuion):
    def __init__(self, plantas: int = 1, equipos: Sequence[str] = ("Bomba", "Compresor")) -> None:
        self._plantas = [Elegible(f"p{n}", f"Planta {n}") for n in range(plantas)]
        self._equipos = [Elegible(f"e{n}", nombre) for n, nombre in enumerate(equipos)]
        self.pedidos: list[tuple[str, MotivoAsistencia, str | None]] = []

    def plantas(self) -> Sequence[Elegible]:
        return self._plantas

    def equipos(self, planta_id: str) -> Sequence[Elegible]:
        return self._equipos

    def diagnosticar(self, planta_id: str, motivo: MotivoAsistencia, dispositivo_id: str | None) -> Diagnostico:
        self.pedidos.append((planta_id, motivo, dispositivo_id))
        hallazgo = Hallazgo("x", NivelHallazgo.PROBLEMA, "El equipo no envía datos.", "e0", "Bomba", AHORA)
        return Diagnostico((hallazgo,), "Abrí un caso.", AHORA)


def _conversar(fuentes: _Fuentes, *entradas: str, estado: EstadoGuion | None = None) -> Turno:
    """Cada entrada elige la opción con ese título; si no hay ninguna, se escribe como texto."""
    guion, estado = GuionAsistencia(fuentes), estado or EstadoGuion()
    for entrada in entradas:
        valor = next((o.valor for o in estado.opciones if o.titulo == entrada), None)
        turno = guion.elegir(estado, valor) if valor else guion.escribir(estado, entrada)
        assert len(turno.opciones) <= MAX_OPCIONES
        if turno.desenlace is Desenlace.SIGUE:
            assert turno.opciones[-1] == PERSONA
        estado = turno.estado
    return turno


def _titulos(turno: Turno) -> list[str]:
    return [o.titulo for o in turno.opciones]


def test_recorrido_completo_hasta_el_diagnostico() -> None:
    fuentes = _Fuentes(plantas=2)
    turno = _conversar(fuentes, "No llegan datos")
    assert (turno.respuesta, _titulos(turno)) == (
        textos.PREGUNTA_PLANTA,
        ["Planta 0", "Planta 1", textos.OPCION_PERSONA],
    )
    turno = _conversar(fuentes, "No llegan datos", "Planta 1")
    assert _titulos(turno) == ["Bomba", "Compresor", textos.OPCION_NO_SE_EQUIPO, textos.OPCION_PERSONA]
    turno = _conversar(fuentes, "No llegan datos", "Planta 1", "Bomba")
    assert fuentes.pedidos == [("p1", MotivoAsistencia.SIN_DATOS, "e0")]
    assert "- Bomba: El equipo no envía datos. (23/12 10:05)" in turno.respuesta
    assert _titulos(turno) == [textos.OPCION_ME_ALCANZA, textos.OPCION_PERSONA]


def test_me_alcanza_termina_y_hablar_con_una_persona_pasa() -> None:
    camino = ("No llegan datos", "Bomba")
    fin = _conversar(_Fuentes(), *camino, textos.OPCION_ME_ALCANZA)
    assert (fin.desenlace, fin.respuesta, fin.opciones) == (Desenlace.TERMINA, textos.CIERRE, ())
    pase = _conversar(_Fuentes(), *camino, textos.OPCION_PERSONA)
    assert (pase.desenlace, pase.respuesta, pase.estado.dispositivo_id) == (
        Desenlace.PASA_A_PERSONA,
        textos.PASE,
        "e0",
    )


def test_una_sola_planta_y_un_solo_equipo_no_se_preguntan() -> None:
    fuentes = _Fuentes(equipos=("Bomba",))
    assert _conversar(fuentes, "No llegan datos").estado.paso is PasoGuion.RESULTADO
    assert fuentes.pedidos == [("p0", MotivoAsistencia.SIN_DATOS, "e0")]


def test_el_equipo_de_la_pantalla_se_confirma() -> None:
    inicial = EstadoGuion(planta_id="p1", sugerido_id="e1")
    turno = _conversar(_Fuentes(plantas=2), "No llegan datos", estado=inicial)
    assert (turno.respuesta, _titulos(turno)) == ("¿Es por Compresor?", ["Sí", "No, es otro", textos.OPCION_PERSONA])
    fuentes = _Fuentes(plantas=2)
    _conversar(fuentes, "No llegan datos", "Sí", estado=inicial)
    assert fuentes.pedidos == [("p1", MotivoAsistencia.SIN_DATOS, "e1")]
    otro = _conversar(_Fuentes(plantas=2), "No llegan datos", "No, es otro", estado=inicial)
    assert otro.respuesta == textos.PREGUNTA_EQUIPO


def test_no_se_cual_revisa_toda_la_planta() -> None:
    fuentes = _Fuentes()
    _conversar(fuentes, "No llegan datos", textos.OPCION_NO_SE_EQUIPO)
    assert fuentes.pedidos == [("p0", MotivoAsistencia.SIN_DATOS, None)]


def test_con_muchos_equipos_se_busca_por_nombre_sin_tildes() -> None:
    equipos = ("Máquina 1", "Máquina 2", *(f"Tablero {n}" for n in range(9)))
    turno = _conversar(_Fuentes(equipos=equipos), "No llegan datos")
    assert (turno.respuesta, len(turno.opciones)) == (textos.PREGUNTA_EQUIPO_POR_NOMBRE, 2)
    turno = _conversar(_Fuentes(equipos=equipos), "No llegan datos", "maquina")
    assert _titulos(turno)[:2] == ["Máquina 1", "Máquina 2"]
    fuentes = _Fuentes(equipos=equipos)
    _conversar(fuentes, "No llegan datos", "MAQUINA 2")
    assert fuentes.pedidos[0][2] == "e1"
    # Demasiadas coincidencias no se listan: serían más de ocho opciones.
    turno = _conversar(_Fuentes(equipos=equipos), "No llegan datos", "tablero")
    assert turno.respuesta.startswith(textos.SIN_COINCIDENCIAS)


def test_con_muchas_plantas_se_busca_por_nombre() -> None:
    turno = _conversar(_Fuentes(plantas=8), "No llegan datos")
    assert (turno.respuesta, _titulos(turno)) == (textos.PREGUNTA_PLANTA_POR_NOMBRE, [textos.OPCION_PERSONA])
    assert _conversar(_Fuentes(plantas=8), "No llegan datos", "planta 5").estado.planta_id == "p5"
    assert len(_conversar(_Fuentes(plantas=7), "No llegan datos").opciones) == MAX_OPCIONES


@pytest.mark.parametrize("valor", ["planta:p9", "equipo:ajeno", "listo", "motivo:inventado", "", "::"])
def test_un_valor_viejo_o_inventado_repite_la_pregunta(valor: str) -> None:
    estado = EstadoGuion()
    turno = GuionAsistencia(_Fuentes()).elegir(estado, valor)
    assert (turno.dicho, turno.estado, turno.opciones) == (None, estado, estado.opciones)
    assert estado.pregunta in turno.respuesta


def test_el_texto_libre_queda_como_detalle_y_a_la_segunda_pasa_a_una_persona() -> None:
    primero = _conversar(_Fuentes(), "La bomba hace ruido")
    assert primero.respuesta == f"{textos.ANOTADO} {textos.PREGUNTA_MOTIVO}"
    segundo = _conversar(_Fuentes(), "La bomba hace ruido", "Desde ayer")
    assert segundo.desenlace is Desenlace.PASA_A_PERSONA
    assert segundo.estado.detalle == "La bomba hace ruido\nDesde ayer"


def test_entender_una_respuesta_reinicia_la_cuenta() -> None:
    turno = _conversar(_Fuentes(), "Algo raro", "no llegan datos", "no existe")
    assert (turno.desenlace, turno.estado.fallos) == (Desenlace.SIGUE, 1)


@pytest.mark.parametrize("texto", ["Quiero hablar con una persona", "persona!", "un humano por favor"])
def test_pedir_una_persona_escribiendo(texto: str) -> None:
    assert _conversar(_Fuentes(), texto).desenlace is Desenlace.PASA_A_PERSONA


def test_una_persona_mencionada_en_una_frase_larga_no_es_un_pedido() -> None:
    texto = "Una persona de mantenimiento tocó el tablero ayer a la tarde"
    assert _conversar(_Fuentes(), texto).desenlace is Desenlace.SIGUE


def test_para_pasar_la_planta_no_se_puede_saltear() -> None:
    fuentes = _Fuentes(plantas=2)
    turno = _conversar(fuentes, textos.OPCION_PERSONA)
    assert (turno.desenlace, turno.respuesta) == (Desenlace.SIGUE, textos.PREGUNTA_PLANTA)
    insiste = _conversar(fuentes, textos.OPCION_PERSONA, "no sé", "tampoco", textos.OPCION_PERSONA)
    assert insiste.desenlace is Desenlace.SIGUE
    pase = _conversar(fuentes, textos.OPCION_PERSONA, "Planta 1")
    assert (pase.desenlace, pase.estado.planta_id, pase.estado.motivo) == (Desenlace.PASA_A_PERSONA, "p1", None)


@pytest.mark.parametrize("motivo", ["Cómo usar la app", "Otra cosa"])
def test_lo_que_no_es_de_un_equipo_pide_el_detalle_y_pasa(motivo: str) -> None:
    fuentes = _Fuentes()
    assert _conversar(fuentes, motivo).respuesta == textos.PREGUNTA_DETALLE
    pase = _conversar(fuentes, motivo, "Exportar a Excel")
    assert (pase.desenlace, pase.estado.detalle, fuentes.pedidos) == (
        Desenlace.PASA_A_PERSONA,
        "Exportar a Excel",
        [],
    )


def test_sin_plantas_termina_sin_caso() -> None:
    turno = _conversar(_Fuentes(plantas=0), textos.OPCION_PERSONA)
    assert (turno.desenlace, turno.respuesta) == (Desenlace.TERMINA, textos.SIN_PLANTAS)


def test_un_equipo_que_ya_no_esta_en_la_planta_se_vuelve_a_preguntar() -> None:
    estado = EstadoGuion(planta_id="p0", dispositivo_id="se-fue", equipo_resuelto=True)
    assert _conversar(_Fuentes(), "No llegan datos", estado=estado).respuesta == textos.PREGUNTA_EQUIPO


def test_el_resultado_muestra_primero_los_problemas_y_corta_la_lista() -> None:
    niveles = [NivelHallazgo.OK] * 6 + [NivelHallazgo.PROBLEMA]
    hallazgos = tuple(Hallazgo("x", nivel, f"Texto {n}.") for n, nivel in enumerate(niveles))
    texto = describir(MotivoAsistencia.SIN_DATOS, Diagnostico(hallazgos, "", AHORA))
    lineas = texto.splitlines()
    assert lineas[1] == "- Texto 6."
    assert "Y 2 más." in lineas
    todo_bien = describir(MotivoAsistencia.SIN_DATOS, Diagnostico(hallazgos[:2], "", AHORA))
    assert "corte de luz" in texto and "corte de luz" not in todo_bien


def test_los_textos_no_mandan_a_abrir_el_tablero_ni_prometen_otro_plazo() -> None:
    todos = " ".join(str(v) for k, v in vars(textos).items() if k.isupper() and isinstance(v, str)) + " ".join(
        (*textos.MOTIVOS.values(), *textos.SUGERENCIAS.values())
    )
    for frase in re.findall(r"[^.]*tablero[^.]*", todos):
        assert "No abras el tablero" in frase
    assert not re.search(r"\b(minutos?|horas hábiles|hoy mismo|en breve|enseguida|pronto)\b", todos, re.I)
    assert re.findall(r"[^.]*\bhábil[^.]*", todos) == [" Te respondemos dentro de un día hábil"]
    assert "Te respondemos dentro de un día hábil." in textos.PASE
    assert "también van a ver esta conversación" in textos.PASE
