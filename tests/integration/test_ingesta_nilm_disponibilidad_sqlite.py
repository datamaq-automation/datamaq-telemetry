"""tests/integration/test_ingesta_nilm_disponibilidad_sqlite.py — Integración SQLite de ingesta idempotente NILM en machine_availability_events (datamaq#208)."""

from datetime import datetime, timezone

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from src.application.dtos.intervalos_nilm_dto import ContratoIntervalosNilmDTO
from src.application.use_cases.ingestar_nilm_disponibilidad import IngestarNilmDisponibilidadUseCase
from src.domain.disponibilidad.entities import EventoDisponibilidad
from src.domain.disponibilidad.value_objects import EstadoMaquina, OrigenClasificacion
from src.infrastructure.sqlalchemy.models import (
    DeviceModel,
    FacilityModel,
    MachineAvailabilityEventModel,
    MachineModel,
    OrganizationModel,
)
from src.infrastructure.sqlalchemy.repositories.disponibilidad_repository import (
    MySQLEventosDisponibilidadRepository,
    MySQLMaquinasRepository,
)
from tests.helpers.esquema import crear_esquema


def _crear_sesion_con_maquina():
    engine = create_engine("sqlite:///:memory:")
    crear_esquema(engine)
    db = sessionmaker(bind=engine)()
    db.add(OrganizationModel(id="org-1", nombre="Org Test"))
    db.add(FacilityModel(id="planta-1", organization_id="org-1", name="Planta 1"))
    db.add(DeviceModel(id="dev-1", facility_id="planta-1", device_uid="AA:BB:CC:DD:EE:FF", name="Medidor 1"))
    db.add(MachineModel(id="maq-1", device_id="dev-1", name="Compresor 1"))
    db.commit()
    return db


def test_ingesta_nilm_disponibilidad_idempotente_en_sqlite():
    db = _crear_sesion_con_maquina()
    try:
        repo_m = MySQLMaquinasRepository(db)
        repo_e = MySQLEventosDisponibilidadRepository(db)

        # Evento previo de REGLA en el mismo día no debe ser eliminado por NILM
        repo_e.guardar(
            EventoDisponibilidad(
                id=None,
                maquina_id="maq-1",
                estado=EstadoMaquina.PARADA,
                inicio_at=datetime(2026, 11, 28, 4, 0, tzinfo=timezone.utc),
                fin_at=datetime(2026, 11, 28, 5, 0, tzinfo=timezone.utc),
                origen=OrigenClasificacion.REGLA,
            )
        )

        contrato = ContratoIntervalosNilmDTO.model_validate(
            {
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
                "cargas": [
                    {
                        "load_id": "maq-1",
                        "nombre": "Compresor 1",
                        "intervalos": [
                            {
                                "inicio_utc": "2026-11-28T10:00:00Z",
                                "fin_utc": "2026-11-28T11:30:00Z",
                                "horas": 1.5,
                                "energia_kwh_medida": 18.0,
                                "potencia_media_kw": 12.0,
                                "delta_reactiva_kvar": 2.4,
                                "confianza": 0.95,
                                "origen": "INFERIDA",
                            }
                        ],
                    }
                ],
            }
        )

        uc = IngestarNilmDisponibilidadUseCase(repo_m, repo_e)
        r1 = uc.ejecutar(contrato)
        assert r1.eventos_insertados == 1
        assert r1.eventos_eliminados == 0

        r2 = uc.ejecutar(contrato)
        assert r2.eventos_eliminados == 1
        assert r2.eventos_insertados == 1

        filas = db.query(MachineAvailabilityEventModel).filter_by(machine_id="maq-1").all()
        assert len(filas) == 2
        origenes = sorted(f.origin for f in filas)
        assert origenes == ["NILM", "REGLA"]
    finally:
        db.close()
