# src/application/use_cases/calcular_presupuesto_obra.py
"""Caso de uso: Cálculo de Presupuesto de Obra WBS y Viáticos (D23)."""

from __future__ import annotations

import urllib.parse
from typing import Any, cast

from src.application.dtos.presupuesto_dtos import (
    ItemDescuentoDTO,
    PresupuestoCalculadoResponseDTO,
    PresupuestoObraRequestDTO,
    SubitemPresupuestoDTO,
)
from src.application.ports.repositorio_pricing_port import RepositorioPricingPort


class CalcularPresupuestoObraUseCase:
    """Calcula el presupuesto modular de obra e instalación en tablero."""

    def __init__(self, repositorio_pricing: RepositorioPricingPort) -> None:
        self._repo = repositorio_pricing

    def resolver_viaticos(self, cp: str | None = None) -> tuple[float, str]:
        """Resuelve el importe de viáticos y la denominación de la zona por Código Postal."""
        config = self._repo.obtener_configuracion()
        zonas: dict[str, Any] = cast(dict[str, Any], config.get("viaticos_zonas", {}))
        base_general: float = float(zonas.get("base_general_gba_norte_ars", 50000))

        if not cp:
            return base_general, "Zona Norte GBA (Base)"

        cp_clean = str(cp).strip()
        for clave, val in zonas.items():
            if isinstance(val, dict):
                data: dict[str, Any] = cast(dict[str, Any], val)
                if "cp_list" in data:
                    raw_list: list[Any] = cast(list[Any], data.get("cp_list", []))
                    cp_list: list[str] = [str(c).strip() for c in raw_list]
                    if cp_clean in cp_list:
                        tarifa: float = float(data.get("tarifa_ars", base_general))
                        nombre: str = str(data.get("nombre", clave))
                        return tarifa, nombre

        return base_general, f"Zona GBA (CP {cp_clean})"

    def _condiciones_whatsapp(self) -> list[str]:
        config = self._repo.obtener_configuracion()
        cfg: dict[str, Any] = cast(dict[str, Any], config.get("config", {}))
        resumen: dict[str, Any] = cast(dict[str, Any], cfg.get("resumen_whatsapp", {}))
        raw: list[Any] = cast(list[Any], resumen.get("condiciones", []))
        return [str(c) for c in raw]

    def _generar_resumen_whatsapp(
        self,
        subitems: list[SubitemPresupuestoDTO],
        zona_nombre: str,
        viaticos: float,
        subtotal_bruto: float,
        descuentos: list[ItemDescuentoDTO],
        diag_bonificado: float,
        total_neto: float,
        ahorro_total: float,
    ) -> str:
        lineas: list[str] = [
            "⚡ *DATAMAQ — Presupuesto Estimado de Instalación*",
            "Ingeniería de datos: de la planta a la oficina.",
            "━━━━━━━━━━━━━━━━━━━━━",
            f"📍 *Zona / Logística:* {zona_nombre} (${int(viaticos):,})".replace(",", "."),
            "",
            "🛠️ *Alcance de Obra en Tablero:*",
        ]

        for s in subitems:
            lineas.append(f" • {s.nombre}: ${int(s.tarifa_ars):,}".replace(",", "."))

        lineas.append("")
        lineas.append(f"📊 *Subtotal Bruto:* ${int(subtotal_bruto):,}".replace(",", "."))

        for d in descuentos:
            lineas.append(f"🎁 *{d.concepto}:* -${int(d.monto_ars):,}".replace(",", "."))

        if diag_bonificado > 0:
            lineas.append(f"✅ *Peritaje Inicial Deducible (100%):* -${int(diag_bonificado):,}".replace(",", "."))

        lineas.append("━━━━━━━━━━━━━━━━━━━━━")
        lineas.append(f"💰 *TOTAL NETO ESTIMADO:* ${int(total_neto):,} ARS".replace(",", "."))

        if ahorro_total > 0:
            lineas.append(f"🎉 *Ahorro Total Aplicado:* ${int(ahorro_total):,} ARS".replace(",", "."))

        lineas.append("")
        lineas.append("🔒 *Condiciones y Garantía:*")
        for condicion in self._condiciones_whatsapp():
            lineas.append(f"• {condicion}")

        return "\n".join(lineas)

    def _generar_resumen_formal(
        self,
        subitems: list[SubitemPresupuestoDTO],
        zona_nombre: str,
        viaticos: float,
        subtotal_bruto: float,
        descuentos: list[ItemDescuentoDTO],
        diag_bonificado: float,
        total_neto: float,
    ) -> str:
        lineas: list[str] = [
            "PROPUESTA COMERCIAL Y PRESUPUESTO TÉCNICO",
            "GRUPO DATAMAQ — Servicios de Ingeniería y Telemetría en Baja Tensión",
            "=" * 60,
            f"Zona de Intervención: {zona_nombre}",
            f"Viáticos y Traslado Operativo: ${int(viaticos):,} ARS".replace(",", "."),
            "",
            "DETALLE DE MANO DE OBRA Y SERVICIOS TÉCNICOS (WBS):",
        ]
        for s in subitems:
            lineas.append(f"  [{s.codigo}] {s.nombre}: ${int(s.tarifa_ars):,} ARS".replace(",", "."))

        lineas.append("-" * 60)
        lineas.append(f"Subtotal Bruto: ${int(subtotal_bruto):,} ARS".replace(",", "."))

        for d in descuentos:
            lineas.append(f"Bonificación ({d.concepto}): -${int(d.monto_ars):,} ARS".replace(",", "."))

        if diag_bonificado > 0:
            lineas.append(f"Crédito Peritaje Inicial Deducible: -${int(diag_bonificado):,} ARS".replace(",", "."))

        lineas.append("=" * 60)
        lineas.append(f"TOTAL FINAL PROPUESTA: ${int(total_neto):,} ARS".replace(",", "."))
        return "\n".join(lineas)

    def _procesar_subitems(
        self,
        wbs_defs: dict[str, Any],
        seleccionados_codigos: set[str],
    ) -> tuple[list[SubitemPresupuestoDTO], float]:
        lista_subitems: list[SubitemPresupuestoDTO] = []
        subtotal_mano_obra: float = 0.0

        for key, item_val in wbs_defs.items():
            if not isinstance(item_val, dict):
                continue
            item_data: dict[str, Any] = cast(dict[str, Any], item_val)
            cod: str = str(item_data.get("codigo", ""))
            if cod == "a":
                continue
            tarifa: float = float(item_data.get("tarifa_ars", 0.0))
            activo: bool = cod in seleccionados_codigos
            nom: str = str(item_data.get("nombre", key))
            desc: str = str(item_data.get("descripcion", ""))
            dto = SubitemPresupuestoDTO(
                codigo=cod,
                nombre=nom,
                descripcion=desc,
                tarifa_ars=tarifa,
                seleccionado=activo,
            )
            if activo:
                subtotal_mano_obra += tarifa
                lista_subitems.append(dto)
        return lista_subitems, subtotal_mano_obra

    def _construir_enlace_wa(self, telefono: str | None, texto: str) -> str:
        clean_tel: str = "".join(c for c in (telefono or "") if c.isdigit())
        encoded: str = urllib.parse.quote(texto)
        return f"https://wa.me/{clean_tel}?text={encoded}" if clean_tel else f"https://wa.me/?text={encoded}"

    def ejecutar(self, req: PresupuestoObraRequestDTO) -> PresupuestoCalculadoResponseDTO:
        """Ejecuta el cálculo completo del presupuesto y genera los resúmenes."""
        config = self._repo.obtener_configuracion()
        wbs_defs: dict[str, Any] = cast(dict[str, Any], config.get("wbs_subitems", {}))
        relev_cfg: dict[str, Any] = cast(dict[str, Any], config.get("relevamiento_inicial", {}))

        seleccionados_codigos: set[str] = set(req.codigos_subitems or ["b", "e"])

        # 1. Viáticos y sub-ítems
        viaticos_monto, zona_nombre = self.resolver_viaticos(req.cp)
        lista_subitems, subtotal_mano_obra = self._procesar_subitems(wbs_defs, seleccionados_codigos)
        subtotal_bruto: float = viaticos_monto + subtotal_mano_obra

        # 2. Deducciones
        descuentos_aplicados: list[ItemDescuentoDTO] = []
        total_descuentos: float = 0.0
        diag_bonificado: float = (
            float(relev_cfg.get("diagnostico_base_ars", 55000)) if req.aplico_diagnostico_previo else 0.0
        )
        total_neto: float = max(0.0, subtotal_bruto - total_descuentos - diag_bonificado)
        ahorro_total: float = total_descuentos + diag_bonificado

        # 3. Resúmenes
        resumen_wa = self._generar_resumen_whatsapp(
            subitems=lista_subitems,
            zona_nombre=zona_nombre,
            viaticos=viaticos_monto,
            subtotal_bruto=subtotal_bruto,
            descuentos=descuentos_aplicados,
            diag_bonificado=diag_bonificado,
            total_neto=total_neto,
            ahorro_total=ahorro_total,
        )

        resumen_formal = self._generar_resumen_formal(
            subitems=lista_subitems,
            zona_nombre=zona_nombre,
            viaticos=viaticos_monto,
            subtotal_bruto=subtotal_bruto,
            descuentos=descuentos_aplicados,
            diag_bonificado=diag_bonificado,
            total_neto=total_neto,
        )

        enlace_wa = self._construir_enlace_wa(req.telefono_cliente, resumen_wa)

        return PresupuestoCalculadoResponseDTO(
            zona_nombre=zona_nombre,
            cp_destino=req.cp,
            subitems=lista_subitems,
            subtotal_mano_obra_ars=subtotal_mano_obra,
            viaticos_ars=viaticos_monto,
            subtotal_bruto_ars=subtotal_bruto,
            descuentos_aplicados=descuentos_aplicados,
            total_descuentos_ars=total_descuentos,
            diagnostico_previo_bonificado_ars=diag_bonificado,
            total_neto_ars=total_neto,
            ahorro_total_ars=ahorro_total,
            resumen_whatsapp=resumen_wa,
            resumen_texto_formal=resumen_formal,
            enlace_whatsapp=enlace_wa,
        )
