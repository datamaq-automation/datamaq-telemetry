"""src/infrastructure/sqlalchemy/repositories/lineas_base_sge_repository.py."""

from typing import cast

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from src.domain.sge.exceptions import LineaBaseEnergeticaEnConflictoError
from src.domain.sge.linea_base import LineaBaseEnergetica, TipoFuenteLineaBase
from src.domain.sge.ports import RepositorioLineasBaseSgePort
from src.infrastructure.sqlalchemy.models_sge import LineaBaseSgeModel


def _a_entidad(fila: LineaBaseSgeModel) -> LineaBaseEnergetica:
    return LineaBaseEnergetica(
        id=fila.id,
        planta_id=fila.planta_id,
        nodo_id=fila.nodo_id,
        nombre=fila.nombre,
        sec_referencia_kwh_unidad=fila.sec_referencia_kwh_unidad,
        potencia_base_kw=fila.potencia_base_kw,
        periodo_referencia_desde=fila.periodo_referencia_desde,
        periodo_referencia_hasta=fila.periodo_referencia_hasta,
        congelada_en=fila.congelada_en,
        autorizado_por=fila.autorizado_por,
        tipo_fuente=cast(TipoFuenteLineaBase, fila.tipo_fuente),
        fuente=fila.fuente,
        unidades_producidas=fila.unidades_producidas,
        tolerancia_perdidas_pct=fila.tolerancia_perdidas_pct,
        reemplaza_a_id=fila.reemplaza_a_id,
        vigente=fila.vigente_de is not None,
    )


class MySQLLineasBaseSgeRepository(RepositorioLineasBaseSgePort):
    """Implementación SQLAlchemy del repositorio de líneas de base energéticas."""

    def __init__(self, db: Session) -> None:
        self._db = db

    def registrar(self, linea: LineaBaseEnergetica) -> None:
        try:
            if linea.reemplaza_a_id is not None:
                self._dar_de_baja(linea.reemplaza_a_id, linea)
            self._db.add(
                LineaBaseSgeModel(
                    id=linea.id,
                    planta_id=linea.planta_id,
                    nodo_id=linea.nodo_id,
                    vigente_de=linea.nodo_id,
                    nombre=linea.nombre,
                    sec_referencia_kwh_unidad=linea.sec_referencia_kwh_unidad,
                    potencia_base_kw=linea.potencia_base_kw,
                    periodo_referencia_desde=linea.periodo_referencia_desde,
                    periodo_referencia_hasta=linea.periodo_referencia_hasta,
                    congelada_en=linea.congelada_en,
                    autorizado_por=linea.autorizado_por,
                    tipo_fuente=linea.tipo_fuente,
                    fuente=linea.fuente,
                    unidades_producidas=linea.unidades_producidas,
                    tolerancia_perdidas_pct=linea.tolerancia_perdidas_pct,
                    reemplaza_a_id=linea.reemplaza_a_id,
                )
            )
            self._db.commit()
        except IntegrityError as exc:
            self._db.rollback()
            raise LineaBaseEnergeticaEnConflictoError(
                "El nodo ya tiene una línea de base vigente, o ese identificador ya existe."
            ) from exc
        except Exception:
            self._db.rollback()
            raise

    def _dar_de_baja(self, anterior_id: str, nueva: LineaBaseEnergetica) -> None:
        resultado = self._db.execute(
            update(LineaBaseSgeModel)
            .where(
                LineaBaseSgeModel.id == anterior_id,
                LineaBaseSgeModel.planta_id == nueva.planta_id,
                LineaBaseSgeModel.vigente_de == nueva.nodo_id,
            )
            .values(vigente_de=None)
            .execution_options(synchronize_session=False)
        )
        if getattr(resultado, "rowcount", 0) != 1:
            raise LineaBaseEnergeticaEnConflictoError("La línea de base a reemplazar no es la vigente de ese nodo.")

    def listar_por_planta(self, planta_id: str) -> list[LineaBaseEnergetica]:
        filas = self._db.scalars(
            select(LineaBaseSgeModel)
            .where(LineaBaseSgeModel.planta_id == planta_id)
            .order_by(
                LineaBaseSgeModel.vigente_de.is_(None), LineaBaseSgeModel.congelada_en.desc(), LineaBaseSgeModel.id
            )
        ).all()
        return [_a_entidad(f) for f in filas]
