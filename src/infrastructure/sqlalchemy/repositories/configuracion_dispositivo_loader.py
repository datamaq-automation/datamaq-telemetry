"""src/infrastructure/sqlalchemy/repositories/configuracion_dispositivo_loader.py — Cargador SQL de calibración TI."""

from collections.abc import Callable

from sqlalchemy.orm import Session

from src.application.services.repositorio_configuracion_dispositivo import ConfiguracionCalibracionDispositivo
from src.infrastructure.sqlalchemy.models import DeviceModel


def crear_cargador_sql(session_factory: Callable[[], Session]):
    """Cargador con sesión corta por carga (solo se invoca al expirar el TTL, no por mensaje)."""

    def cargar(mac_normalizada: str, medidor_id: int) -> ConfiguracionCalibracionDispositivo | None:
        db = session_factory()
        try:
            for dev in db.query(DeviceModel).filter(DeviceModel.medidor_id == medidor_id).all():
                mac = str(dev.device_uid).replace(":", "").replace("-", "").strip().upper()
                if mac == mac_normalizada:
                    return ConfiguracionCalibracionDispositivo(
                        orden_fases=dev.orden_fases,
                        invertido=bool(dev.invertido),
                        polaridad_ti=dev.polaridad_ti,
                        offsets_angulares=dev.offsets_angulares,
                        ct_ratio=dev.ct_ratio,
                    )
            return None
        finally:
            db.close()

    return cargar
