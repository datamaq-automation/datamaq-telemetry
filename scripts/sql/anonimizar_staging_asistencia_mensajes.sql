-- scripts/sql/anonimizar_staging_asistencia_mensajes.sql
-- Conversaciones de asistencia (#325). Aparte porque un dump anterior a la migración d6e7f8a9b0c1 no tiene las
-- tablas: scripts/refrescar_staging.sh lo aplica solo si existen.

-- Los números de Chatwoot son de producción: en staging podrían apuntar a otra conversación.
UPDATE asistencia_mensajes
SET texto = 'Mensaje anonimizado', opciones_json = NULL, chatwoot_mensaje_id = NULL, entrega = 'entregado';

UPDATE asistencia_conversaciones
SET cerrada_en = actualizada_en
WHERE caso_id IS NULL AND cerrada_en IS NULL;

UPDATE asistencia_conversaciones
SET guion_json = NULL,
    en_curso_de = NULL,
    chatwoot_conversacion_id = NULL,
    chatwoot_estado = NULL,
    chatwoot_primer_mensaje_id = NULL,
    proximo_intento_en = NULL,
    fallos = 0;
