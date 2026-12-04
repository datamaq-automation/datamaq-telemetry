"""tests/unit/test_origen_medida_contactor.py — Origen MEDIDA_CONTACTOR de una firma (issue #289, punto 5).

Solo se define el valor. No hay transición automática: CONFIRMADA sigue significando validación humana.
"""

from collections.abc import Iterator
from datetime import datetime, timezone
from decimal import Decimal
from functools import partial

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from src.application.dtos.carga_dto import ConfirmarFirmaRequestDTO
from src.application.use_cases.exportar_firmas_confirmadas import ExportarFirmasConfirmadasUseCase
from src.application.use_cases.gestionar_cargas import GestionarCargasUseCase
from src.application.use_cases.proponer_firmas_inferidas import ProponerFirmasInferidasUseCase
from src.domain.cargas.entities import Carga
from src.domain.cargas.exceptions import FirmaNoConfirmableError, SinFirmasConfirmadasError
from src.domain.cargas.value_objects import CargaCandidata, FirmaCarga, OrigenFirma
from src.infrastructure.sqlalchemy.models import Base
from src.infrastructure.sqlalchemy.models_cargas import LoadModel
from src.infrastructure.sqlalchemy.repositories.cargas_repository import MySQLCargasRepository
from tests.fakes.cargas import FakeCargasRepo

RepositorioCargasEnMemoria = partial(FakeCargasRepo, copiar=True)

MEDIDOR = "medidor"
AHORA = datetime(2026, 11, 22, 12, 0, tzinfo=timezone.utc)


def _firma(origen: OrigenFirma) -> FirmaCarga:
    return FirmaCarga(potencia_w=37000.0, dispersion_w=2000.0, duracion_encendido_s=600.0, origen=origen)


def _carga(id_: str, origen: OrigenFirma) -> Carga:
    return Carga(id=id_, dispositivo_id=MEDIDOR, nombre=f"Motor {id_}", firma=_firma(origen))


@pytest.fixture()
def db() -> Iterator[Session]:
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    try:
        yield session
    finally:
        session.close()


def test_el_valor_existe_y_entra_en_la_columna_de_origen() -> None:
    assert OrigenFirma.MEDIDA_CONTACTOR.value == "MEDIDA_CONTACTOR"
    assert len(OrigenFirma.MEDIDA_CONTACTOR.value) <= 20  # signature_source es VARCHAR(20)


def test_confirmada_sigue_significando_validacion_humana() -> None:
    assert OrigenFirma.CONFIRMADA != OrigenFirma.MEDIDA_CONTACTOR
    assert OrigenFirma.CONFIRMADA.value == "CONFIRMADA"


def test_el_exportador_no_toma_una_firma_medida_como_referencia() -> None:
    repo = RepositorioCargasEnMemoria(_carga("medida", OrigenFirma.MEDIDA_CONTACTOR))

    # Sin ninguna CONFIRMADA no hay catálogo: la medida por contacto no cuenta como referencia.
    with pytest.raises(SinFirmasConfirmadasError):
        ExportarFirmasConfirmadasUseCase(repo).ejecutar(MEDIDOR)


def test_no_hay_transicion_automatica_a_confirmada() -> None:
    repo = RepositorioCargasEnMemoria(_carga("medida", OrigenFirma.MEDIDA_CONTACTOR))

    with pytest.raises(FirmaNoConfirmableError):
        GestionarCargasUseCase(repo).confirmar_firma("medida", _dto_vacio())


def test_una_inferencia_no_pisa_una_firma_medida_por_contactor() -> None:
    carga = _carga("medida", OrigenFirma.MEDIDA_CONTACTOR)
    repo = RepositorioCargasEnMemoria(carga)
    protegidas: list[str] = []
    actualizadas: list[str] = []

    ProponerFirmasInferidasUseCase(repo, descubridor=None)._procesar_candidata_emparejada(  # type: ignore[arg-type]
        carga, _candidata(), AHORA, actualizadas, protegidas
    )

    assert protegidas == ["Motor medida"]
    assert actualizadas == []


def test_firma_medida_se_guarda_y_vuelve_con_su_origen(db: Session) -> None:
    repo = MySQLCargasRepository(db)
    repo.guardar(_carga("medida", OrigenFirma.MEDIDA_CONTACTOR))

    leida = repo.obtener_por_id("medida")

    assert leida is not None and leida.firma is not None
    assert leida.firma.origen is OrigenFirma.MEDIDA_CONTACTOR
    assert db.query(LoadModel.signature_source).filter(LoadModel.id == "medida").scalar() == "MEDIDA_CONTACTOR"
    assert Decimal(str(leida.firma.potencia_w)) == Decimal("37000")


def _dto_vacio() -> ConfirmarFirmaRequestDTO:
    return ConfirmarFirmaRequestDTO()


def _candidata() -> CargaCandidata:
    return CargaCandidata(
        potencia_w=37000.0,
        dispersion_w=2000.0,
        encendidos=5,
        apagados=5,
        ciclos_por_dia=4.0,
        on_off=True,
    )
