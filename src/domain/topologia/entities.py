"""src/domain/topologia/entities.py — Agregados y entidades del dominio de topología."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime, timezone

from src.domain.topologia.exceptions import (
    DispositivoLayoutNoEncontradoError,
    InvariantePlantaError,
    JerarquiaCiclicaError,
    ZonaNoEncontradaError,
)
from src.domain.topologia.value_objects import (
    CUIT,
    CoordenadasPlano2D,
    DimensionPlano2D,
    EmailContacto,
    TensionNominal,
    TipoActivoElectrico,
)


def _ahora_utc() -> datetime:
    return datetime.now(timezone.utc)


def generar_slug_planta(nombre: str) -> str:
    """Genera un slug normalizado URL-safe a partir del nombre de la planta."""
    normalizado = unicodedata.normalize("NFKD", str(nombre or "")).encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"\s+", "-", normalizado.strip().lower())
    slug = re.sub(r"[^a-z0-9-]", "", slug)
    return re.sub(r"-{2,}", "-", slug).strip("-")


@dataclass
class Organizacion:
    """Raíz de Agregado (Aggregate Root) para la identidad legal y comercial del cliente."""

    id: str
    nombre: str
    cuit: CUIT | None = None
    email_contacto: EmailContacto | None = None
    telefono_contacto: str | None = None
    es_cooperativa: bool = False
    creado_en: datetime = field(default_factory=_ahora_utc)
    actualizado_en: datetime = field(default_factory=_ahora_utc)

    def __post_init__(self) -> None:
        self.nombre = str(self.nombre or "").strip()
        if not self.nombre:
            raise InvariantePlantaError("El nombre de la organización no puede estar vacío.")

    def actualizar_datos_contacto(
        self,
        cuit: CUIT | None = None,
        email: EmailContacto | None = None,
        telefono: str | None = None,
    ) -> None:
        if cuit is not None:
            self.cuit = cuit
        if email is not None:
            self.email_contacto = email
        if telefono is not None:
            self.telefono_contacto = telefono.strip() if telefono.strip() else None
        self.actualizado_en = _ahora_utc()


@dataclass(frozen=True)
class ZonaPlanta:
    """Entidad hija del agregado Planta que delimita un área física en el plano."""

    id: str
    nombre: str
    posicion: CoordenadasPlano2D
    dimension: DimensionPlano2D

    def __post_init__(self) -> None:
        if not str(self.nombre or "").strip():
            raise InvariantePlantaError("El nombre de la zona no puede estar vacío.")


@dataclass(frozen=True)
class DispositivoLayout:
    """Entidad hija del agregado Planta que posiciona un medidor/sensor en el plano 2D."""

    id: str
    device_id: str
    posicion: CoordenadasPlano2D
    zona_id: str | None = None

    def __post_init__(self) -> None:
        if not str(self.device_id or "").strip():
            raise InvariantePlantaError("El ID de dispositivo es requerido para el layout.")


class Planta:
    """Raíz de Agregado (Aggregate Root) que gobierna la estructura física, zonas y layout 2D."""

    def __init__(
        self,
        id: str,
        organizacion_id: str,
        nombre: str,
        slug: str | None = None,
        direccion: str | None = None,
        latitud: float | None = None,
        longitud: float | None = None,
        layout_svg_url: str | None = None,
        zonas: list[ZonaPlanta] | None = None,
        dispositivos_layout: list[DispositivoLayout] | None = None,
        creado_en: datetime | None = None,
        actualizado_en: datetime | None = None,
    ) -> None:
        self._id = str(id).strip()
        self._organizacion_id = str(organizacion_id).strip()
        self._nombre = str(nombre or "").strip()
        if not self._nombre:
            raise InvariantePlantaError("El nombre de la planta no puede estar vacío.")

        self._slug = generar_slug_planta(str(slug).strip()) if slug else generar_slug_planta(self._nombre)
        self._direccion = direccion.strip() if direccion else None
        self._latitud = latitud
        self._longitud = longitud
        self._layout_svg_url = layout_svg_url.strip() if layout_svg_url else None
        self._creado_en = creado_en or _ahora_utc()
        self._actualizado_en = actualizado_en or _ahora_utc()

        # Colecciones internas encapsuladas gobernadas por la raíz
        self._zonas: dict[str, ZonaPlanta] = {}
        if zonas:
            for z in zonas:
                self.agregar_zona(z)

        self._dispositivos_layout: dict[str, DispositivoLayout] = {}
        if dispositivos_layout:
            for d in dispositivos_layout:
                self._dispositivos_layout[d.device_id] = d

    @property
    def id(self) -> str:
        return self._id

    @property
    def organizacion_id(self) -> str:
        return self._organizacion_id

    @property
    def nombre(self) -> str:
        return self._nombre

    @property
    def slug(self) -> str:
        return self._slug

    @property
    def direccion(self) -> str | None:
        return self._direccion

    @property
    def latitud(self) -> float | None:
        return self._latitud

    @property
    def longitud(self) -> float | None:
        return self._longitud

    @property
    def layout_svg_url(self) -> str | None:
        return self._layout_svg_url

    @property
    def creado_en(self) -> datetime:
        return self._creado_en

    @property
    def actualizado_en(self) -> datetime:
        return self._actualizado_en

    @property
    def zonas(self) -> tuple[ZonaPlanta, ...]:
        return tuple(self._zonas.values())

    @property
    def dispositivos_layout(self) -> tuple[DispositivoLayout, ...]:
        return tuple(self._dispositivos_layout.values())

    # --- Métodos de mutación protegidos por invariantes de Agregado ---

    def agregar_zona(self, zona: ZonaPlanta) -> None:
        """Agrega o reemplaza una zona asegurando que su identificador sea válido."""
        if not zona.id:
            raise InvariantePlantaError("La zona requiere un ID unívoco.")
        self._zonas[zona.id] = zona
        self._actualizado_en = _ahora_utc()

    def eliminar_zona(self, zona_id: str) -> None:
        """Elimina una zona y desvincula cualquier dispositivo asignado a ella."""
        if zona_id not in self._zonas:
            raise ZonaNoEncontradaError(f"Zona con ID '{zona_id}' no encontrada en la planta '{self.nombre}'.")
        del self._zonas[zona_id]

        # Desvincular dispositivos asignados a la zona eliminada para preservar consistencia
        for dev_id, d in list(self._dispositivos_layout.items()):
            if d.zona_id == zona_id:
                self._dispositivos_layout[dev_id] = DispositivoLayout(
                    id=d.id,
                    device_id=d.device_id,
                    posicion=d.posicion,
                    zona_id=None,
                )
        self._actualizado_en = _ahora_utc()

    def posicionar_dispositivo(
        self,
        device_id: str,
        posicion: CoordenadasPlano2D,
        zona_id: str | None = None,
        layout_id: str | None = None,
    ) -> None:
        """Posiciona o actualiza la ubicación de un dispositivo en el layout."""
        if zona_id and zona_id not in self._zonas:
            raise ZonaNoEncontradaError(
                f"No se puede asignar el dispositivo a la zona '{zona_id}' porque no existe en la planta."
            )
        lid = layout_id or f"lay_{device_id}"
        self._dispositivos_layout[device_id] = DispositivoLayout(
            id=lid,
            device_id=device_id,
            posicion=posicion,
            zona_id=zona_id,
        )
        self._actualizado_en = _ahora_utc()

    def remover_dispositivo_layout(self, device_id: str) -> None:
        """Remueve un dispositivo del plano de planta."""
        if device_id not in self._dispositivos_layout:
            raise DispositivoLayoutNoEncontradoError(
                f"Dispositivo '{device_id}' no se encuentra posicionado en el layout."
            )
        del self._dispositivos_layout[device_id]
        self._actualizado_en = _ahora_utc()


@dataclass
class ActivoUnifilar:
    """Entidad de red eléctrica que modela un nodo en el diagrama unifilar (DAG acíclico)."""

    id: str
    planta_id: str
    nombre: str
    tipo: TipoActivoElectrico
    tension_nominal: TensionNominal
    parent_id: str | None = None
    device_id: str | None = None
    potencia_nominal_kw: float | None = None
    capacidad_nominal_kva: float | None = None
    categoria_uso: str | None = None
    uso_significativo: bool = False
    orden: int = 0
    creado_en: datetime = field(default_factory=_ahora_utc)
    actualizado_en: datetime = field(default_factory=_ahora_utc)

    def __post_init__(self) -> None:
        self.nombre = str(self.nombre or "").strip()
        if not self.nombre:
            raise InvariantePlantaError("El nombre del activo unifilar no puede estar vacío.")

    def vincular_padre(self, nuevo_parent_id: str | None, grafo_existente: Mapping[str, str | None]) -> None:
        """Vincula el activo a un nodo padre verificando invariante acíclico."""
        if nuevo_parent_id == self.id:
            raise JerarquiaCiclicaError(f"El activo '{self.id}' no puede ser su propio padre.")

        # Recorrer hacia la raíz para detectar ciclos
        actual = nuevo_parent_id
        visitados = {self.id}
        while actual:
            if actual in visitados:
                raise JerarquiaCiclicaError(
                    f"Detección de ciclo en la jerarquía eléctrica al vincular '{self.id}' con padre '{nuevo_parent_id}'."
                )
            visitados.add(actual)
            actual = grafo_existente.get(actual)

        self.parent_id = nuevo_parent_id
        self.actualizado_en = _ahora_utc()
