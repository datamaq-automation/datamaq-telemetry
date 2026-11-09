"""scripts/migrar_facturas_yaml_a_sql.py — Migración idempotente de facturas YAML a SQL."""

import logging
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path

# Permitir ejecución directa del script
_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

import yaml  # noqa: E402

from src.domain.telemetria.factura_distribuidora import FacturaDistribuidora  # noqa: E402
from src.infrastructure.sqlalchemy.database import get_db_session  # noqa: E402
from src.infrastructure.sqlalchemy.models_facturas import FacturaDistribuidoraModel  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("migrar_facturas")


def _migrar_facturas_edelap_upp(ruta_yaml: Path) -> list[FacturaDistribuidora]:
    if not ruta_yaml.exists():
        logger.warning(f"No se encontró el archivo {ruta_yaml}")
        return []

    with open(ruta_yaml, encoding="utf-8") as f:
        data = yaml.safe_load(f)

    facturas: list[FacturaDistribuidora] = []
    for item in data.get("facturas", []):
        if item.get("proveedor") != "EDELAP":
            continue

        periodo = item["periodo"]
        total = Decimal(str(item.get("importe_total_ars", 0)))
        c_pot = Decimal(str(item.get("importe_potencia_ars", 0)))
        c_ene = Decimal(str(item.get("importe_energia_ars") or 0))
        r_exc = Decimal("0.00")
        p_rea = Decimal("0.00")
        otros = total - (c_pot + c_ene + r_exc + p_rea)

        csc = Decimal(
            str(item.get("potencia_contratada_fuera_punta_kw") or item.get("potencia_contratada_punta_kw") or 850.0)
        )
        adq = Decimal(
            str(
                max(
                    item.get("potencia_adquirida_punta_kw") or 0.0, item.get("potencia_adquirida_fuera_punta_kw") or 0.0
                )
            )
        )

        factura = FacturaDistribuidora(
            distribuidora="edelap",
            organizacion_id="upp",
            planta_id="upp_la_plata",
            acometida_id="acometida_principal",
            periodo_facturacion=periodo,
            numero_liquidacion=item.get("numero_factura"),
            csc_kw=csc,
            adquirida_kw=adq,
            consumo_kwh_punta=Decimal(str(item.get("energia_registrada_punta_kwh") or 0)),
            consumo_kwh_valle=Decimal(str(item.get("energia_registrada_valle_kwh") or 0)),
            consumo_kwh_resto=Decimal(str(item.get("energia_registrada_resto_kwh") or 0)),
            cargos_potencia_ars=c_pot,
            cargos_energia_ars=c_ene,
            recargo_exceso_ars=r_exc,
            penalizacion_reactiva_ars=p_rea,
            otros_cargos_impuestos_ars=otros,
            total_facturado_ars=total,
            metodo_ingesta="pdf_nativo",
        )
        facturas.append(factura)

    return facturas


def _migrar_liquidaciones_edesur_durax(ruta_yaml: Path) -> list[FacturaDistribuidora]:
    if not ruta_yaml.exists():
        logger.warning(f"No se encontró el archivo {ruta_yaml}")
        return []

    with open(ruta_yaml, encoding="utf-8") as f:
        data = yaml.safe_load(f)

    facturas: list[FacturaDistribuidora] = []
    for liq in data.get("liquidaciones", []):
        periodo = liq["periodo"]
        c_pot = (
            Decimal(str(liq.get("cargo_fijo_ars", 0)))
            + Decimal(str(liq.get("cap_sum_conv_ars", 0)))
            + Decimal(str(liq.get("cap_sum_adquirida_ars", 0)))
        )
        c_ene = (
            Decimal(str(liq.get("energia_restantes_ars", 0)))
            + Decimal(str(liq.get("energia_valle_ars", 0)))
            + Decimal(str(liq.get("energia_punta_ars", 0)))
        )
        r_exc = Decimal(str(liq.get("recargo_exceso_ars", 0)))
        p_rea = Decimal(str(liq.get("reactiva_ars", 0)))
        total = Decimal(str(liq.get("total_hasta_vencimiento_ars", 0)))
        otros = total - (c_pot + c_ene + r_exc + p_rea)

        f_emision = date.fromisoformat(liq["emision"]) if liq.get("emision") else None
        f_venc = date.fromisoformat(liq["vencimiento"]) if liq.get("vencimiento") else None

        factura = FacturaDistribuidora(
            distribuidora="edesur",
            organizacion_id="durax",
            planta_id="durax_avellaneda",
            acometida_id="acometida_principal",
            periodo_facturacion=periodo,
            numero_liquidacion=liq.get("lsp"),
            fecha_emision=f_emision,
            fecha_vencimiento=f_venc,
            csc_kw=Decimal(str(liq.get("csc_kw", 848.4))),
            adquirida_kw=Decimal(str(liq.get("adquirida_kw", 0.0))),
            consumo_kwh_punta=Decimal(str(liq.get("energia_punta_kwh", 0))),
            consumo_kwh_valle=Decimal(str(liq.get("energia_valle_kwh", 0))),
            consumo_kwh_resto=Decimal(str(liq.get("energia_restantes_kwh", 0))),
            cargos_potencia_ars=c_pot,
            cargos_energia_ars=c_ene,
            recargo_exceso_ars=r_exc,
            penalizacion_reactiva_ars=p_rea,
            otros_cargos_impuestos_ars=otros,
            total_facturado_ars=total,
            metodo_ingesta="ocr_asistido",
        )
        facturas.append(factura)

    return facturas


def migrar_facturas(dry_run: bool = False) -> tuple[int, int, int]:
    """Carga idempotente de facturas históricas en la base de datos SQL."""
    raiz = Path(__file__).resolve().parents[1]
    ruta_edelap = raiz / "data" / "facturas_distribuidora.yml"
    ruta_edesur = raiz / "data" / "Cristal Avellaneda - EDESUR" / "transcripcion.yml"

    facturas_upp = _migrar_facturas_edelap_upp(ruta_edelap)
    facturas_durax = _migrar_liquidaciones_edesur_durax(ruta_edesur)
    todas = facturas_upp + facturas_durax

    insertadas = 0
    duplicadas = 0

    session_gen = get_db_session()
    session = next(session_gen)

    try:
        for f in todas:
            existente = (
                session.query(FacturaDistribuidoraModel)
                .filter(
                    FacturaDistribuidoraModel.organizacion_id == f.organizacion_id,
                    FacturaDistribuidoraModel.planta_id == f.planta_id,
                    FacturaDistribuidoraModel.acometida_id == f.acometida_id,
                    FacturaDistribuidoraModel.periodo_facturacion == f.periodo_facturacion,
                )
                .first()
            )
            if existente:
                duplicadas += 1
                continue

            if not dry_run:
                model = FacturaDistribuidoraModel(
                    distribuidora=f.distribuidora,
                    organizacion_id=f.organizacion_id,
                    planta_id=f.planta_id,
                    acometida_id=f.acometida_id,
                    periodo_facturacion=f.periodo_facturacion,
                    numero_liquidacion=f.numero_liquidacion,
                    fecha_emision=f.fecha_emision,
                    fecha_vencimiento=f.fecha_vencimiento,
                    csc_kw=f.csc_kw,
                    adquirida_kw=f.adquirida_kw,
                    consumo_kwh_punta=f.consumo_kwh_punta,
                    consumo_kwh_valle=f.consumo_kwh_valle,
                    consumo_kwh_resto=f.consumo_kwh_resto,
                    cargos_potencia_ars=f.cargos_potencia_ars,
                    cargos_energia_ars=f.cargos_energia_ars,
                    recargo_exceso_ars=f.recargo_exceso_ars,
                    penalizacion_reactiva_ars=f.penalizacion_reactiva_ars,
                    otros_cargos_impuestos_ars=f.otros_cargos_impuestos_ars,
                    total_facturado_ars=f.total_facturado_ars,
                    metodo_ingesta=f.metodo_ingesta,
                    archivo_adjunto_hash=f.archivo_adjunto_hash,
                )
                session.add(model)
            insertadas += 1

        if not dry_run:
            session.commit()
            logger.info(f"Migración completada: {insertadas} insertadas, {duplicadas} existentes.")
        else:
            logger.info(f"[DRY-RUN] Validación completada: {insertadas} a insertar, {duplicadas} existentes.")

        return len(todas), insertadas, duplicadas
    finally:
        session.close()


if __name__ == "__main__":
    dry = "--dry-run" in sys.argv
    total, ins, dup = migrar_facturas(dry_run=dry)
    print(f"Total procesadas: {total} | Insertadas: {ins} | Duplicadas/Existentes: {dup}")
