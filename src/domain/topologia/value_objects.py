"""src/domain/topologia/value_objects.py — Value Objects puros del dominio de topología."""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum

from src.domain.topologia.exceptions import (
    CoordenadasInvalidasError,
    CuitInvalidoError,
    EmailInvalidoError,
    TensionNominalInvalidaError,
)

_REGEX_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_PREFIJOS_CUIT_VALIDOS = {"20", "23", "24", "27", "30", "33", "34"}
_MULTIPLICADORES_CUIT = (5, 4, 3, 2, 7, 6, 5, 4, 3, 2)


@dataclass(frozen=True)
class CUIT:
    """Clave Única de Identificación Tributaria (AFIP, Argentina).

    Invariante: 11 dígitos, prefijo válido y dígito verificador calculado por Módulo 11.
    """

    valor: str

    def __post_init__(self) -> None:
        raw = re.sub(r"[^\d]", "", str(self.valor or "")).strip()
        if len(raw) != 11:
            raise CuitInvalidoError(
                f"El CUIT debe contener exactamente 11 dígitos numéricos, recibido: '{self.valor}'."
            )

        prefijo = raw[:2]
        if prefijo not in _PREFIJOS_CUIT_VALIDOS:
            raise CuitInvalidoError(f"Prefijo de CUIT '{prefijo}' no reconocido por normativa tributaria.")

        esperado = self._calcular_digito_verificador(raw[:10])
        actual = int(raw[10])
        if actual != esperado:
            raise CuitInvalidoError(f"Dígito verificador de CUIT inválido (esperado: {esperado}, recibido: {actual}).")

        object.__setattr__(self, "valor", raw)

    @staticmethod
    def _calcular_digito_verificador(base: str) -> int:
        acumulado = sum(int(digito) * m for digito, m in zip(base, _MULTIPLICADORES_CUIT, strict=True))
        resto = acumulado % 11
        if resto == 0:
            return 0
        if resto == 1:
            return 9
        return 11 - resto

    @property
    def formateado(self) -> str:
        """Devuelve el CUIT en formato XX-XXXXXXXX-X."""
        return f"{self.valor[:2]}-{self.valor[2:10]}-{self.valor[10:]}"

    def __str__(self) -> str:
        return self.formateado


@dataclass(frozen=True)
class EmailContacto:
    """Correo electrónico de contacto institucional/técnico."""

    valor: str

    def __post_init__(self) -> None:
        limpio = str(self.valor or "").strip().lower()
        if not _REGEX_EMAIL.match(limpio):
            raise EmailInvalidoError(f"Formato de correo electrónico inválido: '{self.valor}'.")
        object.__setattr__(self, "valor", limpio)

    def __str__(self) -> str:
        return self.valor


@dataclass(frozen=True)
class CoordenadasPlano2D:
    """Posicionamiento relativo porcentual (0.0% a 100.0%) sobre el layout de la planta."""

    x: float
    y: float

    def __post_init__(self) -> None:
        try:
            x_val = float(self.x)
            y_val = float(self.y)
        except (TypeError, ValueError):
            raise CoordenadasInvalidasError("Las coordenadas deben ser números reales.") from None

        if not (0.0 <= x_val <= 100.0) or not (0.0 <= y_val <= 100.0):
            raise CoordenadasInvalidasError(
                f"Las coordenadas deben estar en el rango [0.0, 100.0]%. Recibido: x={x_val}, y={y_val}."
            )
        object.__setattr__(self, "x", round(x_val, 4))
        object.__setattr__(self, "y", round(y_val, 4))


@dataclass(frozen=True)
class DimensionPlano2D:
    """Dimensiones relativas porcentuales (0.0% a 100.0%) de una zona de planta."""

    ancho: float
    alto: float

    def __post_init__(self) -> None:
        try:
            ancho_val = float(self.ancho)
            alto_val = float(self.alto)
        except (TypeError, ValueError):
            raise CoordenadasInvalidasError("Las dimensiones deben ser números reales.") from None

        if not (0.0 <= ancho_val <= 100.0) or not (0.0 <= alto_val <= 100.0):
            raise CoordenadasInvalidasError(
                f"Las dimensiones deben estar en el rango [0.0, 100.0]%. Recibido: ancho={ancho_val}, alto={alto_val}."
            )
        object.__setattr__(self, "ancho", round(ancho_val, 4))
        object.__setattr__(self, "alto", round(alto_val, 4))


@dataclass(frozen=True)
class TensionNominal:
    """Tensión nominal eficaz de operación en Voltios (V) según IEC 60038."""

    voltios: float

    def __post_init__(self) -> None:
        try:
            v = float(self.voltios)
        except (TypeError, ValueError):
            raise TensionNominalInvalidaError("La tensión nominal debe ser un número real.") from None

        if v <= 0.0:
            raise TensionNominalInvalidaError(f"La tensión nominal debe ser estrictamente positiva. Recibido: {v} V.")
        object.__setattr__(self, "voltios", round(v, 2))

    @property
    def es_baja_tension(self) -> bool:
        """Baja Tensión (BT): <= 1000 V en corriente alterna."""
        return self.voltios <= 1000.0

    @property
    def es_media_tension(self) -> bool:
        """Media Tensión (MT): > 1000 V y <= 33000 V."""
        return 1000.0 < self.voltios <= 33000.0

    def __str__(self) -> str:
        if self.voltios >= 1000.0:
            return f"{self.voltios / 1000.0:.1f} kV"
        return f"{self.voltios:.0f} V"


class TipoActivoElectrico(str, Enum):
    """Categorización topológica de activos en el diagrama unifilar."""

    ACOMETIDA = "ACOMETIDA"
    TRANSFORMADOR = "TRANSFORMADOR"
    TGBT = "TGBT"
    TABLERO_SECCIONAL = "TABLERO_SECCIONAL"
    MAQUINA = "MAQUINA"
    BANCO_CAPACITORES = "BANCO_CAPACITORES"
    LINEA_DISTRIBUCION = "LINEA_DISTRIBUCION"
