"""src/infrastructure/sqlalchemy/repositories/facturas_distribuidora_repository.py — Repositorio SQLAlchemy para facturas de distribuidora."""

from collections.abc import Sequence
from decimal import Decimal

from sqlalchemy.orm import Session

from src.domain.telemetria.factura_distribuidora import FacturaDistribuidora
from src.domain.telemetria.ports import RepositorioFacturasDistribuidoraPort
from src.infrastructure.sqlalchemy.models_facturas import FacturaDistribuidoraModel


class MySQLFacturasDistribuidoraRepository(RepositorioFacturasDistribuidoraPort):
    """Implementación SQLAlchemy/MySQL para la persistencia de facturas de distribuidora."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def _to_domain(self, model: FacturaDistribuidoraModel) -> FacturaDistribuidora:
        return FacturaDistribuidora(
            id=model.id,
            distribuidora=model.distribuidora,
            organizacion_id=model.organizacion_id,
            planta_id=model.planta_id,
            acometida_id=model.acometida_id,
            periodo_facturacion=model.periodo_facturacion,
            numero_liquidacion=model.numero_liquidacion,
            fecha_emision=model.fecha_emision,
            fecha_vencimiento=model.fecha_vencimiento,
            csc_kw=Decimal(str(model.csc_kw)),
            adquirida_kw=Decimal(str(model.adquirida_kw)),
            consumo_kwh_punta=Decimal(str(model.consumo_kwh_punta)),
            consumo_kwh_valle=Decimal(str(model.consumo_kwh_valle)),
            consumo_kwh_resto=Decimal(str(model.consumo_kwh_resto)),
            cargos_potencia_ars=Decimal(str(model.cargos_potencia_ars)),
            cargos_energia_ars=Decimal(str(model.cargos_energia_ars)),
            recargo_exceso_ars=Decimal(str(model.recargo_exceso_ars)),
            penalizacion_reactiva_ars=Decimal(str(model.penalizacion_reactiva_ars)),
            otros_cargos_impuestos_ars=Decimal(str(model.otros_cargos_impuestos_ars)),
            total_facturado_ars=Decimal(str(model.total_facturado_ars)),
            metodo_ingesta=model.metodo_ingesta,
            archivo_adjunto_hash=model.archivo_adjunto_hash,
            creado_en=model.creado_en,
        )

    def guardar(self, factura: FacturaDistribuidora) -> FacturaDistribuidora:
        existente = (
            self.session.query(FacturaDistribuidoraModel)
            .filter(
                FacturaDistribuidoraModel.organizacion_id == factura.organizacion_id,
                FacturaDistribuidoraModel.planta_id == factura.planta_id,
                FacturaDistribuidoraModel.acometida_id == factura.acometida_id,
                FacturaDistribuidoraModel.periodo_facturacion == factura.periodo_facturacion,
            )
            .first()
        )

        if existente:
            existente.distribuidora = factura.distribuidora
            existente.numero_liquidacion = factura.numero_liquidacion
            existente.fecha_emision = factura.fecha_emision
            existente.fecha_vencimiento = factura.fecha_vencimiento
            existente.csc_kw = factura.csc_kw
            existente.adquirida_kw = factura.adquirida_kw
            existente.consumo_kwh_punta = factura.consumo_kwh_punta
            existente.consumo_kwh_valle = factura.consumo_kwh_valle
            existente.consumo_kwh_resto = factura.consumo_kwh_resto
            existente.cargos_potencia_ars = factura.cargos_potencia_ars
            existente.cargos_energia_ars = factura.cargos_energia_ars
            existente.recargo_exceso_ars = factura.recargo_exceso_ars
            existente.penalizacion_reactiva_ars = factura.penalizacion_reactiva_ars
            existente.otros_cargos_impuestos_ars = factura.otros_cargos_impuestos_ars
            existente.total_facturado_ars = factura.total_facturado_ars
            existente.metodo_ingesta = factura.metodo_ingesta
            existente.archivo_adjunto_hash = factura.archivo_adjunto_hash
            self.session.flush()
            return self._to_domain(existente)

        nuevo = FacturaDistribuidoraModel(
            distribuidora=factura.distribuidora,
            organizacion_id=factura.organizacion_id,
            planta_id=factura.planta_id,
            acometida_id=factura.acometida_id,
            periodo_facturacion=factura.periodo_facturacion,
            numero_liquidacion=factura.numero_liquidacion,
            fecha_emision=factura.fecha_emision,
            fecha_vencimiento=factura.fecha_vencimiento,
            csc_kw=factura.csc_kw,
            adquirida_kw=factura.adquirida_kw,
            consumo_kwh_punta=factura.consumo_kwh_punta,
            consumo_kwh_valle=factura.consumo_kwh_valle,
            consumo_kwh_resto=factura.consumo_kwh_resto,
            cargos_potencia_ars=factura.cargos_potencia_ars,
            cargos_energia_ars=factura.cargos_energia_ars,
            recargo_exceso_ars=factura.recargo_exceso_ars,
            penalizacion_reactiva_ars=factura.penalizacion_reactiva_ars,
            otros_cargos_impuestos_ars=factura.otros_cargos_impuestos_ars,
            total_facturado_ars=factura.total_facturado_ars,
            metodo_ingesta=factura.metodo_ingesta,
            archivo_adjunto_hash=factura.archivo_adjunto_hash,
            creado_en=factura.creado_en,
        )
        self.session.add(nuevo)
        self.session.flush()
        return self._to_domain(nuevo)

    def obtener_por_planta_y_periodo(
        self, planta_id: str, periodo: str, acometida_id: str | None = None
    ) -> FacturaDistribuidora | None:
        query = self.session.query(FacturaDistribuidoraModel).filter(
            FacturaDistribuidoraModel.planta_id == planta_id,
            FacturaDistribuidoraModel.periodo_facturacion == periodo,
        )
        if acometida_id:
            query = query.filter(FacturaDistribuidoraModel.acometida_id == acometida_id)

        model = query.first()
        return self._to_domain(model) if model else None

    def listar_por_planta(self, planta_id: str) -> list[FacturaDistribuidora]:
        models: Sequence[FacturaDistribuidoraModel] = (
            self.session.query(FacturaDistribuidoraModel)
            .filter(FacturaDistribuidoraModel.planta_id == planta_id)
            .order_by(FacturaDistribuidoraModel.periodo_facturacion.desc())
            .all()
        )
        return [self._to_domain(m) for m in models]
