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

    def obtener_por_nombre(self, dispositivo_id, nombre):
        return next((c for c in self.cargas if c.dispositivo_id == dispositivo_id and c.nombre == nombre), None)


class IntervalosEnMemoria:
    def __init__(self, ya_escritos: int = 0) -> None:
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
        return len(intervalos) - self.ya_escritos


def _contrato(intervalos: list[dict]) -> ContratoIntervalosNilmDTO:
    return ContratoIntervalosNilmDTO.model_validate(
        {
            "contrato": "nilm.intervalos.v1",
            "dispositivo_id": MEDIDOR,
            "fecha": "2026-11-21",
            "zona_horaria": "America/Argentina/Buenos_Aires",
            "ventana": {"desde": "2026-11-21T03:00:00Z", "hasta": "2026-11-22T03:00:00Z"},
            "intervalos": intervalos,
        }
    )


def _item(carga: str | None, nombre: str, inicio: str, fin: str, duracion: float, **extra) -> dict:
    base = {
        "nombre": nombre,
        "inicio": inicio,
        "fin": fin,
        "duracion_segundos": duracion,
        "potencia_media_kw": 1.2,
        "reactiva_media_kvar": 0.4,
        "energia_kwh": 0.6,
        "confianza": 0.85,
        "origen": "INFERIDA",
    }
    if carga is not None:
        base["carga_id"] = carga
    base.update(extra)
    return base


CARGAS = [_carga("carga-bomba", "Bomba 2"), _carga("carga-otra", "Horno", dispositivo=OTRO_MEDIDOR)]


def test_resuelve_la_carga_por_id_y_convierte_unidades() -> None:
    intervalos = IntervalosEnMemoria()
    uc = ImportarIntervalosNilmUseCase(CargasEnMemoria(CARGAS), intervalos)
    contrato = _contrato([_item("carga-bomba", "Bomba 2", "2026-11-21T10:00:00Z", "2026-11-21T10:30:00Z", 1800.0)])

    uc.ejecutar(contrato)

    (escrito,) = intervalos.llamadas[0]["intervalos"]
    assert escrito.carga_id == "carga-bomba"
    assert escrito.potencia_media_w == pytest.approx(1200.0)
    assert escrito.delta_reactiva_var == pytest.approx(400.0)
    assert escrito.energia_kwh == 0.6
    assert escrito.origen == OrigenClasificacionCarga.INFERIDA


def test_resuelve_la_carga_por_nombre_dentro_del_medidor() -> None:
    intervalos = IntervalosEnMemoria()
    uc = ImportarIntervalosNilmUseCase(CargasEnMemoria(CARGAS), intervalos)
    contrato = _contrato([_item(None, "Bomba 2", "2026-11-21T10:00:00Z", "2026-11-21T10:30:00Z", 1800.0)])

    uc.ejecutar(contrato)

    assert intervalos.llamadas[0]["intervalos"][0].carga_id == "carga-bomba"


def test_reemplaza_la_ventana_del_dia_como_semiabierta() -> None:
    intervalos = IntervalosEnMemoria()
    uc = ImportarIntervalosNilmUseCase(CargasEnMemoria(CARGAS), intervalos)

    uc.ejecutar(_contrato([]))

    llamada = intervalos.llamadas[0]
    assert llamada["desde"] == DESDE and llamada["hasta"] == HASTA
    assert llamada["hasta_exclusivo"] is True
    assert llamada["dispositivo_id"] == MEDIDOR
    assert llamada["intervalos"] == []


def test_carga_de_otro_medidor_rechaza_todo_el_archivo() -> None:
    intervalos = IntervalosEnMemoria()
    uc = ImportarIntervalosNilmUseCase(CargasEnMemoria(CARGAS), intervalos)
    contrato = _contrato(
        [
            _item("carga-bomba", "Bomba 2", "2026-11-21T10:00:00Z", "2026-11-21T10:30:00Z", 1800.0),
            _item("carga-otra", "Horno", "2026-11-21T11:00:00Z", "2026-11-21T11:30:00Z", 1800.0),
        ]
    )

    with pytest.raises(CargaNoEncontradaError):
        uc.ejecutar(contrato)
    assert intervalos.llamadas == []


def test_nombre_inexistente_rechaza_sin_escribir() -> None:
    intervalos = IntervalosEnMemoria()
    uc = ImportarIntervalosNilmUseCase(CargasEnMemoria(CARGAS), intervalos)
    contrato = _contrato([_item(None, "Fantasma", "2026-11-21T10:00:00Z", "2026-11-21T10:30:00Z", 1800.0)])

    with pytest.raises(CargaNoEncontradaError, match="Fantasma"):
        uc.ejecutar(contrato)
    assert intervalos.llamadas == []


def test_informa_cuantos_respeto_las_correcciones_humanas() -> None:
    intervalos = IntervalosEnMemoria(ya_escritos=1)
    uc = ImportarIntervalosNilmUseCase(CargasEnMemoria(CARGAS), intervalos)
    contrato = _contrato(
        [
            _item("carga-bomba", "Bomba 2", "2026-11-21T10:00:00Z", "2026-11-21T10:30:00Z", 1800.0),
            _item("carga-bomba", "Bomba 2", "2026-11-21T12:00:00Z", "2026-11-21T12:30:00Z", 1800.0),
        ]
    )

    resultado = uc.ejecutar(contrato)

    assert resultado.escritos == 1
    assert resultado.omitidos_por_correccion_humana == 1


def test_no_pisa_ni_cuenta_intervalos_que_quedan_fuera_del_dia() -> None:
    # El contrato ya rechaza intervalos fuera del día; esto cubre que el caso de uso no
    # cambie la ventana que pasa al repositorio.
    intervalos = IntervalosEnMemoria()
    uc = ImportarIntervalosNilmUseCase(CargasEnMemoria(CARGAS), intervalos)

    uc.ejecutar(_contrato([]))

    assert intervalos.llamadas[0]["desde"] == DESDE


def test_intervalo_de_dominio_no_trae_id_ni_correccion() -> None:
    intervalos = IntervalosEnMemoria()
    uc = ImportarIntervalosNilmUseCase(CargasEnMemoria(CARGAS), intervalos)
    contrato = _contrato([_item("carga-bomba", "Bomba 2", "2026-11-21T10:00:00Z", "2026-11-21T10:30:00Z", 1800.0)])

    uc.ejecutar(contrato)

    intervalo: IntervaloActividadCarga = intervalos.llamadas[0]["intervalos"][0]
    assert intervalo.id is None
    assert intervalo.corregido_por_usuario_id is None
    assert intervalo.inicio_at == datetime(2026, 11, 21, 10, 0, tzinfo=timezone.utc)
