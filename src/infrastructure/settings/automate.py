"""src/infrastructure/settings/automate.py — Ajustes del Automate 24V-4M. `Settings` los hereda."""

from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings

from src.domain.automate.value_objects import VariablesAutomate


class AjustesAutomate(BaseSettings):
    # Desvío máximo entre el reloj del Automate y el del servidor antes de marcar un estado (issue #289).
    AUTOMATE_DESVIO_MAX_S: float = 5.0
    # Zona horaria del equipo para las marcas `t` sin zona (issue #291). Clave IANA, p. ej. America/Argentina/Buenos_Aires.
    AUTOMATE_TZ: str = "UTC"
    # Ids de variable del diagrama en `data/up` (#540, #546): acumulado total y diario, y eventos digitales
    # como `variable:canal` separados por coma. Cambiar el diagrama puede renumerarlos.
    AUTOMATE_VARIABLE_TOTAL: int = 101
    AUTOMATE_VARIABLE_DIARIO: int = 105
    AUTOMATE_VARIABLES_DIGITALES: str = ""

    @field_validator("AUTOMATE_TZ")
    @classmethod
    def validar_automate_tz(cls, v: str) -> str:
        try:
            ZoneInfo(v)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError(f"AUTOMATE_TZ no es una zona IANA válida: {v!r}") from exc
        return v

    @model_validator(mode="after")
    def validar_variables_automate(self) -> "AjustesAutomate":
        try:
            _ = self.variables_automate
        except ValueError as exc:
            raise ValueError(
                "AUTOMATE_VARIABLE_TOTAL, AUTOMATE_VARIABLE_DIARIO o AUTOMATE_VARIABLES_DIGITALES inválidas"
            ) from exc
        return self

    @property
    def variables_automate(self) -> VariablesAutomate:
        return VariablesAutomate(
            total=self.AUTOMATE_VARIABLE_TOTAL,
            diario=self.AUTOMATE_VARIABLE_DIARIO,
            digitales=VariablesAutomate.interpretar_digitales(self.AUTOMATE_VARIABLES_DIGITALES),
        )
