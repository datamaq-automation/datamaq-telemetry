"""tests/unit/test_ingestar_nilm_disponibilidad.py — Tests unitarios para ingesta idempotente NILM en disponibilidad (datamaq#208)."""

from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from src.application.dtos.intervalos_nilm_dto import ContratoIntervalosNilmDTO
from src.application.use_cases.ingestar_nilm_disponibilidad import IngestarNilmDisponibilidadUseCase
from src.domain.disponibilidad.entities import EventoDisponibilidad, Maquina
from src.domain.disponibilidad.ports import RepositorioEventosDisponibilidadPort, RepositorioMaquinasPort
from src.domain.disponibilidad.value_objects import EstadoMaquina, OrigenClasificacion


class _RepoMaquinasMem(RepositorioMaquinasPort):
    def __init__(self, maquinas: list[Maquina]) -> None:
        self._por_id = {m.id: m for m in maquinas}
        self._por_disp = {m.dispositivo_id: m for m in maquinas}

    def obtener_por_id(self, maquina_id: str) -> Maquina | None:
        return self._por_id.get(maquina_id)

    def obtener_por_dispositivo_id(self, dispositivo_id: str) -> Maquina | None:
        return self._por_disp.get(dispositivo_id)

    def listar(self, organizacion_id: str | None = None) -> list[Maquina]:
        return list(self._por_id.values())

    def guardar(self, maquina: Maquina) -> Maquina:
        self._por_id[maquina.id] = maquina
        self._por_disp[maquina.dispositivo_id] = maquina
        return maquina


class _RepoEventosMem(RepositorioEventosDisponibilidadPort):
    def __init__(self) -> None:
        self.eventos: list[EventoDisponibilidad] = []
        self._seq = 1

    def obtener_por_id(self, evento_id: int) -> EventoDisponibilidad | None:
        return next((e for e in self.eventos if e.id == evento_id), None)

    def obtener_evento_abierto(self, maquina_id: str) -> EventoDisponibilidad | None:
        return next((e for e in self.eventos if e.maquina_id == maquina_id and e.fin_at is None), None)

    def listar_por_maquina(self, maquina_id: str, limite: int = 100) -> list[EventoDisponibilidad]:
        return [e for e in self.eventos if e.maquina_id == maquina_id][:limite]

    def listar_por_rango(self, maquina_id: str, desde: datetime, hasta: datetime) -> list[EventoDisponibilidad]:
        return [e for e in self.eventos if e.maquina_id == maquina_id and e.inicio_at >= desde and e.inicio_at < hasta]

    def guardar(self, evento: EventoDisponibilidad) -> EventoDisponibilidad:
        if evento.id is None:
            evento.id = self._seq
            self._seq += 1
        self.eventos.append(evento)
        return evento

    def reemplazar_ventana_nilm(
        self,
        maquina_id: str,
        desde: datetime,
        hasta: datetime,
        eventos: list[EventoDisponibilidad],
    ) -> tuple[int, int, int]:
        humanas = {
            (e.inicio_at, e.fin_at)
            for e in self.eventos
            if e.maquina_id == maquina_id
            and e.origen == OrigenClasificacion.CORRECCION_HUMANA
            and desde <= e.inicio_at < hasta
        }
        antes = len(self.eventos)
        self.eventos = [
            e
            for e in self.eventos
            if not (
                e.maquina_id == maquina_id and e.origen == OrigenClasificacion.NILM and desde <= e.inicio_at < hasta
            )
        ]
        eliminados = antes - len(self.eventos)
        insertados = 0
        omitidos_humanos = 0
        for ev in eventos:
            if (ev.inicio_at, ev.fin_at) in humanas:
                omitidos_humanos += 1
                continue
            self.guardar(ev)
            insertados += 1
        return eliminados, insertados, omitidos_humanos


def _payload_valido(cargas: list[dict] | None = None) -> dict:
    return {
        "contrato": "nilm.intervalos.v1",
        "generado_en_utc": "2026-11-29T03:05:00Z",
        "fecha_local": "2026-11-28",
        "zona_horaria": "America/Argentina/Buenos_Aires",
        "ventana_utc": {
            "desde": "2026-11-28T03:00:00Z",
            "hasta": "2026-11-29T03:00:00Z",
        },
        "medidor": {
            "device_id": "dev-1",
            "etiqueta_ml": "tablero-principal",
            "ultima_lectura_utc": "2026-11-29T02:59:00Z",
        },
        "cargas": cargas
        if cargas is not None
        else [
            {
                "load_id": "maq-1",
                "nombre": "Compresor 1",
                "intervalos": [
                    {
                        "inicio_utc": "2026-11-28T10:00:00Z",
                        "fin_utc": "2026-11-28T12:00:00Z",
                        "horas": 2.0,
                        "energia_kwh_medida": 24.5,
                        "potencia_media_kw": 12.25,
                        "delta_reactiva_kvar": 3.1,
                        "confianza": 0.92,
                        "origen": "INFERIDA",
                    }
                ],
            }
        ],
    }


def test_ingesta_inicial_y_reejecucion_idempotente():
    repo_m = _RepoMaquinasMem([Maquina(id="maq-1", dispositivo_id="dev-1", nombre="Compresor 1")])
    repo_e = _RepoEventosMem()
    uc = IngestarNilmDisponibilidadUseCase(repo_m, repo_e)
    contrato = ContratoIntervalosNilmDTO.model_validate(_payload_valido())

    res1 = uc.ejecutar(contrato)
    assert res1.eventos_eliminados == 0
    assert res1.eventos_insertados == 1
    assert len(repo_e.eventos) == 1
    assert repo_e.eventos[0].origen == OrigenClasificacion.NILM
    assert repo_e.eventos[0].estado == EstadoMaquina.MARCHA
    assert repo_e.eventos[0].potencia_promedio_w == 12250.0

    # Re-ejecutar el mismo D-1 reemplaza sin duplicar
    res2 = uc.ejecutar(contrato)
    assert res2.eventos_eliminados == 1
    assert res2.eventos_insertados == 1
    assert len(repo_e.eventos) == 1


def test_dia_sin_intervalos_limpia_eventos_nilm_previos():
    repo_m = _RepoMaquinasMem([Maquina(id="maq-1", dispositivo_id="dev-1", nombre="Compresor 1")])
    repo_e = _RepoEventosMem()
    uc = IngestarNilmDisponibilidadUseCase(repo_m, repo_e)

    uc.ejecutar(ContratoIntervalosNilmDTO.model_validate(_payload_valido()))
    assert len(repo_e.eventos) == 1

    res_vacio = uc.ejecutar(ContratoIntervalosNilmDTO.model_validate(_payload_valido(cargas=[])))
    assert res_vacio.eventos_eliminados == 1
    assert res_vacio.eventos_insertados == 0
    assert len(repo_e.eventos) == 0


def test_preserva_correccion_humana_y_deduplica_ventanas():
    repo_m = _RepoMaquinasMem([Maquina(id="maq-1", dispositivo_id="dev-1", nombre="Compresor 1")])
    repo_e = _RepoEventosMem()
    repo_e.guardar(
        EventoDisponibilidad(
            id=None,
            maquina_id="maq-1",
            estado=EstadoMaquina.MARCHA,
            inicio_at=datetime(2026, 11, 28, 10, 0, tzinfo=timezone.utc),
            fin_at=datetime(2026, 11, 28, 12, 0, tzinfo=timezone.utc),
            origen=OrigenClasificacion.CORRECCION_HUMANA,
        )
    )
    uc = IngestarNilmDisponibilidadUseCase(repo_m, repo_e)

    intervalo_dup = _payload_valido()["cargas"][0]["intervalos"][0]
    payload = _payload_valido(
        cargas=[{"load_id": "maq-1", "nombre": "Compresor 1", "intervalos": [intervalo_dup, intervalo_dup]}]
    )
    res = uc.ejecutar(ContratoIntervalosNilmDTO.model_validate(payload))
    assert res.intervalos_omitidos_duplicados == 1
    assert res.intervalos_omitidos_correccion_humana == 1
    assert res.eventos_insertados == 0
    assert len(repo_e.eventos) == 1
    assert repo_e.eventos[0].origen == OrigenClasificacion.CORRECCION_HUMANA


def test_payload_invalido_rechazado_por_contrato():
    malo = _payload_valido()
    malo["campo_no_autorizado"] = True
    with pytest.raises(ValidationError):
        ContratoIntervalosNilmDTO.model_validate(malo)
