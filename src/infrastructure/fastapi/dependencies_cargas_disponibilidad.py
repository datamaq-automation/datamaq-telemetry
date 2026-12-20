"""src/infrastructure/fastapi/dependencies_cargas_disponibilidad.py."""

from typing import Annotated

from fastapi import Depends
from sqlalchemy.orm import Session

from src.adapters.gateways.mqtt_comando_rafaga import MqttComandoRafagaGateway
from src.application.use_cases.analizar_consumo import AnalizarConsumoUseCase
from src.application.use_cases.atribuir_consumo import AtribuirConsumoUseCase
from src.application.use_cases.caracterizar_carga import CaracterizarCargaUseCase
from src.application.use_cases.exportar_cargas import ExportarCargasUseCase
from src.application.use_cases.exportar_disponibilidad import ExportarDisponibilidadUseCase
from src.application.use_cases.gestionar_cargas import GestionarCargasUseCase
from src.application.use_cases.gestionar_disponibilidad import GestionarDisponibilidadUseCase
from src.application.use_cases.gestionar_maquinas import GestionarMaquinasUseCase
from src.application.use_cases.ingesta.registro_campanas import registro_campanas_activas
from src.application.use_cases.ingestar_nilm_disponibilidad import IngestarNilmDisponibilidadUseCase
from src.infrastructure.sqlalchemy.database import get_db_session
from src.infrastructure.sqlalchemy.mysql_repositories import (
    MySQLCampanasRepository,
    MySQLCargasRepository,
    MySQLEventosDisponibilidadRepository,
    MySQLIntervalosActividadRepository,
    MySQLMaquinasRepository,
    MySQLParadasProgramadasRepository,
    MySQLSeriePotenciaRepository,
    MySQLTelemetriaRepository,
)


def _deps():
    from src.infrastructure.fastapi import dependencies as deps

    return deps


def get_exportar_disponibilidad_use_case(
    db: Annotated[Session, Depends(get_db_session)],
) -> ExportarDisponibilidadUseCase:
    return ExportarDisponibilidadUseCase(
        repo_maquinas=MySQLMaquinasRepository(db), repo_eventos=MySQLEventosDisponibilidadRepository(db)
    )


def get_exportar_cargas_use_case(db: Annotated[Session, Depends(get_db_session)]) -> ExportarCargasUseCase:
    return ExportarCargasUseCase(
        repo_cargas=MySQLCargasRepository(db), repo_intervalos=MySQLIntervalosActividadRepository(db)
    )


def get_maquinas_use_case(
    db: Annotated[Session, Depends(get_db_session)],
) -> GestionarMaquinasUseCase:
    deps = _deps()
    return GestionarMaquinasUseCase(
        MySQLMaquinasRepository(db),
        MySQLTelemetriaRepository(db),
        deps.repo_dispositivos_resuelto(db),
        deps.repo_organizaciones_resuelto(db),
    )


def get_cargas_use_case(
    db: Annotated[Session, Depends(get_db_session)],
) -> GestionarCargasUseCase:
    return GestionarCargasUseCase(MySQLCargasRepository(db))


def get_caracterizacion_use_case(
    db: Annotated[Session, Depends(get_db_session)],
) -> CaracterizarCargaUseCase:
    deps = _deps()
    return CaracterizarCargaUseCase(
        repo_campanas=MySQLCampanasRepository(db),
        repo_cargas=MySQLCargasRepository(db),
        repo_dispositivos=deps.repo_dispositivos_resuelto(db),
        registro=registro_campanas_activas,
        comando_rafaga=MqttComandoRafagaGateway(deps.get_mqtt_listener()),
    )


def get_atribucion_use_case(
    db: Annotated[Session, Depends(get_db_session)],
) -> AtribuirConsumoUseCase:
    return AtribuirConsumoUseCase(
        repo_serie=MySQLSeriePotenciaRepository(db),
        repo_cargas=MySQLCargasRepository(db),
        repo_intervalos=MySQLIntervalosActividadRepository(db),
    )


def get_analisis_consumo_use_case(
    db: Annotated[Session, Depends(get_db_session)],
) -> AnalizarConsumoUseCase:
    return AnalizarConsumoUseCase(MySQLSeriePotenciaRepository(db))


def get_disponibilidad_use_case(db: Annotated[Session, Depends(get_db_session)]) -> GestionarDisponibilidadUseCase:  # fmt: skip
    deps = _deps()
    return GestionarDisponibilidadUseCase(
        MySQLMaquinasRepository(db),
        MySQLEventosDisponibilidadRepository(db),
        MySQLParadasProgramadasRepository(db),
        deps.repo_dispositivos_resuelto(db),
        deps.repo_organizaciones_resuelto(db),
    )


def get_ingestar_nilm_disponibilidad_use_case(
    db: Annotated[Session, Depends(get_db_session)],
) -> IngestarNilmDisponibilidadUseCase:
    return IngestarNilmDisponibilidadUseCase(MySQLMaquinasRepository(db), MySQLEventosDisponibilidadRepository(db))
