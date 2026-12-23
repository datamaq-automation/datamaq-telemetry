-- scripts/sql/anonimizar_staging_asistencia.sql
-- Casos de asistencia técnica (#321): texto libre del cliente, nombre del equipo y diagnóstico.
-- Aparte de anonimizar_staging.sql porque un dump de producción anterior a la migración b4c5d6e7f8a9 no tiene la
-- tabla: scripts/refrescar_staging.sh lo aplica solo si existe.

UPDATE asistencia_casos
SET
    descripcion = 'Descripción anonimizada',
    dispositivo_nombre = NULL,
    diagnostico_json = '{"hallazgos": [], "sugerencia": "Diagnóstico anonimizado", "evaluado_en": "2000-01-01T00:00:00+00:00"}';
