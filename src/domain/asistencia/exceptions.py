"""src/domain/asistencia/exceptions.py — Excepciones de la asistencia técnica (#321)."""


class DominioAsistenciaError(Exception):
    """Base de los errores del dominio de asistencia."""


class EquipoNoEncontradoError(DominioAsistenciaError):
    """El equipo no existe o no pertenece a la planta: no se distingue, para no revelar cuál es el caso."""
