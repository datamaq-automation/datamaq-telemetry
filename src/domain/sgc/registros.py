"""src/domain/sgc/registros.py — Agregado RegistroSgc: borrador editable y cierre inmutable (#260)."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from enum import Enum
from typing import Any

from src.domain.sgc.exceptions import (
    DatosRegistroInvalidosError,
    RegistroCerradoError,
    RegistroIncompletoError,
    RegistroNoReemplazableError,
)
from src.domain.sgc.plantillas_registros import (
    PlantillaRegistro,
    TipoRegistroSgc,
    plantilla_de_version,
    plantilla_vigente,
)
from src.domain.sgc.validacion_registros import problemas_para_liberar, validar_datos


class EstadoRegistroSgc(str, Enum):
    BORRADOR = "BORRADOR"
    LIBERADO = "LIBERADO"
    NO_LIBERADO = "NO_LIBERADO"


def _al_segundo(momento: datetime) -> datetime:
    """MySQL guarda DATETIME sin microsegundos: se truncan antes, para que la huella se pueda volver a calcular."""
    return momento.astimezone(timezone.utc).replace(microsecond=0)


def _validados(plantilla: PlantillaRegistro, datos: Mapping[str, Any]) -> dict[str, Any]:
    problemas = validar_datos(plantilla, datos)
    if problemas:
        raise DatosRegistroInvalidosError(problemas)
    return dict(datos)


@dataclass(frozen=True)
class RegistroSgc:
    id: str
    tipo: TipoRegistroSgc
    plantilla_version: str
    planta_id: str
    dispositivo_id: str
    creado_por: str
    creado_en: datetime
    actualizado_en: datetime
    estado: EstadoRegistroSgc = EstadoRegistroSgc.BORRADOR
    datos: Mapping[str, Any] = field(default_factory=dict)
    cerrado_por: str | None = None
    cerrado_en: datetime | None = None
    motivo_no_liberado: str | None = None
    reemplaza_a_id: str | None = None
    motivo_reemplazo: str | None = None
    sha256: str | None = None

    @classmethod
    def crear(
        cls,
        *,
        registro_id: str,
        tipo: TipoRegistroSgc,
        planta_id: str,
        dispositivo_id: str,
        datos: Mapping[str, Any],
        actor: str,
        ahora: datetime,
    ) -> RegistroSgc:
        plantilla = plantilla_vigente(tipo)
        momento = _al_segundo(ahora)
        return cls(
            id=registro_id,
            tipo=tipo,
            plantilla_version=plantilla.version,
            planta_id=planta_id,
            dispositivo_id=dispositivo_id,
            datos=_validados(plantilla, {k: v for k, v in datos.items() if v is not None}),
            creado_por=actor,
            creado_en=momento,
            actualizado_en=momento,
        )

    @property
    def plantilla(self) -> PlantillaRegistro:
        return plantilla_de_version(self.tipo, self.plantilla_version)

    @property
    def esta_cerrado(self) -> bool:
        return self.estado is not EstadoRegistroSgc.BORRADOR

    def _exigir_borrador(self) -> None:
        if self.esta_cerrado:
            raise RegistroCerradoError(self.id)

    def editar(self, cambios: Mapping[str, Any], ahora: datetime) -> RegistroSgc:
        """Aplica solo los campos enviados; `None` borra el campo."""
        self._exigir_borrador()
        combinados = {**self.datos, **cambios}
        datos = _validados(self.plantilla, {k: v for k, v in combinados.items() if v is not None})
        desconocidos = {k: v for k, v in cambios.items() if self.plantilla.campo(k) is None}
        _validados(self.plantilla, desconocidos)
        return replace(self, datos=datos, actualizado_en=_al_segundo(ahora))

    def liberar(self, actor: str, ahora: datetime) -> RegistroSgc:
        self._exigir_borrador()
        problemas = problemas_para_liberar(self.plantilla, self.datos)
        if problemas:
            raise RegistroIncompletoError(problemas)
        return self._cerrar(EstadoRegistroSgc.LIBERADO, actor, ahora, None)

    def no_liberar(self, motivo: str, actor: str, ahora: datetime) -> RegistroSgc:
        self._exigir_borrador()
        return self._cerrar(EstadoRegistroSgc.NO_LIBERADO, actor, ahora, motivo)

    def _cerrar(self, estado: EstadoRegistroSgc, actor: str, ahora: datetime, motivo: str | None) -> RegistroSgc:
        momento = _al_segundo(ahora)
        cerrado = replace(
            self,
            estado=estado,
            cerrado_por=actor,
            cerrado_en=momento,
            actualizado_en=momento,
            motivo_no_liberado=motivo,
        )
        return replace(cerrado, sha256=cerrado.calcular_sha256())

    def crear_reemplazo(self, *, registro_id: str, motivo: str, actor: str, ahora: datetime) -> RegistroSgc:
        """Borrador nuevo con los datos del original que siguen existiendo en la plantilla vigente."""
        if not self.esta_cerrado:
            raise RegistroNoReemplazableError("Un borrador se edita: solo se reemplaza un registro cerrado.")
        vigente = plantilla_vigente(self.tipo)
        nuevo = RegistroSgc.crear(
            registro_id=registro_id,
            tipo=self.tipo,
            planta_id=self.planta_id,
            dispositivo_id=self.dispositivo_id,
            datos={k: v for k, v in self.datos.items() if vigente.campo(k) is not None},
            actor=actor,
            ahora=ahora,
        )
        return replace(nuevo, reemplaza_a_id=self.id, motivo_reemplazo=motivo)

    def calcular_sha256(self) -> str:
        contenido = {
            "id": self.id,
            "tipo": self.tipo.value,
            "plantilla_version": self.plantilla_version,
            "planta_id": self.planta_id,
            "dispositivo_id": self.dispositivo_id,
            "estado": self.estado.value,
            "datos": dict(self.datos),
            "creado_por": self.creado_por,
            "creado_en": self.creado_en.isoformat(),
            "cerrado_por": self.cerrado_por,
            "cerrado_en": self.cerrado_en.isoformat() if self.cerrado_en else None,
            "motivo_no_liberado": self.motivo_no_liberado,
            "reemplaza_a_id": self.reemplaza_a_id,
            "motivo_reemplazo": self.motivo_reemplazo,
        }
        canonico = json.dumps(contenido, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
        return hashlib.sha256(canonico.encode("utf-8")).hexdigest()

    @property
    def integridad_verificada(self) -> bool | None:
        """`None` en un borrador; `False` si el contenido guardado ya no coincide con la huella del cierre."""
        return self.calcular_sha256() == self.sha256 if self.esta_cerrado else None
