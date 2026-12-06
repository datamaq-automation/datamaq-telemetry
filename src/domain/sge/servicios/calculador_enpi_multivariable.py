"""src/domain/sge/servicios/calculador_enpi_multivariable.py — Motor de EnPIs multivariables y CUSUM (ISO 50006).

Implementa el ajuste estadístico de Líneas de Base Energética (EnB) multivariables mediante
regresión por mínimos cuadrados ordinarios (OLS) y la evaluación de desvíos acumulados (CUSUM)
bajo la norma ISO 50006:2014, utilizando exclusivamente la biblioteca estándar de Python.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime
from typing import Any


@dataclass(frozen=True)
class PuntoObservacionMultivariable:
    """Registro de consumo real y los valores observados de las variables independientes relevantes."""

    timestamp: datetime
    consumo_real_kwh: float
    valores_variables: dict[str, float]

    def __post_init__(self) -> None:
        if self.consumo_real_kwh < 0:
            raise ValueError(f"El consumo de energía no puede ser negativo ({self.consumo_real_kwh})")
        for var_id, val in self.valores_variables.items():
            if math.isnan(val) or math.isinf(val):
                raise ValueError(f"La variable '{var_id}' contiene un valor no numérico o infinito ({val})")


@dataclass(frozen=True)
class ModeloEnpiMultivariable:
    """Línea de Base Energética (EnB) multivariable: y = c + β1·x1 + β2·x2 + ... + βk·xk."""

    termino_independiente_c: float
    coeficientes: dict[str, float]
    coeficiente_r2: float
    coeficiente_r2_ajustado: float
    puntos_observados: int
    es_estadisticamente_valida: bool
    detalle: str

    def predecir_consumo_esperado(self, valores_variables: dict[str, float]) -> float:
        """Calcula el consumo teórico/esperado para un vector de variables relevantes."""
        total = self.termino_independiente_c
        for var_id, beta in self.coeficientes.items():
            val = valores_variables.get(var_id, 0.0)
            total += beta * val
        return max(0.0, round(total, 2))

    def calcular_desvio_energetico(self, consumo_real_kwh: float, valores_variables: dict[str, float]) -> float:
        """Calcula el ahorro o desvío respecto a la EnB: Ahorro = Esperado - Real.

        Un valor positivo representa ahorro neto; un valor negativo representa sobreconsumo.
        """
        esperado = self.predecir_consumo_esperado(valores_variables)
        return round(esperado - consumo_real_kwh, 2)


@dataclass(frozen=True)
class PuntoSerieCusum:
    """Punto temporal en la serie de Suma Acumulativa de Diferencias (CUSUM ISO 50006)."""

    timestamp: datetime
    consumo_real_kwh: float
    consumo_esperado_kwh: float
    diferencia_ahorro_kwh: float
    cusum_acumulado_kwh: float


class CalculadorEnpiMultivariableService:
    """Servicio de dominio puro para cálculo de EnPIs multivariables y CUSUM (ISO 50006)."""

    UMBRAL_MINIMO_R2: float = 0.75

    @staticmethod
    def _resolver_sistema_lineal(matriz_a: list[list[float]], vector_b: list[float]) -> list[float]:
        """Resuelve el sistema A x = b mediante eliminación Gaussiana con pivoteo parcial."""
        n = len(vector_b)
        # Construir matriz aumentada
        m = [[*row, vector_b[i]] for i, row in enumerate(matriz_a)]

        for i in range(n):
            # Pivoteo parcial
            max_row = i
            max_val = abs(m[i][i])
            for k in range(i + 1, n):
                if abs(m[k][i]) > max_val:
                    max_val = abs(m[k][i])
                    max_row = k

            if math.isclose(max_val, 0.0, abs_tol=1e-12):
                raise ValueError("Matriz singular o multicolinealidad perfecta en las variables independientes")

            if max_row != i:
                m[i], m[max_row] = m[max_row], m[i]

            # Eliminación
            for k in range(i + 1, n):
                factor = m[k][i] / m[i][i]
                for j in range(i, n + 1):
                    m[k][j] -= factor * m[i][j]

        # Sustitución hacia atrás
        x = [0.0] * n
        for i in range(n - 1, -1, -1):
            suma = sum(m[i][j] * x[j] for j in range(i + 1, n))
            x[i] = (m[i][n] - suma) / m[i][i]

        return x

    @staticmethod
    def _construir_matrices_diseno(
        observaciones: list[PuntoObservacionMultivariable],
        variables_ids: list[str],
    ) -> tuple[list[list[float]], list[float], list[list[float]], list[float]]:
        n = len(observaciones)
        k = len(variables_ids)
        p_dim = k + 1
        x_mat: list[list[float]] = []
        y_vec: list[float] = []

        for obs in observaciones:
            fila = [1.0]
            for var_id in variables_ids:
                if var_id not in obs.valores_variables:
                    raise ValueError(f"Falta el valor para la variable '{var_id}' en observación {obs.timestamp}")
                fila.append(obs.valores_variables[var_id])
            x_mat.append(fila)
            y_vec.append(obs.consumo_real_kwh)

        xt_x = [[0.0] * p_dim for _ in range(p_dim)]
        xt_y = [0.0] * p_dim
        for i in range(n):
            for r in range(p_dim):
                xt_y[r] += x_mat[i][r] * y_vec[i]
                for c in range(p_dim):
                    xt_x[r][c] += x_mat[i][r] * x_mat[i][c]

        return x_mat, y_vec, xt_x, xt_y

    @staticmethod
    def _calcular_r2(y_vec: list[float], x_mat: list[list[float]], betas: list[float], k: int) -> tuple[float, float]:
        n = len(y_vec)
        p_dim = k + 1
        media_y = sum(y_vec) / n
        ss_tot = sum((y - media_y) ** 2 for y in y_vec)
        ss_res = sum((y_vec[i] - sum(betas[j] * x_mat[i][j] for j in range(p_dim))) ** 2 for i in range(n))

        if math.isclose(ss_tot, 0.0, abs_tol=1e-12):
            r2 = 1.0 if math.isclose(ss_res, 0.0, abs_tol=1e-12) else 0.0
            r2_adj = r2
        else:
            r2 = max(0.0, min(1.0, 1.0 - (ss_res / ss_tot)))
            r2_adj = max(0.0, min(1.0, 1.0 - ((1.0 - r2) * ((n - 1) / (n - k - 1)))))

        return round(r2, 4), round(r2_adj, 4)

    @classmethod
    def ajustar_modelo(
        cls,
        observaciones: list[PuntoObservacionMultivariable],
        variables_ids: list[str],
    ) -> ModeloEnpiMultivariable:
        """Ajusta un modelo OLS multivariable y evalúa bondad de ajuste (R² y R² ajustado).

        Requiere n >= len(variables_ids) + 2 puntos para garantizar grados de libertad mínimos.
        """
        k = len(variables_ids)
        if k == 0:
            raise ValueError("Se debe especificar al menos una variable independiente para el modelo EnPI")

        n = len(observaciones)
        min_puntos = k + 2
        if n < min_puntos:
            raise ValueError(f"Se requieren al menos {min_puntos} puntos para ajustar {k} variables (recibidos: {n})")

        x_mat, y_vec, xt_x, xt_y = cls._construir_matrices_diseno(observaciones, variables_ids)
        betas = cls._resolver_sistema_lineal(xt_x, xt_y)
        c_intercept = betas[0]
        coefs = {variables_ids[j]: round(betas[j + 1], 4) for j in range(k)}

        r2_round, r2_adj_round = cls._calcular_r2(y_vec, x_mat, betas, k)
        es_valida = r2_round >= cls.UMBRAL_MINIMO_R2

        detalle = (
            f"EnB multivariable válida bajo ISO 50006 (R² = {r2_round:.4f} >= {cls.UMBRAL_MINIMO_R2}, R²adj = {r2_adj_round:.4f})"
            if es_valida
            else f"Advertencia ISO 50006: R² = {r2_round:.4f} < {cls.UMBRAL_MINIMO_R2}. Las variables independientes no explican suficientemente la varianza del consumo."
        )

        return ModeloEnpiMultivariable(
            termino_independiente_c=round(c_intercept, 4),
            coeficientes=coefs,
            coeficiente_r2=r2_round,
            coeficiente_r2_ajustado=r2_adj_round,
            puntos_observados=n,
            es_estadisticamente_valida=es_valida,
            detalle=detalle,
        )

    @classmethod
    def calcular_cusum(
        cls,
        modelo: ModeloEnpiMultivariable,
        observaciones: list[PuntoObservacionMultivariable],
    ) -> list[PuntoSerieCusum]:
        """Calcula la serie temporal de Suma Acumulativa de Diferencias (CUSUM ISO 50006).

        Ahorro_t = Consumo_esperado_t - Consumo_real_t
        CUSUM_t = CUSUM_{t-1} + Ahorro_t
        """
        ordenadas = sorted(observaciones, key=lambda o: o.timestamp)
        serie: list[PuntoSerieCusum] = []
        acumulado = 0.0

        for obs in ordenadas:
            esperado = modelo.predecir_consumo_esperado(obs.valores_variables)
            diferencia = round(esperado - obs.consumo_real_kwh, 2)
            acumulado = round(acumulado + diferencia, 2)

            serie.append(
                PuntoSerieCusum(
                    timestamp=obs.timestamp,
                    consumo_real_kwh=obs.consumo_real_kwh,
                    consumo_esperado_kwh=esperado,
                    diferencia_ahorro_kwh=diferencia,
                    cusum_acumulado_kwh=acumulado,
                )
            )

        return serie

    @classmethod
    def evaluar_tendencia_cusum(cls, serie: list[PuntoSerieCusum]) -> dict[str, Any]:
        """Evalúa la tendencia general y la existencia de quiebres de pendiente en la curva CUSUM."""
        if not serie:
            return {"tendencia": "sin_datos", "ahorro_acumulado_total_kwh": 0.0}

        ahorro_total = serie[-1].cusum_acumulado_kwh
        n = len(serie)
        if n < 2:
            return {"tendencia": "datos_insuficientes", "ahorro_acumulado_total_kwh": ahorro_total}

        # Pendiente general del CUSUM
        delta_ahorro = serie[-1].cusum_acumulado_kwh - serie[0].cusum_acumulado_kwh

        if delta_ahorro > 10.0:
            tendencia = "ahorro_continuo"
            diagnostico = "La planta mantiene una reducción acumulativa de energía respecto a la línea de base."
        elif delta_ahorro < -10.0:
            tendencia = "sobreconsumo_continuo"
            diagnostico = (
                "La planta presenta degradación de eficiencia energética o sobreconsumo respecto a la línea de base."
            )
        else:
            tendencia = "estable"
            diagnostico = "La operación se mantiene alineada con el consumo teórico esperado."

        return {
            "tendencia": tendencia,
            "ahorro_acumulado_total_kwh": ahorro_total,
            "diagnostico_iso_50006": diagnostico,
            "puntos_analizados": n,
        }
