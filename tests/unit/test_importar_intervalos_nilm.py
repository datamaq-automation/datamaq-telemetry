"""tests/unit/test_importar_intervalos_nilm.py — Caso de uso de importación NILM, con repos en memoria."""

from datetime import datetime, timezone

import pytest

from src.application.dtos.intervalos_nilm_dto import ContratoIntervalosNilmDTO
from src.application.use_cases.importar_intervalos_nilm import ImportarIntervalosNilmUseCase
from src.domain.cargas.entities import Carga, IntervaloActividadCarga
from src.domain.cargas.exceptions import CargaNoEncontradaError
from src.domain.cargas.value_objects import (
    CategoriaCarga,
    NaturalezaElectrica,
    OrigenClasificacionCarga,
    PatronOperacion,
)

MEDIDOR = "a01b1642-ed29-4c3e-a793-f57de09504f8"
OTRO_MEDIDOR = "ce7e5a9a-c5e8-4936-be9a-a2057ccf8b4c"
DESDE = datetime(2026, 11, 21, 3, 0, tzinfo=timezone.utc)
HASTA = datetime(2026, 11, 22, 3, 0, tzinfo=timezone.utc)


def _carga(carga_id: str, nombre: str, dispositivo: str = MEDIDOR) -> Carga:
    return Carga(
        id=carga_id,
        dispositivo_id=dispositivo,
        nombre=nombre,
        categoria=CategoriaCarga.OTROS,
        naturaleza_electrica=NaturalezaElectrica.MIXTA,
        patron_operacion=PatronOperacion.INDETERMINADO,
        potencia_nominal_w=None,
        firma=None,
        activa=True,
        creado_en=DESDE,
        actualizado_en=DESDE,
    )


class CargasEnMemoria:
    def __init__(self, cargas: list[Carga]) -> None:
        self.cargas = cargas

    def obtener_por_id(self, carga_id):
        return next((c for c in self.cargas if c.id == carga_id), None)


class IntervalosEnMemoria:
    def __init__(self, ya_escritos: int | None = None) -> None:
        self.llamadas: list[dict] = []
        self.ya_escritos = ya_escritos

    def reemplazar_ventana(self, dispositivo_id, desde, hasta, intervalos, hasta_exclusivo=False):
        self.llamadas.append(
            {
                "dispositivo_id": dispositivo_id,
                "desde": desde,
                "hasta": hasta,
                "intervalos": intervalos,
                "hasta_exclusivo": hasta_exclusivo,
            }
        )
        return len(intervalos) if self.ya_escritos is None else self.ya_escritos


def _item(inicio: str, fin: str, horas: float, **extra) -> dict:
    base = {
        "inicio_utc": inicio,
        "fin_utc": fin,
        "horas": horas,
        "energia_kwh_medida": 0.6,
        "potencia_media_kw": 1.2,
        "delta_reactiva_kvar": 0.4,
        "confianza": 0.85,
        "origen": "INFERIDA",
    }
    base.update(extra)
    return base


def _contrato(cargas: list[dict], medidor: str = MEDIDOR) -> ContratoIntervalosNilmDTO:
    return ContratoIntervalosNilmDTO.model_validate(
        {
            "contrato": "nilm.intervalos.v1",
            "generado_en_utc": "2026-11-22T03:30:12Z",
            "fecha_local": "2026-11-21",
            "zona_horaria": "America/Argentina/Buenos_Aires",
            "ventana_utc": {"desde": "2026-11-21T03:00:00Z", "hasta": "2026-11-22T03:00:00Z"},
            "medidor": {"device_id": medidor, "etiqueta_ml": "Trafo arriba", "ultima_lectura_utc": None},
            "cargas": cargas,
        }
    )


CARGAS = [_carga("carga-bomba", "Bomba 2"), _carga("carga-horno", "Horno", dispositivo=OTRO_MEDIDOR)]
BOMBA = {
    "load_id": "carga-bomba",
    "nombre": "Bomba 2",
    "intervalos": [_item("2026-11-21T10:00:00Z", "2026-11-21T10:30:00Z", 0.5)],
}


def test_resuelve_la_carga_convierte_unidades_y_marca_inferida() -> None:
    intervalos = IntervalosEnMemoria()
    uc = ImportarIntervalosNilmUseCase(CargasEnMemoria(CARGAS), intervalos)

    uc.ejecutar(_contrato([BOMBA]))

    (escrito,) = intervalos.llamadas[0]["intervalos"]
    assert escrito.carga_id == "carga-bomba"
    assert escrito.potencia_media_w == pytest.approx(1200.0)
    assert escrito.delta_reactiva_var == pytest.approx(400.0)
    assert escrito.energia_kwh == 0.6
    assert escrito.confianza == 0.85
    assert escrito.origen == OrigenClasificacionCarga.INFERIDA
    assert escrito.id is None
    assert escrito.inicio_at == datetime(2026, 11, 21, 10, 0, tzinfo=timezone.utc)


def test_reemplaza_la_ventana_del_dia_como_semiabierta_y_usa_el_medidor() -> None:
    intervalos = IntervalosEnMemoria()
    uc = ImportarIntervalosNilmUseCase(CargasEnMemoria(CARGAS), intervalos)

    uc.ejecutar(_contrato([]))

    llamada = intervalos.llamadas[0]
    assert llamada["desde"] == DESDE and llamada["hasta"] == HASTA
    assert llamada["hasta_exclusivo"] is True
    assert llamada["dispositivo_id"] == MEDIDOR
    assert llamada["intervalos"] == []


def test_reactiva_nula_queda_nula() -> None:
    intervalos = IntervalosEnMemoria()
    uc = ImportarIntervalosNilmUseCase(CargasEnMemoria(CARGAS), intervalos)
    carga = {
        "load_id": "carga-bomba",
        "nombre": "Bomba 2",
        "intervalos": [_item("2026-11-21T10:00:00Z", "2026-11-21T10:30:00Z", 0.5, delta_reactiva_kvar=None)],
    }

    uc.ejecutar(_contrato([carga]))

    assert intervalos.llamadas[0]["intervalos"][0].delta_reactiva_var is None


def test_carga_de_otro_medidor_rechaza_todo_el_archivo() -> None:
    intervalos = IntervalosEnMemoria()
    uc = ImportarIntervalosNilmUseCase(CargasEnMemoria(CARGAS), intervalos)
    horno = {
        "load_id": "carga-horno",
        "nombre": "Horno",
        "intervalos": [_item("2026-11-21T11:00:00Z", "2026-11-21T11:30:00Z", 0.5)],
    }

    with pytest.raises(CargaNoEncontradaError):
        uc.ejecutar(_contrato([BOMBA, horno]))
    assert intervalos.llamadas == []


def test_load_id_inexistente_rechaza_sin_escribir() -> None:
    intervalos = IntervalosEnMemoria()
    uc = ImportarIntervalosNilmUseCase(CargasEnMemoria(CARGAS), intervalos)
    fantasma = {
        "load_id": "no-existe",
        "nombre": "Fantasma",
        "intervalos": [_item("2026-11-21T10:00:00Z", "2026-11-21T10:30:00Z", 0.5)],
    }

    with pytest.raises(CargaNoEncontradaError, match="no-existe"):
        uc.ejecutar(_contrato([fantasma]))
    assert intervalos.llamadas == []


def test_load_id_nulo_no_se_inserta_y_se_cuenta() -> None:
    intervalos = IntervalosEnMemoria()
    uc = ImportarIntervalosNilmUseCase(CargasEnMemoria(CARGAS), intervalos)
    sin_firma = {
        "load_id": None,
        "nombre": "Sin firma",
        "intervalos": [
            _item("2026-11-21T12:00:00Z", "2026-11-21T12:20:00Z", 0.3333),
            _item("2026-11-21T13:00:00Z", "2026-11-21T13:10:00Z", 0.1667),
        ],
    }

    resultado = uc.ejecutar(_contrato([BOMBA, sin_firma]))

    assert len(intervalos.llamadas[0]["intervalos"]) == 1
    assert resultado.omitidos_sin_carga == 2


def test_informa_las_filas_que_respeto_por_correccion_humana() -> None:
    intervalos = IntervalosEnMemoria(ya_escritos=1)
    uc = ImportarIntervalosNilmUseCase(CargasEnMemoria(CARGAS), intervalos)
    segunda = {
        "load_id": "carga-bomba",
        "nombre": "Bomba 2",
        "intervalos": [_item("2026-11-21T12:00:00Z", "2026-11-21T12:30:00Z", 0.5)],
    }

    resultado = uc.ejecutar(_contrato([BOMBA, segunda]))

    assert resultado.escritos == 1
    assert resultado.omitidos_por_correccion_humana == 1
    assert resultado.omitidos_sin_carga == 0


def test_intervalos_de_dominio_no_traen_correccion_humana() -> None:
    intervalos = IntervalosEnMemoria()
    uc = ImportarIntervalosNilmUseCase(CargasEnMemoria(CARGAS), intervalos)

    uc.ejecutar(_contrato([BOMBA]))

    intervalo: IntervaloActividadCarga = intervalos.llamadas[0]["intervalos"][0]
    assert intervalo.corregido_por_usuario_id is None
    assert intervalo.corregido_at is None


OTRA_CARGA = {"load_id": "carga-otra-misma-ventana", "nombre": "Otra", "intervalos": []}


def _carga_con_ventana(load_id: str, nombre: str, inicio: str, fin: str, horas: float) -> dict:
    return {"load_id": load_id, "nombre": nombre, "intervalos": [_item(inicio, fin, horas)]}


def test_colision_de_ventana_conserva_la_primera_y_omite_la_segunda() -> None:
    cargas_extra = [_carga("carga-otra-misma-ventana", "Otra")]
    intervalos = IntervalosEnMemoria()
    uc = ImportarIntervalosNilmUseCase(CargasEnMemoria(CARGAS + cargas_extra), intervalos)
    primera = _carga_con_ventana("carga-bomba", "Bomba 2", "2026-11-21T10:00:00Z", "2026-11-21T10:30:00Z", 0.5)
    segunda = _carga_con_ventana(
        "carga-otra-misma-ventana", "Otra", "2026-11-21T10:00:00Z", "2026-11-21T10:30:00Z", 0.5
    )

    resultado = uc.ejecutar(_contrato([primera, segunda]))

    (escrito,) = intervalos.llamadas[0]["intervalos"]
    assert escrito.carga_id == "carga-bomba"
    assert resultado.omitidos_ventana_repetida == 1
    (colision,) = resultado.colisiones
    assert colision.carga_conservada_id == "carga-bomba"
    assert colision.carga_omitida_id == "carga-otra-misma-ventana"
    assert colision.inicio_utc == datetime(2026, 11, 21, 10, 0, tzinfo=timezone.utc)


def test_colision_no_impide_importar_el_resto_del_dia() -> None:
    cargas_extra = [_carga("carga-otra-misma-ventana", "Otra")]
    intervalos = IntervalosEnMemoria()
    uc = ImportarIntervalosNilmUseCase(CargasEnMemoria(CARGAS + cargas_extra), intervalos)
    primera = _carga_con_ventana("carga-bomba", "Bomba 2", "2026-11-21T10:00:00Z", "2026-11-21T10:30:00Z", 0.5)
    segunda = _carga_con_ventana(
        "carga-otra-misma-ventana", "Otra", "2026-11-21T10:00:00Z", "2026-11-21T10:30:00Z", 0.5
    )
    libre = _carga_con_ventana("carga-bomba", "Bomba 2", "2026-11-21T14:00:00Z", "2026-11-21T14:20:00Z", 0.3333)

    resultado = uc.ejecutar(_contrato([primera, segunda, libre]))

    assert len(intervalos.llamadas[0]["intervalos"]) == 2
    assert resultado.escritos == 2
    assert resultado.omitidos_ventana_repetida == 1


def test_sin_colisiones_la_lista_queda_vacia() -> None:
    intervalos = IntervalosEnMemoria()
    uc = ImportarIntervalosNilmUseCase(CargasEnMemoria(CARGAS), intervalos)

    resultado = uc.ejecutar(_contrato([BOMBA]))

    assert resultado.colisiones == ()
    assert resultado.omitidos_ventana_repetida == 0
